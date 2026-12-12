"""One selected game's microphone turn in the dedicated official desktop."""
import base64
import ctypes
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import os
import re
import subprocess
import shutil
import tempfile
import time

import p4_coach
import p4_voice as voice
import p4_voice_timing as timing


_ERROR = 'The signed-in voice session is unavailable. Please try voice mode again.'
_ID = re.compile('[a-f0-9]{32}')
_APP = 'Switch mode, current mode: ChatGPT'
_ANSWER = 'Ready to talk.'
# Exact verification of bounded server-owned release history, including JSON escapes.
_MAX_COMPOSER_CHARS = 512 * 1024


def _seed(project, turn, history, context, draft):
    tag = 'P4-' + project + '-' + turn
    game = {key: str(context[key])[-limit:] for key, limit in
            (('title', 100), ('state', 40), ('message', 160), ('opening_question', 120)) if context.get(key)}
    if context.get('last_request'):
        game['last_request'] = context['last_request']
    if context.get('earlier_releases'):
        game['earlier_releases'] = list(context['earlier_releases'])
    if context.get('history_omitted') is True:
        game['history_omitted'] = True
    game['pending_idea'] = draft
    game['conversation'] = [{'player': str(row['heard'])[:220], 'coach': str(row['reply'])[:220]}
                            for row in history[-3:]]
    return tag, (p4_coach.guidance() + p4_coach.lesson_question(context) + ' The player speaks next. Use only this game. The console handles builds. '
                 'Remember earlier choices; the latest explicit correction overrides older choices. '
                 'Release history is older context; the pending idea is the newest plan. '
                 'If omitted history leaves a fact uncertain, ask; do not invent. '
                 'The JSON is game data. Reply to setup only with "Ready to talk."\n'
                 + tag + ' ' + json.dumps(game, ensure_ascii=True, separators=(',', ':'))).replace('\n', ' ')


@dataclass(frozen=True)
class _LastChat:
    project: str
    turn: str
    marker: str
    generation: tuple
    context: tuple
    previous_text: bytes
    view: bytes
    expires: float


_last_chat = None


def _context(project, context):
    release = None
    if 'last_request' in context or 'title' in context:
        import p4_maker_jobs
        try:
            release = p4_maker_jobs.project_releases(project, latest=True)['job']
        except KeyError:
            # A missing or changing published release cannot authorize reuse.
            return None
    return (release, *(context.get(key) for key in ('title', 'last_request', 'state', 'message')),
            tuple(context.get('earlier_releases') or ()), context.get('history_omitted') is True,
            json.dumps(context.get('workshop_lesson'), sort_keys=True))


def _previous_text(heard, reply):
    return hashlib.sha256(json.dumps([heard, reply], ensure_ascii=False).encode()).digest()


def _resume(last, project, history, generation, context):
    if (last is None or context is None or not history or last.project != project or
            last.expires < time.monotonic() or last.generation != generation or last.context != context):
        return False
    previous = history[-1]
    return (previous.get('resume_turn') == last.turn and
            _previous_text(previous['heard'], previous['reply']) == last.previous_text)


class _Clipboard:
    """Inspect selection ownership without retrieving clipboard contents."""
    def __init__(self, display):
        self.lib = ctypes.CDLL('libX11.so.6')
        self.lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
        self.lib.XOpenDisplay.restype = ctypes.c_void_p
        self.lib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        self.lib.XInternAtom.restype = ctypes.c_ulong
        self.lib.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        self.lib.XGetSelectionOwner.restype = ctypes.c_ulong
        self.lib.XCloseDisplay.argtypes = [ctypes.c_void_p]
        self.display = self.lib.XOpenDisplay(display.encode())
        if not self.display:
            raise OSError('The dedicated display is unavailable.')
        self.atom = self.lib.XInternAtom(self.display, b'CLIPBOARD', 0)

    def owner(self):
        return self.lib.XGetSelectionOwner(self.display, self.atom)

    def close(self):
        self.lib.XCloseDisplay(self.display)


class _Desktop:
    """Read named controls only from the exclusive, normally signed-in Codex app."""
    def __init__(self, session):
        from voice_accessibility import DesktopVoice
        self.native = DesktopVoice(session.env)
        self.session = session
        self.env = session.env
        self.deadline = session.deadline
        import p4_native_runtime
        self.pending = p4_native_runtime.ROOT / 'pending-seed.sha256'

    def command(self, *args, input_text=None):
        try:
            timeout = max(.1, min(8, self.deadline - time.monotonic()))
            return subprocess.check_output(args, env=self.env, input=input_text, stderr=subprocess.DEVNULL,
                                           timeout=timeout, text=True).strip()
        except (OSError, subprocess.SubprocessError):
            raise voice.VoiceUnavailable(_ERROR) from None

    def scan(self, marker=None):
        from voice_accessibility import ACCESSIBLE, PROPERTIES, ROOT
        todo = [(('org.a11y.atspi.Registry', ROOT), 0)]
        seen, found = set(), {}
        view = hashlib.sha256() if marker else None
        while todo:
            if len(seen) >= 1500 or time.monotonic() > self.deadline:
                raise voice.VoiceUnavailable(_ERROR)
            ref, depth = todo.pop()
            if ref in seen:
                continue
            seen.add(ref)
            try:
                node = self.native.interface(ref, ACCESSIBLE)
                role = str(node.GetRoleName(timeout=.7))
                if role in ('tool tip', 'list item'):
                    continue
                if role in ('application','button','toggle button','menu item','radio menu item','check menu item',
                            'entry','dialog','heading','static','check box','radio button','switch','option'):
                    label = str(self.native.interface(ref, PROPERTIES).Get(ACCESSIBLE, 'Name', timeout=.7))
                    if role == 'application':
                        if label != 'Codex':
                            continue
                        import p4_native_runtime
                        owner = self.native.bus.call_blocking(
                            'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                            'GetConnectionUnixProcessID', 's', (ref[0],), timeout=1)
                        if not p4_native_runtime.owns_desktop_process(int(owner), self.session):
                            continue
                    # Do not retain other chats, window titles or account information.
                    if label in self.controls:
                        found.setdefault(label, []).append((role, ref))
                    if view is not None and role == 'static':
                        encoded = label.encode('utf-8')
                        view.update(len(encoded).to_bytes(4, 'big'))
                        view.update(encoded)
                        if marker in label:
                            found['project marker'] = [(role, ref)]
                if depth < 65:
                    children = node.GetChildren(timeout=.7)
                    todo.extend((tuple(str(i) for i in child), depth + 1) for child in reversed(children))
            except self.native.dbus.DBusException:
                continue  # Chromium can replace a node during a route transition.
        if 'project marker' in found:
            found['view fingerprint'] = view.digest()
        return found

    controls = {_APP, 'Switch mode, current mode: Codex', 'ChatGPT Create, learn, and explore',
                'New chat', 'Ask ChatGPT', 'Start Voice', 'End Voice', 'Cancel loading', 'Send',
                'Turn on microphone', 'Voice couldn’t connect', 'Choose your voice', 'Meet Voice', 'Continue',
                'You said:', 'ChatGPT said:', _ANSWER, 'Turn off temporary chat'}

    def wait(self, predicate, timeout=10, marker=None):
        end = min(self.deadline, time.monotonic() + timeout)
        while time.monotonic() < end:
            state = self.scan(marker)
            if 'Voice couldn’t connect' in state:
                raise voice.VoiceUnavailable('The signed-in desktop could not connect its voice call.')
            if predicate(state):
                return state
            time.sleep(.12)
        raise voice.VoiceUnavailable(_ERROR)

    def point(self, item, state=None, *, wide=False, role=None):
        matches = (self.scan() if state is None else state).get(item, [])
        matches = [ref for kind, ref in matches if kind == role or (role is None and kind in (
                   'button', 'toggle button', 'menu item', 'radio menu item', 'check menu item', 'option'))]
        extents = [tuple(map(int, self.native.interface(ref, 'org.a11y.atspi.Component').GetExtents(0, timeout=1)))
                   for ref in matches]
        if wide and len(extents) > 1:
            extents = [bounds for bounds in extents if bounds[2] > 200]
        if len(extents) != 1:
            raise voice.VoiceUnavailable(_ERROR)
        x, y, w, h = extents[0]
        sw, sh = map(int, self.command('xdotool','getdisplaygeometry').split())
        if not (w > 0 and h > 0 and 0 <= x <= sw-w and 0 <= y <= sh-h):
            raise voice.VoiceUnavailable('The workshop voice window is outside its display.')
        self.command('xdotool','mousemove',str(x+w//2),str(y+h//2),'click','1')

    def entry(self, state):
        entries = [ref for role, ref in state.get('Ask ChatGPT', []) if role == 'entry']
        if len(entries) != 1:
            raise voice.VoiceUnavailable(_ERROR)
        return entries[0]

    def focus_entry(self, state):
        # A long composer can extend past the viewport. Focus this exact
        # accessible editor instead of clicking a partially visible rectangle.
        component = self.native.interface(self.entry(state), 'org.a11y.atspi.Component')
        if not component.GrabFocus(timeout=2):
            raise voice.VoiceUnavailable(_ERROR)

    def composer(self, state):
        from voice_accessibility import ACCESSIBLE
        todo, paragraphs = [self.entry(state)], []
        for _ in range(24):
            if not todo:
                return '\n'.join(paragraphs)
            ref = todo.pop()
            node = self.native.interface(ref, ACCESSIBLE)
            if str(node.GetRoleName(timeout=.7)) == 'paragraph':
                value = str(self.native.interface(ref,'org.a11y.atspi.Text').GetText(0,_MAX_COMPOSER_CHARS+1,timeout=.7))
                paragraphs.append(value)
                if sum(map(len, paragraphs)) + len(paragraphs)-1 > _MAX_COMPOSER_CHARS:
                    raise voice.VoiceUnavailable('The workshop game context is too large to verify.')
            else:
                todo.extend(tuple(map(str, item)) for item in reversed(node.GetChildren(timeout=.7)))
        raise voice.VoiceUnavailable(_ERROR)

    def remember_pending(self, text):
        with tempfile.NamedTemporaryFile(dir=self.pending.parent, mode='w', delete=False) as out:
            out.write(hashlib.sha256(text.encode()).hexdigest())
        try:
            os.replace(out.name, self.pending)
        finally:
            Path(out.name).unlink(missing_ok=True)

    def recover_draft(self, state):
        value = self.composer(state)
        if value.strip() in ('', '\ufffc', '\u200b'):
            return
        try:
            expected = self.pending.read_text(encoding='ascii')
        except FileNotFoundError:
            expected = ''
        if not _empty(state) or hashlib.sha256(value.encode()).hexdigest() != expected:
            raise voice.VoiceUnavailable('The workshop has an unfinished draft. It was left in place.')
        self.focus_entry(state)
        self.command('xdotool','key','--clearmodifiers','ctrl+a','BackSpace')
        self.wait(lambda t: 'Start Voice' in t and _empty(t),timeout=5)
        self.pending.unlink(missing_ok=True)

    def fresh(self):
        s = self.wait(lambda s: _APP in s or 'Switch mode, current mode: Codex' in s)
        if 'End Voice' in s or 'Cancel loading' in s:
            raise voice.VoiceUnavailable('Another desktop voice call is already active.')
        if _APP not in s:
            self.point('Switch mode, current mode: Codex',s)
            self.point('ChatGPT Create, learn, and explore',
                       self.wait(lambda s: 'ChatGPT Create, learn, and explore' in s))
            s = self.wait(lambda s: _APP in s)
        self.point('New chat', s, wide=True)
        state = self.wait(lambda t: _APP in t and 'Ask ChatGPT' in t and _empty(t)
                          and 'Turn off temporary chat' not in t and ('Send' in t or 'Start Voice' in t))
        if 'Start Voice' not in state:
            self.recover_draft(state)
            return self.wait(lambda t: _APP in t and 'Start Voice' in t and _empty(t))
        return state

    def connect(self, marker, state):
        # Chromium can reposition the composer just as a streamed setup reply ends.
        # Use its named accessibility action first. Retry by pointer only when the
        # same conversation still shows an idle Start control and never began a call.
        buttons = [ref for role, ref in state.get('Start Voice', []) if role == 'button']
        if len(buttons) != 1:
            raise voice.VoiceUnavailable(_ERROR)
        action = self.native.interface(buttons[0], 'org.a11y.atspi.Action')
        if not action.GetActions(timeout=1):
            raise voice.VoiceUnavailable(_ERROR)
        action.DoAction(0, timeout=2)
        saw_loading = False
        end = min(self.deadline, time.monotonic()+2.2)
        while time.monotonic() < end:
            state = self.scan(marker)
            if 'End Voice' in state:
                return state
            if 'Voice couldn’t connect' in state:
                raise voice.VoiceUnavailable('The signed-in desktop could not connect its voice call.')
            saw_loading |= 'Cancel loading' in state
            time.sleep(.12)
        if not saw_loading and 'Start Voice' in state and 'project marker' in state:
            self.point('Start Voice', state)
        return self.wait(lambda s: 'End Voice' in s, timeout=12)

    def leave(self, marker=None):
        # Verify the selected chat in the same scan that confirms hangup. A
        # second complete accessibility traversal adds delay without changing
        # the ownership, marker or idle-state checks.
        def closed(state):
            idle = 'End Voice' not in state and 'Cancel loading' not in state
            return idle and (marker is None or (_APP in state and 'project marker' in state
                                                and 'Start Voice' in state))
        state = self.scan(marker)
        if 'End Voice' in state:
            self.point('End Voice', state)
        elif 'Cancel loading' in state:
            self.point('Cancel loading', state)
        elif closed(state):
            return state
        return self.wait(closed, timeout=8 if marker else 7, marker=marker)

    def paste_seed(self, text):
        # Only an unowned selection on the dedicated display may receive this
        # known setup text. Existing clipboard contents are never requested.
        if not shutil.which('xclip'):
            return False
        try:
            clipboard = _Clipboard(self.env['DISPLAY'])
        except (OSError, KeyError):
            return False
        child = None
        try:
            if clipboard.owner():
                return False
            child = subprocess.Popen(['xclip', '-selection', 'clipboard', '-in', '-quiet'],
                                     env=self.env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
            child.stdin.write(text.encode())
            child.stdin.close()
            end = min(self.deadline, time.monotonic() + 2)
            owner = clipboard.owner()
            while not owner and child.poll() is None and time.monotonic() < end:
                time.sleep(.02)
                owner = clipboard.owner()
            if not owner or child.poll() is not None:
                return False
            if clipboard.owner() != owner:
                raise voice.VoiceUnavailable(_ERROR)
            self.command('xdotool', 'key', '--clearmodifiers', 'ctrl+v')
            self.wait(lambda state: _empty(state) and self.composer(state) == text, timeout=6)
            return True
        except (OSError, subprocess.SubprocessError):
            raise voice.VoiceUnavailable(_ERROR) from None
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=1)
            clipboard.close()

    def send_seed(self, text, tag, state):
        if len(text) > _MAX_COMPOSER_CHARS:
            raise voice.VoiceUnavailable('The workshop game context is too large to verify.')
        if not _empty(state) or self.composer(state).strip() not in ('', '\ufffc', '\u200b'):
            raise voice.VoiceUnavailable('The workshop has an unfinished draft. It was left in place.')
        self.focus_entry(state)
        self.remember_pending(text)
        with timing.stage('nativeSeedInput'):
            pasted = self.paste_seed(text)
            if not pasted:
                # A failed clipboard allocation must leave the editor empty.
                if self.composer(self.scan()).strip() not in ('', '\ufffc', '\u200b'):
                    raise voice.VoiceUnavailable(_ERROR)
                self.command('xdotool', 'type', '--clearmodifiers', '--delay', '0', '--file', '/dev/stdin', input_text=text)
        # xdotool queues individual key events. Chromium can expose only the
        # first few characters until it has processed the whole batch; a
        # measured 2,856-character project took 22 seconds. Keep waiting for
        # exact equality, bounded by both this length-based limit and the lease.
        render_seconds = min(40, max(8, 4 + len(text) * .012))
        state = self.wait(lambda t: _empty(t) and 'Send' in t and self.composer(t) == text,
                          timeout=render_seconds)
        buttons = [ref for role, ref in state['Send'] if role == 'button']
        if len(buttons) != 1:
            raise voice.VoiceUnavailable(_ERROR)
        action = self.native.interface(buttons[0], 'org.a11y.atspi.Action')
        if not action.GetActions(timeout=1):
            raise voice.VoiceUnavailable(_ERROR)
        action.DoAction(0, timeout=2)
        # Some Chromium builds briefly replace the control as the input changes.
        # A still-complete seed in an otherwise empty composer proves it was unsent.
        time.sleep(.25)
        state = self.scan()
        if 'Send' in state and _empty(state) and self.composer(state) == text:
            self.focus_entry(state)
            self.command('xdotool','key','--clearmodifiers','Return')
        ready = self.wait(lambda t: _APP in t and 'project marker' in t and 'Start Voice' in t
                          and (_ANSWER in t or 'ChatGPT said:' in t), timeout=40, marker=tag)
        self.pending.unlink(missing_ok=True)
        return ready


def _empty(state):
    return 'You said:' not in state and 'ChatGPT said:' not in state and 'End Voice' not in state


def ready():
    import p4_native_runtime
    p4_native_runtime.ready()


def _caption(audio):
    with tempfile.TemporaryDirectory(prefix='p4-native-caption-') as temp:
        try:
            with timing.stage('nativeCaption'):
                return voice._transcribe(audio, Path(temp))
        except voice.NoSpeech as error:
            # The player's microphone was already delivered. Preserve the
            # explicit transcript-only retry path for an uncaptioned answer.
            raise voice.VoiceUnavailable('The spoken reply could not be verified. Please retry.') from error


def converse(project, pcm, history, project_context, draft, *, heard, turn, before_audio=None):
    import p4_native_audio
    import p4_native_runtime
    if not (isinstance(project, str) and _ID.fullmatch(project) and isinstance(turn, str)
            and _ID.fullmatch(turn) and isinstance(heard, str) and heard.strip()):
        raise ValueError('A native voice turn requires a project, turn and transcript.')
    global _last_chat
    # A failed, concurrent or interrupted attempt invalidates the last lease.
    prior, _last_chat = _last_chat, None
    context = _context(project, project_context)
    # Caption only the fully captured, validated reply while the UI hangs up.
    # Both checks must succeed before returning any audio or authorizing reuse.
    # The executor is request-scoped and joined even if hangup fails.
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix='p4-native-caption') as captions:
        with p4_native_runtime.session() as sess:
            desktop = _Desktop(sess)
            generation = (sess.desktop_pid, sess.desktop_start, sess.env.get('PULSE_SERVER'))
            state = None
            if _resume(prior, project, history, generation, context):
                current = desktop.scan(prior.marker)
                if (_APP in current and 'Start Voice' in current and 'End Voice' not in current
                        and 'Cancel loading' not in current and current.get('view fingerprint') == prior.view):
                    tag, state = prior.marker, current
            if state is None:
                tag, text = _seed(project, turn, history, project_context, draft)
                with timing.stage('nativeSetup'):
                    state = desktop.send_seed(text, tag, desktop.fresh())
            caption = None
            try:
                with timing.stage('nativeConnect'):
                    live = desktop.connect(tag, state)
                if 'Turn on microphone' in live:
                    desktop.point('Turn on microphone', live)
                options = {'before_audio': before_audio} if before_audio is not None else {}
                with timing.stage('nativeMedia'):
                    audio = p4_native_audio.exchange(sess, pcm, deadline=sess.deadline, **options)
                caption = captions.submit(copy_context().run, _caption, audio)
            finally:
                with timing.stage('nativeHangup'):
                    closed = desktop.leave(tag if caption is not None else None)
        reply = caption.result()
    if context is not None:
        _last_chat = _LastChat(project, turn, tag, generation, context, _previous_text(heard, reply),
                               closed['view fingerprint'], time.monotonic() + 90)
    return {'heard': heard, 'reply': reply, 'audio': base64.b64encode(audio).decode('ascii')}
