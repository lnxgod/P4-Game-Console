"""Persistent native game tutorials in the private, Git-ignored project directory."""
import argparse
from contextlib import closing, contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from tutorials import CourseState, guided_state, lesson_catalog, helper_settings
from foundations import remix_chapters_complete
from workshop_agents import install_agent_defaults, upgrade_sol, _atomic_private, _locked
from workshop_policy import install_policy_defaults, patch_config
from native_build import cache_environment, rules_commands
import build_snapshots
import core2_mission
import owned_commands
from workshop_launcher import launcher_id

ASSETS = Path(__file__).resolve().parents[3] / 'share/codex-desktop/mission-one'
PROJECT = Path('/workspace/P4-Game-Console')
STATE_DIR = PROJECT / '.gamechangers'
LEGACY_STATE = Path('/config/.local/state/codex-desktop')
MODEL = 'gpt-6.2-sol'
COLORS = {'space': '0x09af', 'sunset': '0x480c', 'ocean': '0x0189'}

def tab5_astra_settings():
    """Read the paired workshop's saved choice without creating course state."""
    path = STATE_DIR / 'missions.sqlite'
    if path.is_symlink():
        return None
    try:
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=1)) as con:
            rows = con.execute('''SELECT first_game.data, current_game.data, saved_game.data
                FROM progress AS first_game
                JOIN course ON course.id=1 AND course.active=5
                JOIN tutorial_progress AS current_game ON current_game.id=5
                JOIN studio_selection AS selection ON selection.id=1
                JOIN studio_creations AS saved_game ON saved_game.id=selection.active
                WHERE first_game.id=1''').fetchone()
        if not rows or rows[1] != rows[2]:
            return None
        first_game, current_game = json.loads(rows[0]), json.loads(rows[1])
        if (isinstance(first_game, dict) and isinstance(current_game, dict)
                and current_game.get('helperMode') == 'astra'
                and remix_chapters_complete(guided_state(first_game))):
            return helper_settings('astra', astra_unlocked=True)
    except (OSError, sqlite3.Error, ValueError, TypeError, RecursionError):
        pass
    return None


def leak_scan_available():
    """LSan needs both a usable proc namespace and permission to trace threads."""
    if not os.access(f'/proc/{os.getpid()}/task', os.R_OK):
        return False
    # Probe only a disposable child of this process. Do not relax the sandbox
    # or attach to any existing process. Native seccomp can deny ptrace even
    # when /proc is readable, unlike the older Docker namespace failure.
    probe = '''import ctypes, os, signal, time
libc = ctypes.CDLL(None, use_errno=True)
pid = os.fork()
if pid == 0:
    time.sleep(3)
    os._exit(0)
ok = False
try:
    ok = libc.ptrace(16, pid, None, None) == 0
    if ok:
        os.waitpid(pid, 0)
        libc.ptrace(17, pid, None, None)
finally:
    try: os.kill(pid, signal.SIGKILL)
    except ProcessLookupError: pass
    os.waitpid(pid, 0)
raise SystemExit(0 if ok else 1)
'''
    try:
        return subprocess.run([sys.executable, '-c', probe], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False

def build_step_timeout(deadline, command=()):
    # The low-resource Chromebook profile compiles the SDL host with one worker.
    single_job_build = command[:2] == ['cmake', '--build'] and command[-2:] == ['--parallel', '1']
    limit = 600 if single_job_build else 240
    remaining = limit if deadline is None else min(limit, deadline - time.monotonic())
    if remaining <= 0:
        raise ValueError('The saved-game check timed out. Your files are preserved; try recovery again.')
    return remaining


def tab5_preview_flags(build, environment):
    # Keep explicit compiler options from a previous configure or the caller.
    # A release build type would also disable assertions in the gameplay checks.
    try:
        with (build/'CMakeCache.txt').open(errors='replace') as cache:
            if any(re.match(r'^CMAKE_C_FLAGS:[^=]+=\s*\S', line) for line in cache):
                return []
    except FileNotFoundError:
        pass
    return ['-DCMAKE_C_FLAGS=' + (environment.get('CFLAGS', '').strip() or '-O2')]


def native_test_environment():
    env = {**os.environ, 'SDL_SHUTDOWN_DBUS_ON_QUIT': '1', 'DBUS_SESSION_BUS_ADDRESS': 'disabled:'}
    # UBSan otherwise prints many errors and exits successfully. Every check
    # must reject detected undefined behavior, even with inherited overrides.
    env['UBSAN_OPTIONS'] = env.get('UBSAN_OPTIONS', '') + ':halt_on_error=1:print_stacktrace=1'
    # Docker's masked /proc fallback can expose parent PID numbers inside the
    # nested sandbox. LSan needs its own PID's task directory; ASan/UBSan do not.
    leaks = leak_scan_available()
    if not leaks:
        env['ASAN_OPTIONS'] = env.get('ASAN_OPTIONS', '') + ':detect_leaks=0'
    return env, leaks


class Progress(CourseState):
    def __init__(self, directory=None, project=PROJECT, tutorial_id=None):
        self.project = Path(project)
        self.directory = Path(directory) if directory is not None else self.project / '.gamechangers'
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = self.directory / 'missions.sqlite'
        with self.connect() as con:
            con.execute('CREATE TABLE IF NOT EXISTS progress (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)')
            con.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, at REAL, action TEXT, revision INTEGER)')
            initial = {'schema': 1, 'mission': 'treasure-catch', 'learnerId': str(uuid.uuid4()), 'revision': 0,
                       'choices': {}, 'gameDevice': None, 'confirmed': False, 'threadId': None, 'introDone': False,
                       'build': None, 'playedHash': None, 'feedback': None, 'completedAt': None,
                       'deviceTest': 'not-tested', 'missionCompletedAt': None, 'destination': None}
            con.execute('INSERT OR IGNORE INTO progress VALUES (1,?)', (json.dumps(initial),))
        os.chmod(self.db, 0o600)
        self.initialize_course(tutorial_id)

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.db, timeout=15)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    @contextmanager
    def build_lock(self):
        with (self.directory / 'mission-build.lock').open('a') as lock:
            try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: raise ValueError('Your game is already building. You can keep talking or end voice.')
            # The helper inherits this same open-file-description flock. If
            # just the CLI dies, its lease remains held through child cleanup.
            # Closing (rather than explicit LOCK_UN) preserves that ownership.
            with owned_commands.retain_fd(lock.fileno()):
                yield

    def game_dir(self, state=None, tutorial_id=None):
        state = state or self.read()
        number = self.tutorial_id if tutorial_id is None else tutorial_id
        return self.project / 'games' / ('mission'+str(number)+'_' + state['learnerId'].replace('-', '')[:12])

    def source_hash(self, state=None):
        state = state or self.read()
        game = self.game_dir(state)
        if not game.exists(): return None
        if core2_mission.target_device(state) == 'core2-faces':
            return core2_mission.source_hash(game)
        digest = hashlib.sha256()
        roots = [game, self.project/'components/p4_game_api', self.project/'components/p4_cp437', self.project/'tools/p4-game-host']
        for root in roots:
            for file in sorted(root.rglob('*')):
                if file.is_file() and not file.is_symlink() and file.suffix in ('.c', '.h', '.json', '.txt', '.p4i'):
                    digest.update(str(file.relative_to(self.project)).encode()); digest.update(file.read_bytes())
        return digest.hexdigest()

    def status(self):
        state = self.read()
        build = state.get('build') or {}
        valid = build.get('status') == 'passed' and state['confirmed'] and build.get('choices') == {k:v for k,v in state['choices'].items() if k != 'nickname'} and build.get('sourceHash') == self.source_hash(state)
        if build.get('status') == 'building':
            try:
                with self.build_lock():
                    def interrupted(s):
                        s['build'].update(status='interrupted')
                        recovery=self._recovery(s)
                        if recovery.get('status')=='checking': recovery.update(status='failed',failedAt=time.time())
                    self.change('build-interrupted', interrupted)
                    state = self.read()
                    build = state['build']
            except ValueError: pass
        choices = state['choices']
        required = ('nickname', 'treasure', 'theme', 'title') if self.tutorial_id == 1 else ()
        next_question = next((f for f in required if f not in choices), None)
        if self.tutorial_id > 1 and not (state.get('intent') or {}).get('confirmed') and not self.game_dir(state).exists():
            next_question = 'idea'
        if next_question is None:
            next_question = 'confirm' if not state['confirmed'] else 'build' if not valid else 'play' if state['playedHash'] != build['sourceHash'] else 'improve' if not state['completedAt'] else 'complete'
        course=self.course_status()
        if self.tutorial_id == 1:
            if state['guidedChapter'] > 1:
                evidence=state['guidedChapters'].get(str(state['guidedChapter']),{})
                next_question=('idea' if not (state.get('intent') or {}).get('confirmed') else
                               'build' if not valid or not self.chapter_ready(state) else
                               'play' if evidence.get('playedSourceHash') != build.get('sourceHash') else 'complete')
        if (self.tutorial_id in (1, 5) and 'gameDevice' in state and state['gameDevice'] is None
                and not state['confirmed'] and not self.game_dir(state).exists()):
            next_question = 'device'
        recovery = self._recovery(state)
        target = self._restore_target(state)
        try:
            if target: self._snapshot_source(target, state)
        except (OSError, ValueError): target = None
        mode = state.get('helperMode', 'smarter')
        state.update(helperMode=mode, nextStep=next_question, targetDevice=core2_mission.target_device(state), testsCurrent=valid,
                     projectPath=str(self.project), gamePath=str(self.game_dir(state)) if self.game_dir(state).exists() else None,
                     tutorialId=self.tutorial_id, course=course,
                     **helper_settings(mode, astra_unlocked=state['astraUnlocked']),
                     activeExecutionIntent=self.execution_intent(state),
                     chapterReady=bool(valid and not recovery and self.chapter_ready(state)),
                     completedCount=course['completedCount'],
                     canRestore=bool(target), recoveryAvailable=bool(target),
                     recoverySourceHash=target.get('sourceHash') if target else None)
        if state.get('recovery') and not recovery:
            state['recovery'] = {**state['recovery'], 'status': 'superseded'}
        return state

    def _recovery_binding(self, state):
        intent = state.get('intent') or {}
        return {'tutorialId': self.tutorial_id, 'chapter': state.get('guidedChapter'),
                'creationId': getattr(self, 'studio_creation_id', None),
                'intentId': intent.get('id'), 'confirmedAt': intent.get('confirmedAt')}

    def _recovery(self, state):
        recovery = state.get('recovery') or {}
        return recovery if recovery.get('binding') == self._recovery_binding(state) else {}

    def recovery_ready(self, state):
        recovery, build = self._recovery(state), state.get('build') or {}
        return bool(recovery.get('status') == 'passed' and build.get('status') == 'passed'
                    and recovery.get('id') == build.get('recoveryId')
                    and recovery.get('sourceHash') == build.get('sourceHash'))

    def _restore_target(self, state):
        recovery = self._recovery(state)
        if recovery.get('status') in ('needs-check', 'checking', 'failed'):
            return recovery.get('savedBuild')
        build=state.get('build') or {};intent=state.get('intent') or {};execution=intent.get('execution') or {}
        if build.get('status')=='passed':
            if intent and (execution.get('status')!='passed' or execution.get('sourceHash')!=build.get('sourceHash')):
                # A failed handoff may never start a check; this passed build is
                # already the earlier game, not the unfulfilled new idea.
                return state.get('lastWorkingBuild') or build
            return state.get('previousWorkingBuild')
        return state.get('lastWorkingBuild')

    def _snapshot_source(self, target, state):
        digest = target.get('sourceHash', '')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('There is no earlier checked version to restore yet.')
        snapshot = core2_mission.snapshot_root(self.directory/'mission-builds', target)/digest
        if Path(target.get('snapshot', '')).resolve() != snapshot.resolve():
            raise ValueError('The earlier version has an unexpected location; it was preserved.')
        artifact = target.get('firmware') or target.get('cartridge')
        package = Path(artifact).name if artifact else None
        return build_snapshots.validate(snapshot, state['learnerId'], digest, package)

    def save_intent(self, *args, **kwargs):
        # Recovery owns source and selection until its check has finished.
        with self.build_lock(): return super().save_intent(*args, **kwargs)

    def confirm_intent(self, *args, **kwargs):
        with self.build_lock(): return super().confirm_intent(*args, **kwargs)

    def assert_task_scope(self):
        # A newly launched helper in an old chat must not follow a different
        # selected project. Unbound fresh chats remain possible before binding.
        task_thread = os.environ.get('CODEX_THREAD_ID')
        if not task_thread:
            return
        try: task_thread = str(uuid.UUID(task_thread))
        except (ValueError, TypeError): raise ValueError('The game chat identity is unavailable.')
        state = self.read()
        bound = state.get('threadId')
        if bound == task_thread:
            return
        known = set()
        if not bound:
            with self.connect() as con:
                known.add(self._record(con, 1).get('threadId'))
                for table in ('tutorial_progress', 'studio_creations'):
                    known.update(json.loads(row[0]).get('threadId') for row in con.execute('SELECT data FROM '+table))
        if bound or task_thread in known:
            raise ValueError('This game chat belongs to another saved creation. Open the selected game chat before changing it.')

    def set_helper_mode(self, mode, revision):
        helper_settings(mode)
        with self.build_lock(), self.connect() as con:
            con.execute('BEGIN IMMEDIATE')
            current = self._active_revision(con, revision)
            state = self._record(con)
            self._switch_guard(state)
            if mode == 'astra' and not self._astra_unlocked(con):
                raise ValueError('Finish and play the first game, then open the studio to use Astra.')
            state['helperMode'] = mode
            self._commit_change(con, state, 'helper-mode', current)
        return self.status()

    def choose(self, field, value, *, only_if_unset_for=None):
        if field == 'device':
            if value not in ('core2-faces', 'tab5'):
                raise ValueError('Choose core2-faces for the little gamepad or tab5 for the big screen.')
            with self.build_lock():
                def select(state):
                    if only_if_unset_for is not None:
                        if state.get('threadId') != only_if_unset_for:
                            raise ValueError('The selected game changed. Open it before choosing a handheld.')
                        # Old games without the field were built for the Tab5.
                        if 'gameDevice' not in state or state['gameDevice'] is not None:
                            return
                    if core2_mission.target_device(state) != value:
                        self._switch_guard(state)
                        if state.get('build') or self.game_dir(state).exists():
                            raise ValueError('This game already has a device. Keep it and use a new creation for the other device.')
                    state['gameDevice'] = value
                return self.change('choice-device', select)
        if field not in ('nickname', 'treasure', 'theme', 'title', 'upgrade'): raise ValueError('Unknown game choice.')
        if not isinstance(value, str): raise ValueError('Use a short answer.')
        value = value.strip()
        if field == 'nickname' and (len(value) > 32 or any(ord(c)<32 for c in value)): raise ValueError('Use a nickname of up to 32 characters, or skip.')
        if field == 'treasure' and value not in ('stars', 'gems'): raise ValueError('Choose stars or gems.')
        if field == 'theme' and value not in COLORS: raise ValueError('Choose space, sunset, or ocean.')
        if field == 'title' and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 ._-]{0,14}', value): raise ValueError('The game name needs 1–15 letters, numbers, spaces, dots, underscores or dashes.')
        if field == 'upgrade' and value not in ('magnet', 'extra-heart', 'challenge'): raise ValueError('Choose magnet, extra-heart, or challenge.')
        def update(s):
            if s['choices'].get(field) == value: return
            if field == 'upgrade' and not s.get('playedHash'): raise ValueError('Try your first version before choosing its upgrade.')
            s['choices'][field] = value
            if field != 'nickname':
                s.update(confirmed=False, completedAt=None, feedback=None)
        return self.change('choice-' + field, update)

    def confirm(self):
        def update(s):
            if self.tutorial_id == 1 and not all(k in s['choices'] for k in ('nickname', 'treasure', 'theme', 'title')): raise ValueError('Choose your treasure, world and game name first.')
            if self.tutorial_id > 1 and not (s.get('intent') or {}).get('confirmed'): raise ValueError('Confirm your saved idea first.')
            s['confirmed'] = True
            s['confirmedAt'] = time.time()
        return self.change('plan-confirmed', update)

    def bind_thread(self, thread_id):
        thread_id = str(uuid.UUID(thread_id))
        def update(s):
            if s['threadId'] and s['threadId'] != thread_id: raise ValueError('This mission already has a saved chat.')
            if not s.get('threadId') and not s.get('confirmed') and not s.get('build') and not self.game_dir(s).exists():
                s.setdefault('gameDevice', None)
            s['threadId'] = thread_id
        self.change('chat-saved', update)

    def played(self, revision, observed=None):
        status = self.status()
        if self._recovery(status):
            raise ValueError('Your saved game is available to play, but it does not complete the new idea or chapter.')
        self._require_requested_version(status)
        if not status['testsCurrent']: raise ValueError('Build and check this version before marking it played.')
        intent=status.get('intent') or {}; execution=intent.get('execution') or {}
        if intent and (not intent.get('confirmed') or execution.get('status')!='passed' or
                       execution.get('sourceHash')!=status['build']['sourceHash']):
            raise ValueError('Build and check your confirmed idea before marking it played. Your earlier game remains saved.')
        def update(s):
            self.record_chapter_played(s,status)
            s['playedHash'] = status['build']['sourceHash']
            s['playedAt'] = time.time()
            s['completedAt'] = time.time()
            s['missionCompletedAt'] = s.get('missionCompletedAt') or time.time()
            if observed is not None:
                if (observed.get('kind') != 'foreground-game-input' or observed.get('sourceHash') != status['build']['sourceHash']
                        or observed.get('activeSeconds', 0) < 20 or observed.get('inputSamples', 0) < 12):
                    raise ValueError('More activity in this checked game is needed.')
                s['observedPlay'] = {**observed, 'at': time.time()}
        return self.change('observed-game-interaction' if observed is not None else 'learner-playtest', update, revision)

    def reflect(self, answer, revision):
        status = self.status()
        if not status['testsCurrent'] or status['playedHash'] != status['build']['sourceHash']:
            raise ValueError('Try the current game first.')
        if not isinstance(answer, str) or not 3 <= len(answer.strip()) <= 300:
            raise ValueError('Tell us one thing you changed, learned, or want to try next.')
        def update(s):
            s['feedback'] = answer.strip()
            s['completedAt'] = time.time()
        return self.change('learner-reflection', update, revision)

    def destination(self, value, revision):
        if value not in ('keep-building', 'next-lesson'): raise ValueError('Choose your game or the next lesson.')
        def update(s):
            if not s.get('missionCompletedAt'): raise ValueError('Build and try your first game before choosing the next lesson.')
            s['destination'] = value
        return self.change('learner-next-step', update, revision)

    def prepare(self, log):
        state = self.read()
        if not state['confirmed']: raise ValueError('Ask the child to confirm their game before building.')
        if state.get('foundationId'):
            raise ValueError('Keep your foundation edits. Use workshop-mission check to build this game.')
        if self.tutorial_id == 1 and state['guidedChapter'] > 1:
            raise ValueError('Keep this chapter’s existing game files. Edit them and run workshop-mission check; do not regenerate the starter.')
        if self.tutorial_id == 5:
            raise ValueError('Tutorial 5 uses your own native game. Run scaffold after confirming its idea, edit it, then check; do not generate a starter game.')
        if core2_mission.target_device(state) == 'core2-faces':
            return core2_mission.scaffold(self.game_dir(state), state, log)
        game = self.game_dir(state)
        choices = state['choices']
        slug = game.name
        if not game.exists():
            owned_commands.run([sys.executable, str(self.project/'scripts/new-game.py'), choices['title'], '--slug', slug, '--folder', 'GAMES/ARCADE',
                                '--launcher-id', str(launcher_id(game, state['learnerId']))],
                           cwd=self.project, stdout=log, stderr=log, check=True, timeout=30)
            for name in ('starter.c', 'rules_test.c', 'sprites.h', 'sprites.png', 'artwork.json', 'launcher.png', 'convert_art.py'):
                target = game / ('src/'+slug+'.c' if name == 'starter.c' else 'tests/rules_test.c' if name == 'rules_test.c' else 'src/sprites.h' if name == 'sprites.h' else 'tools/convert_art.py' if name=='convert_art.py' else 'assets/'+name)
                target.parent.mkdir(parents=True, exist_ok=True)
                source = ASSETS.parent/'tutorials'/name if self.tutorial_id in (2,3,4) and name in ('starter.c','rules_test.c') else ASSETS/name
                data = source.read_bytes()
                if name in ('starter.c', 'rules_test.c'): data = data.replace(b'@SLUG@', slug.encode())
                target.write_bytes(data)
            (game/'.mission-one').write_text(state['learnerId'])
            index = self.project/'games/README.md'
            with index.open('a') as out: out.write(f'\n- [{choices["title"]}]({slug}/README.md): Tutorial {self.tutorial_id} native game (draft).\n')
        if (game/'.mission-one').read_text() != state['learnerId']: raise ValueError('That game folder belongs to another project. It was preserved.')
        manifest = json.loads((game/'game.json').read_text())
        manifest['title'] = choices['title']
        manifest['launcher_icon'] = 'assets/launcher.p4i'
        manifest['assets'] = 'Original built-in ImageGen sprites; see assets/artwork.json; Arimo OFL presentation font'
        if not (game/'assets/launcher.p4i').exists():
            owned_commands.run([sys.executable,str(self.project/'scripts/pack-game-icon.py'),str(game/'assets/launcher.png'),'--output',str(game/'assets/launcher.p4i')],stdout=log,stderr=log,check=True,timeout=30)
        (game/'game.json').write_text(json.dumps(manifest, indent=2)+'\n')
        header = '\n'.join(['/* Managed mission choices; edit gameplay in the C source. */',
          '#define TUTORIAL_LEVEL '+str(self.tutorial_id),
          '#define GAME_TITLE '+json.dumps(choices['title']), '#define GAME_ID '+json.dumps(manifest['id']),
          '#define LAUNCHER_ID '+str(manifest['launcher_id'])+'U', '#define THEME_COLOR '+COLORS[choices['theme']]+'U',
          '#define TREASURE_GEM '+('1' if choices['treasure']=='gems' else '0'),
          '#define START_HEARTS '+('4' if choices.get('upgrade')=='extra-heart' else '3'),
          '#define MAGNET '+('1' if choices.get('upgrade')=='magnet' else '0'),
          '#define CHALLENGE '+('1' if choices.get('upgrade')=='challenge' else '0'), ''])
        (game/'src/choices.h').write_text(header)
        lesson_description = ('Mission 1: catch 10 treasures, avoid meteors. Drag across the playfield or use Left/Right. On the laptop, Space or Z starts/retries; Enter pauses; Escape returns to the launcher.' if self.tutorial_id == 1 else lesson_catalog()[self.tutorial_id-1]['description'])
        (game/'README.md').write_text(f'# {choices["title"]}\n\n{lesson_description}\n\nNative 768×480 RGB565; touch input 320×200. Bounded fixed-point motion. ImageGen art provenance in assets/artwork.json. Draft until physical acceptance.\n\nRun `workshop-mission check` after edits and `workshop-mission preview` to play. Build/tests/progress are recorded privately in .gamechangers/ inside this persistent project. The workshop automatically records observed play in the current checked game after its window closes; opening a preview or playing an arcade demo does not earn tutorial progress. Do not mark a playtest or completion manually. Device installation, SD contents and FPS acceptance remain separate; no OS flash is performed.\n')
        return game

    def scaffold(self, title=None, foundation_id=None):
        """Create only the active tutorial's owned folder; never rebuild existing work."""
        with self.build_lock():
            state=self.read()
            with self.connect() as con: self._active_revision(con)
            if not state.get('confirmed'): raise ValueError('Confirm your game idea before creating its files.')
            if foundation_id is not None:
                from foundations import foundation
                foundation(foundation_id)
                if state.get('foundationId') and state['foundationId'] != foundation_id:
                    raise ValueError('Keep the foundation chosen for this saved remix.')
            foundation_id = state.get('foundationId') or foundation_id
            game=self.game_dir(state); marker=game/'.mission-one'
            if game.exists():
                if not marker.exists() or marker.read_text()!=state['learnerId']:
                    raise ValueError('That game folder was preserved because its ownership is unknown.')
                return self.status()
            if title is not None:
                self.choose('title',title)
                self.change('scaffold-title',lambda s:s.update(confirmed=True))
                state=self.read()
            if self.tutorial_id == 1 and state.get('guidedChapter', 1) > 1:
                raise ValueError('Keep the same game in later chapters; restore its saved files before continuing.')
            if core2_mission.target_device(state) == 'core2-faces':
                with (self.directory/'mission-build.log').open('a') as log:
                    core2_mission.scaffold(game, state, log)
                if foundation_id and not state.get('foundationId'):
                    self.change('foundation-selected', lambda s:s.update(foundationId=foundation_id))
                return self.status()
            if self.tutorial_id < 5 and foundation_id is None:
                with (self.directory/'mission-build.log').open('a') as log:
                    self.prepare(log)
                return self.status()
            if not (state.get('intent') or {}).get('confirmed'):
                raise ValueError('Confirm your own game idea before creating its files.')
            try:
                with (self.directory/'mission-build.log').open('a') as log:
                    owned_commands.run([sys.executable,str(self.project/'scripts/new-game.py'),state['choices']['title'],
                                    '--slug',game.name,'--folder','GAMES/ARCADE',
                                    '--launcher-id', str(launcher_id(game, state['learnerId']))],cwd=self.project,
                                   stdout=log,stderr=log,check=True,timeout=30)
                marker.write_text(state['learnerId'])
                if state.get('weekendEvent'):
                    from weekend_native_game import P4_STUB
                    (game/'src'/(game.name+'.c')).write_text(P4_STUB.replace('@SLUG@', game.name))
                elif foundation_id is not None:
                    from foundations import write_source
                    write_source(game, foundation_id)
                    self.change('foundation-scaffolded', lambda s: s.update(foundationId=foundation_id))
            except BaseException:
                # This reserved folder did not exist before this locked operation.
                # Do not leave a partial template looking like an owned, finished
                # scaffold: the next call would otherwise skip it as existing work.
                # Preserve a replacement symlink or a foreign ownership marker.
                if game.is_dir() and not game.is_symlink() and (
                        not marker.exists() or marker.read_text() == state['learnerId']):
                    shutil.rmtree(game)
                raise
            return self.status()

    def _start_build(self, state, recovery_id=None):
        previous=state.get('build') or {}
        if previous.get('status')=='passed': state['lastWorkingBuild']=dict(previous)
        dispatched=self.execution_intent(state) or {}
        intent=dispatched if (dispatched.get('execution') or {}).get('status') in ('queued','building') else state.get('intent') or {}
        recovery = self._recovery(state)
        if recovery_id is not None and (not recovery or recovery.get('id') != recovery_id):
            raise ValueError('This saved-game recovery changed. Refresh before trying again.')
        self._building_intent_id=None if recovery else intent.get('id') if intent.get('confirmed') else None
        self._building_recovery_id=recovery.get('id')
        now=time.time()
        state.update(build={'status':'building','startedAt':now,'intentId':self._building_intent_id},completedAt=None)
        if recovery:
            recovery.update(status='checking', startedAt=now)
            state['recovery'] = recovery
        if self._building_intent_id and (state.get('intent') or {}).get('id') == self._building_intent_id:
            execution=state['intent'].setdefault('execution',{})
            self.clear_execution_verification(execution)
            execution.pop('failedAt',None)
            execution.update(status='building',startedAt=now)

    def _verified_build(self, state, build):
        previous=state.get('lastWorkingBuild')
        if previous and previous.get('sourceHash')!=build['sourceHash']:
            state['previousWorkingBuild']=previous
        state['build']=build
        state['lastWorkingBuild']=dict(build)
        recovery = self._recovery(state)
        if recovery and recovery.get('id') == build.get('recoveryId'):
            recovery.update(status='passed', checkedAt=time.time())

    def _finish_execution(self, status, source_hash=None):
        identity=getattr(self,'_building_intent_id',None)
        if identity: self.mark_intent_execution(identity,status,source_hash)

    def restore(self, revision, *, _locked=False):
        """Restore owned source from a verified snapshot; recheck before allowing play."""
        with nullcontext() if _locked else self.build_lock():
            from workshop_preview import Preview
            if Preview(self).status()['open']:
                raise ValueError('Close your game before restoring the earlier version.')
            with self.connect() as con: self._active_revision(con,revision)
            state=self.read(); target=self._restore_target(state)
            if not target:
                raise ValueError('There is no earlier checked version to restore yet.')
            source=self._snapshot_source(target,state); game=self.game_dir(state)
            backup=self.directory/'restore-backups'/str(uuid.uuid4())
            with build_snapshots.replace_game(game,source,backup):
                def restored(s):
                    s['choices']={**target.get('choices',{}),'nickname':s['choices'].get('nickname','skip')}
                    s.update(confirmed=True,build={'status':'needs-check','restoredFrom':target['sourceHash']},completedAt=None)
                    s['restoreBackup']=str(backup)
                    s['recovery']={'id':str(uuid.uuid4()),'sourceHash':target['sourceHash'],'status':'needs-check',
                                   'binding':self._recovery_binding(s),'savedBuild':target,'requestedAt':time.time()}
                self.change('game-restored',restored,revision)
        return self.status()

    def restore_and_check(self, revision, *, _locked=False):
        """One explicit action; no AI request and no credit for the failed idea."""
        deadline=time.monotonic()+540
        with nullcontext() if _locked else self.build_lock():
            restored=self.restore(revision,_locked=True)
            return self.build(False,_locked=True,recovery_id=restored['recovery']['id'],deadline=deadline)

    def _check_tab5(self, game, build, log, deadline):
        test_env, leak_checks = native_test_environment()
        test_env, cache_launcher = cache_environment(self.project, test_env)
        log.write('Compiler cache: '+('enabled (512 MB, content checked)' if cache_launcher else 'unavailable; ordinary compiler')+'. All checks still run.\n')
        if not leak_checks:
            log.write('Leak scan unavailable in task sandbox (proc/ptrace); address and undefined-behavior checks remain enabled.\n')
            log.flush()
        commands = [
            ['cmake','-S',str(self.project/'tools/p4-game-host'),'-B',str(build),'-G','Ninja','-DCMAKE_C_COMPILER=clang','-DP4_GAME='+game.name,'-DP4_ALLOW_DRAFT_GAME=ON',
             *tab5_preview_flags(build, test_env), '-DCMAKE_C_COMPILER_LAUNCHER='+(cache_launcher or '')],
            ['cmake','--build',str(build),'--parallel','4'],
            ['ctest','--test-dir',str(build),'--output-on-failure']]
        commands.extend(rules_commands(
            ['clang','-std=c11','-Wall','-Wextra','-Wconversion','-Wshadow','-Werror','-fsanitize=address,undefined','-fno-sanitize-recover=undefined','-fno-omit-frame-pointer',
             '-I'+str(self.project/'components/p4_game_api/include'),'-I'+str(self.project/'components/p4_cp437/include'),
            ], game/'tests/rules_test.c',
            [build/'p4_game_api/libp4_game_api.a',build/'p4_game_api/p4_cp437/libp4_cp437.a'],
            build/'mission_rules',cache_launcher))
        commands.append([str(build/'mission_rules')])
        for command in commands:
            owned_commands.run(command,cwd=self.project,env=test_env,stdout=log,stderr=log,check=True,timeout=build_step_timeout(deadline, command))
        compiler = next(Path('/opt/espressif/tools/riscv32-esp-elf').glob('*/riscv32-esp-elf/bin/riscv32-esp-elf-gcc'))
        package = build/(game.name+'.P4G')
        owned_commands.run([sys.executable,str(self.project/'scripts/build-game-package.py'),'--manifest',str(game/'game.json'),'--compiler',str(compiler),'--strip',str(compiler.with_name('riscv32-esp-elf-strip')),'--output',str(package),'--allow-dev'],cwd=self.project,stdout=log,stderr=log,check=True,timeout=build_step_timeout(deadline))
        from capture import fingerprints
        metadata = {'captureInputs':fingerprints(self.project, game),
                    'executable':str(build/'p4_game_host'), 'cartridge':str(package),
                    'cartridgeSha256':hashlib.sha256(package.read_bytes()).hexdigest(),
                    'leakCheck':'passed' if leak_checks else 'unavailable-in-task-sandbox',
                    'checks':['native-host-compile','ESP32-P4-cartridge','SDL-smoke','host-lifecycle','audio-timing','touch-events','gameplay-rules','768x480-bounds']}
        return package, metadata

    def build(self, prepare=True, *, _locked=False, recovery_id=None, deadline=None):
        with nullcontext() if _locked else self.build_lock():
            self.change('build-started', lambda s:self._start_build(s,recovery_id))
            if self._building_intent_id:
                self.acknowledge_execution_intent(self._building_intent_id)
                self.mark_intent_execution(self._building_intent_id,'building')
            logfile = self.directory/'mission-build.log'
            try:
                with logfile.open('w') as log:
                    game = self.prepare(log) if prepare else self.game_dir()
                    if not (game/'game.json').exists(): raise ValueError('Build your first version before checking changes.')
                    build = self.project/'build-host'/('mission-'+game.name)
                    tested_source = self.source_hash()
                    tested_choices = {k:v for k,v in self.read()['choices'].items() if k!='nickname'}
                    current_game = self.read()
                    if current_game.get('weekendEvent'):
                        from weekend_native_game import require_authored
                        require_authored(game, current_game)
                    if core2_mission.target_device(current_game) == 'core2-faces':
                        package, metadata = core2_mission.check(game, build, log, deadline)
                    else:
                        package, metadata = self._check_tab5(game, build, log, deadline)
                    source_hash = self.source_hash()
                    if source_hash != tested_source or tested_choices != {k:v for k,v in self.read()['choices'].items() if k!='nickname'}:
                        raise ValueError('The game changed while it was being checked. Run check again.')
                    recovery=self._recovery(self.read())
                    if self._building_recovery_id and (recovery.get('id')!=self._building_recovery_id or recovery.get('sourceHash')!=source_hash):
                        raise ValueError('The recovered source changed. Save a new idea before checking different changes.')
                    snapshot_root=core2_mission.snapshot_root(self.directory/'mission-builds',metadata)
                    snapshot=build_snapshots.publish(snapshot_root,game,package,source_hash,self.read()['learnerId'])
                    if self.source_hash()!=source_hash or tested_choices!={k:v for k,v in self.read()['choices'].items() if k!='nickname'}:
                        raise ValueError('The game changed while saving its checked version. Run check again.')
                    self.change('build-verified',lambda s:self._verified_build(s,{**metadata,'status':'passed','sourceHash':source_hash,
                        'recoveryId':self._building_recovery_id, 'choices':tested_choices,
                        'checkedAt':time.time(), 'snapshot':str(snapshot)}))
                    self._finish_execution('passed', source_hash)
            except Exception as error:
                try:
                    with logfile.open('a') as log: log.write('\nCheck failed: '+type(error).__name__+': '+str(error)[:2000]+'\n')
                except OSError: pass
                def failed(s):
                    s['build'].update(status='failed')
                    recovery=self._recovery(s)
                    if recovery and recovery.get('id')==self._building_recovery_id: recovery.update(status='failed',failedAt=time.time())
                self.change('build-failed',failed)
                self._finish_execution('failed')
                raise ValueError('The game needs a fix. Read '+str(logfile)+' and run workshop-mission check again.')
        return self.status()

    def _require_requested_version(self, state):
        if self.recovery_ready(state): return
        execution=(state.get('intent') or {}).get('execution')
        if execution and (execution.get('status')!='passed' or execution.get('sourceHash')!=(state.get('build') or {}).get('sourceHash')):
            raise ValueError('The requested game version is still being built or needs a fix. Its earlier game stays saved.')

    def preview(self, via_desktop=False):
        state=self.status()
        self._require_requested_version(state)
        if via_desktop:
            if not state['testsCurrent']: raise ValueError('Build and check your latest game first.')
            from preview_handoff import request_preview
            return request_preview(self,state)
        if os.environ.get("CODEX_WORKSHOP_LAB") == "true":
            from workshop_preview import Preview
            result=Preview(self).open()
            return self._record_preview_opened(result)
        state = self.status()
        if not state['testsCurrent']: raise ValueError('Build and check your latest game first.')
        from quick_build import environment
        log = (self.directory/'mission-preview.log').open('a')
        process = subprocess.Popen([state['build']['executable']], cwd=self.project, env={**environment(),'SDL_SHUTDOWN_DBUS_ON_QUIT':'1'},
                         stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
        log.close()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            return self._record_preview_opened({'opened':True,'sourceHash':state['build']['sourceHash']})
        raise ValueError('The preview could not stay open here. Use My mission → Play my game in the workshop toolbar, and read .gamechangers/mission-preview.log if it fails.')

    def _record_preview_opened(self, result):
        if result.get('opened') is not True: return result
        state=self.status(); build=state.get('build') or {}; intent=state.get('intent') or {}
        if self._recovery(state): return result
        execution=intent.get('execution') or {}
        # A window alone is not evidence that this requested version is running.
        if (state.get('testsCurrent') and result.get('sourceHash') == build.get('sourceHash') and
                execution.get('status')=='passed' and execution.get('sourceHash')==build.get('sourceHash')):
            self.mark_intent_preview(intent['id'],build['sourceHash'])
        return result


def migrate_progress(project=PROJECT, legacy=LEGACY_STATE):
    """Boot-only migration into the persistent, sandbox-writable project root.

    Keep the legacy DB for rollback; never overwrite a destination's newer state.
    The private course state is excluded locally from Git, while game source,
    game.json, and art stay in the normal game folder for future commits.
    """
    project, legacy = Path(project), Path(legacy)
    target = project / '.gamechangers'
    target.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(target, 0o700)
    with (target/'.migration.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        destination = target/'missions.sqlite'
        source = legacy/'missions.sqlite'
        if not destination.exists() and source.exists():
            temporary = target/'missions.sqlite.migrating'
            try:
                with sqlite3.connect('file:'+str(source)+'?mode=ro', uri=True) as old, sqlite3.connect(temporary) as new:
                    old.backup(new)
                    row = new.execute('SELECT data FROM progress WHERE id=1').fetchone()
                    if not row or json.loads(row[0]).get('schema') != 1:
                        raise ValueError('The saved mission needs attention; migration did not reset it.')
                os.chmod(temporary, 0o600)
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
            for name in ('mission-builds', 'mission-build.log', 'mission-preview.log'):
                src, dst = legacy/name, target/name
                if src.exists() and not dst.exists():
                    if src.is_dir(): shutil.copytree(src, dst)
                    else: shutil.copy2(src, dst)
        # Local exclusion avoids changing the upstream repository's tracked files.
        if (project/'.git').exists():
            path = subprocess.run(['git','rev-parse','--git-path','info/exclude'], cwd=project,
                                  check=True, capture_output=True, text=True).stdout.strip()
            exclude = Path(path)
            if not exclude.is_absolute(): exclude = project/exclude
            exclude.parent.mkdir(parents=True, exist_ok=True)
            text = exclude.read_text() if exclude.exists() else ''
            if '/.gamechangers/' not in text.splitlines():
                exclude.write_text(text.rstrip()+'\n# Private workshop progress; keep out of GitHub.\n/.gamechangers/\n')
    return target


def install_defaults(home=Path('/config/.codex')):
    """Versioned initial migration; preserve later user choices and all other TOML."""
    install_agent_defaults(home)
    install_policy_defaults(home)
    home.mkdir(parents=True,exist_ok=True)
    with _locked(home):
        _install_model_defaults(home)


def _install_model_defaults(home):
    marker = home/'workshop-model-defaults.json'
    version = json.loads(marker.read_text()).get('schema', 0) if marker.exists() else 0
    if version >= 3: return
    path = home/'config.toml'
    old = path.read_text() if path.exists() else ''
    if version == 2:
        revised = upgrade_sol(old, ('model',))
        if revised != old:
            _atomic_private(path, revised)
        _atomic_private(marker, json.dumps({'schema': 3, 'model': MODEL}) + '\n')
        return
    revised = patch_config(old, {('model',): MODEL, ('model_reasoning_effort',): 'xhigh'})
    backup = home/'config.before-mission-one.toml'
    if old and not backup.exists():
        _atomic_private(backup, old)
    _atomic_private(path, revised)
    _atomic_private(marker, json.dumps({'schema':3,'model':MODEL,'effort':'xhigh'}) + '\n')



def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description='Save, build, check and play native game tutorials.')
    subs=parser.add_subparsers(dest='command',required=True)
    for name in ('status','confirm','build','check','preview','begin-build'): subs.add_parser(name)
    choose=subs.add_parser('choose');choose.add_argument('field');choose.add_argument('value')
    intent=subs.add_parser('intent');intent.add_argument('description');intent.add_argument('--category',default='custom');intent.add_argument('--example-id');intent.add_argument('--id')
    confirm_intent=subs.add_parser('confirm-intent');confirm_intent.add_argument('id',nargs='?')
    scaffold=subs.add_parser('scaffold');scaffold.add_argument('--title');scaffold.add_argument('--foundation')
    select=subs.add_parser('select');select.add_argument('tutorial',type=int)
    chapter=subs.add_parser('chapter');chapter.add_argument('chapter',type=int)
    subs.add_parser('restore')
    subs.add_parser('studio-list')
    studio_new=subs.add_parser('studio-new');studio_new.add_argument('--request-id',required=True)
    studio_select=subs.add_parser('studio-select');studio_select.add_argument('creation_id')
    capture=subs.add_parser('capture',help='Capture checked native frames without opening a window or recording play.')
    capture.add_argument('--replay',help='Bounded JSON replay file; defaults to the opening screen.')
    args=parser.parse_args();progress=Progress()
    try:
        if args.command not in ('status','studio-list'): progress.assert_task_scope()
        if args.command=='studio-list':
            course=progress.course_status(); result={k:course[k] for k in ('activeStudioCreation','studioCreations')}
        elif args.command in ('studio-new','studio-select'):
            from quick_build import studio_action
            result=studio_action('new' if args.command=='studio-new' else 'select',
                                args.request_id if args.command=='studio-new' else args.creation_id,progress.read()['revision'])
        elif args.command=='choose': result=progress.choose(args.field,args.value)
        elif args.command=='intent': result=progress.save_intent(args.description,args.category,args.example_id,progress.read()['revision'],args.id)
        elif args.command=='confirm-intent': result=progress.confirm_intent(args.id,progress.read()['revision'])
        elif args.command=='scaffold': result=progress.scaffold(args.title,args.foundation)
        elif args.command=='select': result=progress.select_tutorial(args.tutorial,progress.read()['revision'])
        elif args.command=='chapter': result=progress.select_chapter(args.chapter,progress.read()['revision'])
        elif args.command=='restore': result=progress.restore(progress.read()['revision'])
        elif args.command=='begin-build':
            from workshop_flow import begin
            result=begin(progress)
        elif args.command=='check': result=progress.build(False)
        elif args.command=='preview':
            from weekend_preview import writer_preview
            result=writer_preview(progress)
        elif args.command=='capture':
            from capture import run_capture
            result=run_capture(progress,args.replay)
        else: result=getattr(progress,args.command)()
        print(json.dumps(result,indent=2))
    except ValueError as error: parser.exit(1,str(error)+'\n')

if __name__=='__main__': main()
