"""Register the weekend booth's fixed Codex controls on the local learner service."""
import argparse
import os
from pathlib import Path
import stat
import tempfile


def native(before, *, undo=False):
    anchor = "            if self.path.startswith('/native/voice-call/'):\n"
    body = """            if self.path.startswith('/native/weekend-call/'):
                from weekend_codex_call import handle
                return self.reply(200, handle(self.path.removeprefix('/native/weekend-call/'), body))
"""
    size = "('/native/questions/answer','/native/voice-call/start')"
    bigger = "('/native/questions/answer','/native/voice-call/start','/native/weekend-call/start')"
    obsolete = "return self.download(question_speech.read_aloud(body), 'audio/wav', 'workshop-question.wav')"
    no_local_voice = "return self.reply(410, {'error': 'Read the question in Workshop, or ask your instructor for help.'})"
    if undo:
        if all(piece not in before for piece in (body, bigger, no_local_voice)):
            return before
        if any(before.count(piece) != 1 for piece in (body + anchor, bigger, no_local_voice)):
            raise ValueError('Unrecognized installed Weekend Arcade voice interface')
        source = before.replace(body + anchor, anchor).replace(bigger, size).replace(no_local_voice, obsolete)
        compile(source, 'native_desktop.py', 'exec')
        return source
    if before.count(body) == 1 and before.count(bigger) == 1 and no_local_voice in before:
        return before
    if before.count(anchor) != 1 or before.count(size) != 1 or before.count(obsolete) != 1 or body in before:
        raise ValueError('Expected the signed R43 Workshop voice interface')
    source = before.replace(anchor, body + anchor).replace(size, bigger).replace(obsolete, no_local_voice)
    compile(source, 'native_desktop.py', 'exec')
    return source


def native_with_delivery(before, *, undo=False):
    changed = native(before, undo=undo)
    anchor = "    ThreadingHTTPServer(('127.0.0.1', 8787), Handler).serve_forever()"
    hooked = "    from weekend_delivery import start_monitor as start_weekend_delivery\n    start_weekend_delivery()\n" + anchor
    if changed.count(anchor) != 1:
        raise ValueError('Unrecognized native service startup for Weekend delivery')
    if undo:
        return changed.replace(hooked, anchor)
    return changed if hooked in changed else changed.replace(anchor,hooked)


def shell(before, *, undo=False):
    begin = 'questions=createQuestions({document,fetch,'
    end = 'const systemControls=createSystemControls('
    disabled = 'questions=createQuestions({document,fetch,speech:null,Utterance:null,AudioPlayer:null,'
    remove = "document.querySelector('#kid-question-panel [data-listen]')?.remove();"
    if undo:
        if disabled not in before and remove not in before:
            return before
        if before.count(disabled) != 1 or before.count(remove + '\n' + end) != 1:
            raise ValueError('Unrecognized installed Weekend Arcade question panel')
        return before.replace(disabled, begin).replace(remove + '\n' + end, end)
    if disabled in before and remove in before:
        return before
    if before.count(begin) != 1 or before.count(end) != 1:
        raise ValueError('Expected the signed R43 question panel')
    return before.replace(begin, disabled).replace(end, remove + '\n' + end)


# Signed learner images own these files. Keep the creation marker within the
# existing SQLite transaction and keep normal curriculum admission independent.
PROGRESS_HOOKS = {
    'workshop_preview.py': [
        ("""        with self.progress.build_lock(), self.locked():
            executable,source_hash=self._checked""",
         """        with self.progress.build_lock(), self.locked():
            from weekend_preview import other_preview
            if other_preview(self):
                raise ValueError('Another saved game is playing. Close its window before opening this game on the laptop.')
            executable,source_hash=self._checked"""),
        ("""        if not actual:
            self.record.unlink(missing_ok=True)""",
         """        if not actual:
            from weekend_preview import other_preview
            if other_preview(self):
                return {'closed':False, 'otherGameOpen':True}
            self.record.unlink(missing_ok=True)"""),
    ],
    'arcade.py': [
        ("""            if Preview(self.progress).current():""",
         """            from weekend_preview import other_preview
            preview = Preview(self.progress)
            if preview.current() or other_preview(preview):"""),
    ],
    'missions.py': [
        ("""        elif args.command=='preview': result=progress.preview(via_desktop=True)""",
         """        elif args.command=='preview':
            from weekend_preview import writer_preview
            result=writer_preview(progress)"""),
        ("""                marker.write_text(state['learnerId'])
                if foundation_id is not None:""",
         """                marker.write_text(state['learnerId'])
                if state.get('weekendEvent'):
                    from weekend_native_game import P4_STUB
                    (game/'src'/(game.name+'.c')).write_text(P4_STUB.replace('@SLUG@', game.name))
                elif foundation_id is not None:"""),
        ("""                    if core2_mission.target_device(self.read()) == 'core2-faces':""",
         """                    current_game = self.read()
                    if current_game.get('weekendEvent'):
                        from weekend_native_game import require_authored
                        require_authored(game, current_game)
                    if core2_mission.target_device(current_game) == 'core2-faces':"""),
    ],
    'device_send.py': [
        ('in args for worker in (WORKER, CORE2_WORKER)', "in args for worker in (WORKER, CORE2_WORKER, WORKER.with_name('weekend_install.py'))"),
        ("""    game = progress.game_dir(state)
    project = progress.project.resolve(strict=True)""",
         """    game = progress.game_dir(state)
    if state.get('weekendEvent'):
        from weekend_native_game import require_authored
        require_authored(game, state)
    project = progress.project.resolve(strict=True)"""),
    ],
    'studio_prompts.py': [
        ('    return """Quick build: help us make a game in P4-Game-Console.',
         '''    if state.get('weekendEvent'):
        from weekend_preview import weekend_build_guide
        return weekend_build_guide(state, progress.game_dir(state))
    return """Quick build: help us make a game in P4-Game-Console.'''),
        ('def model_settings(state, *, building=False):', """def model_settings(state, *, building=False):
    if state.get('weekendEvent') is True:
        from weekend_preview import weekend_settings
        return weekend_settings(state)"""),
        ("    return {'model_reasoning_effort': settings['effort'],",
         """    return {'model_reasoning_effort': settings['effort'],
            **({'service_tier': 'fast', 'features.fast_mode': True} if settings.get('serviceTier') == 'fast' else {}),"""),
    ],
    'quick_build.py': [
        ("        window = app_window(env)\n        thread_id = create_chat(env, 'build')",
         """        # A signed Weekend click opens an authenticated thread by deep link. No
        # window shortcut is sent. The desktop helper can be minimized while
        # the child is in the Weekend browser.
        native_weekend = (state.get('weekendEvent') is True and os.environ.get('CODEX_NATIVE') == 'true'
                          and os.environ.get('CODEX_WORKSHOP_LAB') == 'true')
        window = None if native_weekend else app_window(env)
        thread_id = create_chat(env, 'build')"""),
    ],
    'studio.py': [
        ("""            if Preview(self).status()['open']:
                raise ValueError('Close your game window before making another creation.')""",
         """            if not weekend and Preview(self).status()['open']:
                raise ValueError('Close your game window before making another creation.')"""),
        ("""                if Preview(self).current():
                    raise ValueError('Close your game window before making another creation.')""",
         """                from weekend_preview import check_creation_preview
                check_creation_preview(Preview(self), weekend)"""),
        ("        return selected, items", """            if state.get('weekendEvent'):
                items[-1]['weekendEvent'] = True
        return selected, items"""),
        ("if self._studio_active(con) or self._record(con, 1)['guidedChapters']",
         """regular = con.execute("SELECT 1 FROM studio_creations WHERE coalesce(json_extract(data,'$.weekendEvent'),0)=0 LIMIT 1").fetchone()
        if regular or self._record(con, 1)['guidedChapters']"""),
        ('def create_studio(self, request_id, revision, foundation_id=None):',
         'def create_studio(self, request_id, revision, foundation_id=None, *, weekend=False):'),
        ("                if foundation_id is not None:\n                    from arcade import Arcade",
         "                if weekend or foundation_id is not None:\n                    from arcade import Arcade"),
        ("                    self._leave_guided_chapter(con)\n                    self._archive_active_studio(con)\n                    identity =",
         "                    if not weekend:\n                        self._leave_guided_chapter(con)\n                    self._archive_active_studio(con)\n                    identity ="),
        ("if json.loads(prior[1]).get('foundationId') != foundation_id:",
         "if (json.loads(prior[1]).get('foundationId') != foundation_id\n                            or bool(json.loads(prior[1]).get('weekendEvent')) != weekend):"),
        ('                    self._require_studio_unlocked(con)\n                    if foundation_id',
         '                    if not weekend:\n                        self._require_studio_unlocked(con)\n                    if foundation_id'),
        ("                    state['gameDevice'] = legacy.get", """                    if weekend:
                        state['weekendEvent'] = True
                    state['gameDevice'] = legacy.get"""),
        ("""                self._require_studio_unlocked(con)
                target = con.execute('SELECT data FROM studio_creations WHERE id=?', (identity,)).fetchone()
                if not target:""", """                target = con.execute('SELECT data FROM studio_creations WHERE id=?', (identity,)).fetchone()
                if not target or not json.loads(target[0]).get('weekendEvent'):
                    self._require_studio_unlocked(con)
                if not target:"""),
    ],
    'tutorials.py': [
        ("'unlocked':number == 1 or number in records or number == 5 and chapters[-1]['completed']",
         """'unlocked':number == 1 or number in records and (number != 5 or any(
                           not creation.get('weekendEvent') for creation in creations)) or number == 5 and chapters[-1]['completed']"""),
    ],
    'voice_handoff.py': [
        ("if value == {'action': 'desktop-status'}:", "if value in ({'action': 'desktop-status'}, {'action': 'weekend-desktop-idle'}):"),
        ("                return {'nativeReady': ready}", """                if value['action'] == 'weekend-desktop-idle':
                    return {'nativeReady': ready, 'idleForWeekendStart': bool(ready and not self.active
                            and self.activity is not None and self.activity.snapshot('')['idleDesktop'])}
                return {'nativeReady': ready}"""),
    ],
}


def progress_hook(name, source, *, undo=False):
    if name == 'voice_handoff.py':
        # A signed station's Codex-call overlay also observes the managed call.
        # Preserve that expression on install and restore its exact original layout on rollback.
        opening = "            return {'ready': bool(self.active.get(thread)),"
        managed = "            return {'ready': bool(self.active.get(thread)) or bool(managed and managed.get('ready')),"
        if managed in source:
            opening = managed
            separator = '\n                    '
        else:
            separator = ' '
        activity = "'activity': self.activity.snapshot(thread)}"
        original = opening + separator + activity
        installed = opening + " 'writerPending': thread in self.builds,\n                    " + activity
        if source.count(original) + source.count(installed) != 1:
            raise ValueError('Unexpected Weekend game writer observation')
        source = source.replace(installed, original) if undo else source.replace(original, installed)
        # Only signed desktop releases have this additional policy. A bare
        # course image applies model_settings directly without a relay override.
        if "and authorized(thread):" in source and "'thread/settings/update', 'turn/start')" in source:
            old = "                settings = model_settings({})"
            new = """                from weekend_preview import relay_settings
                settings = relay_settings(thread, model_settings)"""
            if source.count(old) + source.count(new) != 1:
                raise ValueError('Unexpected Workshop relay model policy')
            source = source.replace(new, old) if undo else source.replace(old, new)
    if name == 'studio_prompts.py':
        # Earlier signed updates resolved only the ISO preference.
        source = source.replace('from weekend_preview import weekend_settings\n        return weekend_settings()',
                                'from weekend_preview import weekend_settings\n        return weekend_settings(state)')
        # Earlier stations prepended a note to the full course instructions.
        # Absorb the complete legacy hook, leaving one unambiguous anchor.
        anchor = PROGRESS_HOOKS[name][0][0]
        prefix = ("    weekend = ''\n    if state.get('weekendEvent'):\n"
                  "        from weekend_native_game import BUILD_GUIDE\n")
        suffix = anchor.replace('return ', 'return weekend + ')
        for body in ('        weekend = BUILD_GUIDE\n',
                     '        from weekend_preview import WEEKEND_PLAYTEST_GUIDE\n'
                     '        weekend = BUILD_GUIDE + WEEKEND_PLAYTEST_GUIDE\n'):
            source = source.replace(prefix + body + suffix, anchor, 1)
    for old, new in PROGRESS_HOOKS[name]:
        # Some edits add a line immediately before their original anchor.
        # Count that shorter form only outside the complete installed edit.
        installed = source.count(new)
        original = source.replace(new, '').count(old)
        if installed + original != 1:
            raise ValueError('Unexpected Weekend project interface in ' + name)
        if undo and installed:
            source = source.replace(new, old, 1)
        elif not undo and original:
            source = source.replace(old, new, 1)
    compile(source, name, 'exec')
    return source


def install(root, *, undo=False):
    sources = {'usr/local/lib/codex-tools/native_desktop.py': native_with_delivery,
               'usr/share/codex-desktop/flash/kid/shell.js': shell}
    from functools import partial
    sources.update({'usr/local/lib/codex-tools/' + name: partial(progress_hook, name) for name in PROGRESS_HOOKS})
    pending = []
    for relative, transform in sources.items():
        dest = root / relative
        if dest.is_symlink() or not dest.is_file():
            raise ValueError('Missing native learner interface: ' + relative)
        before = dest.read_text()
        after = transform(before, undo=undo)
        if before != after:
            pending.append((dest, after))
    for dest, source in pending:
        replace(dest, source)


def replace(dest, source):
    mode = dest.stat()
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(source.encode())
            tmp.flush()
            if os.geteuid() == 0:
                os.fchown(tmp.fileno(), mode.st_uid, mode.st_gid)
            os.fchmod(tmp.fileno(), stat.S_IMODE(mode.st_mode))
            os.replace(name, dest)
        finally:
            name.unlink(missing_ok=True)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--root', type=Path, required=True)
    cli.add_argument('--remove-hooks', action='store_true',
                     help='Restore the underlying Workshop hooks during a station package upgrade.')
    args = cli.parse_args()
    install(args.root, undo=args.remove_hooks)
