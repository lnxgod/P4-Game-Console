"""Native workshop transitions, bound to one confirmed idea and checked game.

The clock never proves completion. Input observation stores aggregate activity,
not keys, mouse positions, audio, or a claim that a human approved the game.
"""
import ctypes
import json
import os
import subprocess
import threading
import time


PREVIEW_ERROR = 'Your checked game is saved. Choose Play my game to open it again.'


def binding(state):
    return {key: state.get(key) for key in ('threadId', 'tutorialId', 'guidedChapter', 'studioCreationId')} | {
        'intentId': (state.get('intent') or {}).get('id')}


def current(state):
    flow = state.get('workshopFlow') or {}
    return flow if flow.get('binding') == binding(state) and flow.get('id') else {}


def leave_chapter(state):
    """A deliberate revisit must not replay this chapter's automatic transition."""
    flow = current(state)
    if (state.get('tutorialId') == 1 and flow.get('observedPlayHash')
            and flow['observedPlayHash'] == state.get('playedHash')):
        flow.setdefault('chapterLeftAt', time.time())
        return True
    return False


def begin(progress):
    progress.assert_task_scope()
    state = progress.read(); intent = state.get('intent') or {}
    if not state.get('threadId') or not intent.get('confirmed'):
        raise ValueError('Save and confirm this game idea in its chat before building.')
    if current(state):
        return state  # Resuming a worker must not restart the break or end a new call.
    if (intent.get('execution') or {}).get('status') == 'passed':
        raise ValueError('This idea is already built. Save a new change before starting another build.')
    progress.mark_intent_execution(intent['id'], 'queued')
    state = progress.read(); expected = binding(state); now = time.time()
    def update(saved):
        if saved.get('threadId') != expected['threadId'] or (saved.get('intent') or {}).get('id') != expected['intentId']:
            raise ValueError('The game idea changed before building.')
        saved['workshopFlow'] = {'id': intent['id'], 'binding': expected, 'startedAt': now,
                                'breakUntil': now+600, 'minutes': 10, 'handoff': 'pending'}
    progress.change('workshop-build-started', update, state['revision'])
    return progress.read()


def change(progress, flow_id, values):
    state = progress.read()
    if current(state).get('id') != flow_id:
        raise ValueError('That game changed. Open its current workshop.')
    return progress.change('workshop-flow', lambda s: s['workshopFlow'].update(values), state['revision'])


def control(progress, body):
    if not isinstance(body, dict) or set(body) != {'id', 'action'} or body['action'] not in ('extend', 'return'):
        raise ValueError('Choose a workshop break control.')
    flow = current(progress.read())
    if flow.get('id') != body['id']:
        raise ValueError('That game changed. Refresh your workshop.')
    values = ({'minutes': 15, 'breakUntil': flow['startedAt']+900} if body['action'] == 'extend'
              else {'breakUntil': time.time()})
    change(progress, body['id'], values)
    return progress.status()


def defer_preview(progress, source_hash):
    # A worker's preview request is a readiness publication, not permission to
    # interrupt the break or launch while the source is still being edited.
    state = progress.read(); flow = current(state)
    if (progress.recovery_ready(state) is True
            and (state.get('build') or {}).get('sourceHash') == source_hash):
        return None  # Explicit recovery may play without advancing the failed idea.
    if os.environ.get('CODEX_NATIVE') == 'true' and flow and not flow.get('released'):
        if flow.get('previewRequested') != source_hash:
            change(progress, flow['id'], {'previewRequested': source_hash})
        return {'opened': False, 'deferred': True, 'sourceHash': source_hash}
    return None


class InputEvidence:
    def __init__(self):
        self.key = None; self.last = None; self.input_at = None; self.seconds = 0.; self.bursts = 0

    def sample(self, key, focused, idle_ms, now):
        if self.key != key or self.last is None or now-self.last > 3 or now < self.last:
            self.key = key; self.last = now; self.input_at = None; self.seconds = 0.; self.bursts = 0
        elapsed = max(0., min(1.5, now-self.last)); self.last = now
        if not key or not focused or idle_ms is None:
            self.input_at = None
            return False
        input_at = now-idle_ms/1000
        if 0 <= idle_ms < 1200 and self.input_at is not None and input_at > self.input_at+.08:
            self.seconds += elapsed; self.bursts += 1
        self.input_at = input_at
        return self.seconds >= 20 and self.bursts >= 12


class DesktopInput:
    """X11 idle time and foreground PID only. No recording of input contents."""
    class Info(ctypes.Structure):
        _fields_ = [('window', ctypes.c_ulong), ('state', ctypes.c_int), ('kind', ctypes.c_int),
                    ('til_or_since', ctypes.c_ulong), ('idle', ctypes.c_ulong), ('mask', ctypes.c_ulong)]

    def __init__(self):
        self.x = ctypes.CDLL('libX11.so.6'); self.ss = ctypes.CDLL('libXss.so.1')
        self.x.XOpenDisplay.argtypes = [ctypes.c_char_p]; self.x.XOpenDisplay.restype = ctypes.c_void_p
        self.x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]; self.x.XDefaultRootWindow.restype = ctypes.c_ulong
        self.ss.XScreenSaverQueryInfo.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(self.Info)]
        self.display = self.x.XOpenDisplay(None)
        if not self.display: raise ValueError('The desktop is not ready.')
        self.root = self.x.XDefaultRootWindow(self.display)

    def sample(self, pid):
        info = self.Info()
        if not self.ss.XScreenSaverQueryInfo(self.display, self.root, ctypes.byref(info)): return False, None
        try:
            owner = subprocess.check_output(['xdotool', 'getactivewindow', 'getwindowpid'], text=True,
                                            stderr=subprocess.DEVNULL, timeout=2).strip()
            return owner == str(pid), int(info.idle)
        except (OSError, subprocess.SubprocessError): return False, None


def observation(thread):
    import voice_handoff
    for path in voice_handoff.relay_paths():
        try:
            value = voice_handoff.exchange(path, {'action': 'status', 'threadId': thread}, timeout=.3)
            activity = value.get('activity')
            if isinstance(activity, dict) and (activity.get('available') or activity.get('savedThreadIdle')
                                              or activity.get('blockingAttention')):
                return path, value
        except (OSError, ValueError): pass
        try:
            # A saved game's chat may be unprepared/unloaded after restart or
            # selection. Observe its authoritative status without resuming it.
            value = voice_handoff.exchange(path, {'action': 'observe', 'threadId': thread}, timeout=2)
            if isinstance(value.get('activity'), dict): return path, value
        except (OSError, ValueError): pass
    return None, {}


def focus_workshop():
    from quick_build import environment
    env = environment()
    windows = subprocess.check_output(['xdotool', 'search', '--onlyvisible', '--class', '^GameWorkshop$'],
                                     env=env, text=True, stderr=subprocess.DEVNULL, timeout=2).split()
    if not windows: raise ValueError('The workshop window is still opening.')
    subprocess.run(['xdotool', 'windowactivate', '--sync', windows[-1]], env=env, check=True, timeout=2)


class Monitor:
    def __init__(self, progress_factory=None, input_source=None):
        from missions import Progress
        self.progress_factory = progress_factory or Progress
        self.input_source = input_source; self.evidence = InputEvidence(); self.idle_since = None
        self.flow_key = None

    def once(self):
        from workshop_preview import Preview
        import voice_handoff
        progress = self.progress_factory(); state = progress.read(); flow = current(state)
        identity = (flow.get('id'), flow.get('binding')) if flow else None
        if identity != self.flow_key:
            self.flow_key = identity; self.idle_since = None; self.evidence = InputEvidence()
        if not flow: return
        if (flow.get('observedPlayHash') and state.get('playedHash') == flow['observedPlayHash']
                and (state.get('tutorialId') != 1 or state.get('guidedChapter') == 3)):
            return
        path, voice = observation(state['threadId']); activity = voice.get('activity') or {}
        dormant = (activity.get('savedThreadIdle') and activity.get('idleDesktop') and not voice.get('ready'))
        if (activity.get('blockingAttention')
                or not dormant and (not activity.get('available') or activity.get('requiresAttention'))):
            self.idle_since = None; return  # Never conceal a question or approval.
        if flow.get('handoff') == 'pending':
            result = voice_handoff.exchange(path, {'action': 'finish-design', 'threadId': state['threadId'],
                                                  'intentId': flow['id']}, timeout=7)
            if not result.get('stopped'): return
            subprocess.run(['pactl', 'set-source-mute', '@DEFAULT_SOURCE@', '1'], check=True, timeout=2)
            # Persist before focusing: a restart must not stop a subsequent call.
            change(progress, flow['id'], {'handoff': 'done', 'handedOffAt': time.time()})
            return
        if not flow.get('returnedAt') and not voice.get('ready'):
            focus_workshop()
            change(progress, flow['id'], {'returnedAt': time.time()})
            return
        if voice.get('ready') or activity.get('busy') or activity.get('desktopBusy'):
            self.idle_since = None; return
        digest = (state.get('build') or {}).get('sourceHash')
        execution = (state.get('intent') or {}).get('execution') or {}
        if (flow.get('released') and digest and flow.get('readyHash') == digest
                and execution.get('status') == 'passed' and execution.get('sourceHash') == digest
                and not flow.get('previewError') and (flow.get('previewLaunch') or {}).get('status') != 'opening'):
            # The running executable was checked when it opened. Collect input
            # cheaply; the commit and the chapter transition verify the source.
            preview = Preview(progress)
            self.observe_play(progress, state, flow, preview, preview.current(), digest)
            return
        # Inspect source bytes only after the worker is idle. Polling a live
        # build must not repeatedly hash its assets or compete for the build
        # lock; handoff and attention handling only need the saved state above.
        # Readiness and preview still require a fresh, complete verification.
        state = progress.status()
        if current(state).get('id') != flow['id'] or binding(state) != flow['binding']:
            return
        self.idle_since = self.idle_since or time.monotonic()
        execution = (state.get('intent') or {}).get('execution') or {}
        if execution.get('status') in ('queued', 'building') and time.monotonic()-self.idle_since > 10:
            progress.mark_intent_execution(flow['id'], 'failed')
            return
        ready = (state.get('testsCurrent') and state.get('chapterReady') and execution.get('status') == 'passed'
                 and execution.get('sourceHash') == (state.get('build') or {}).get('sourceHash'))
        if not ready:
            self.evidence.sample(None, False, None, time.monotonic()); return
        digest = state['build']['sourceHash']
        if flow.get('readyHash') != digest:
            change(progress, flow['id'], {'readyHash': digest, 'readyAt': time.time()})
            focus_workshop(); return
        preview = Preview(progress); owned = preview.current()
        launch = flow.get('previewLaunch') or {}
        if flow.get('previewError') or launch.get('status') == 'opening':
            try: exact_owned = bool(owned and json.loads(preview.record.read_text()).get('sourceHash') == digest)
            except (OSError, ValueError): exact_owned = False
            if exact_owned:
                change(progress, flow['id'], {'previewError': None,
                       'previewLaunch': {'status': 'opened', 'sourceHash': digest}})
                return
            if launch.get('status') == 'opening':
                # A restart can lose the launch acknowledgement. Never duplicate
                # an uncertain launch automatically; the existing Play action retries.
                change(progress, flow['id'], {'previewError': PREVIEW_ERROR,
                       'previewLaunch': {'status': 'needs-attention', 'sourceHash': digest}})
                return
        if not flow.get('released') and time.time() >= flow['breakUntil']:
            requested = flow.get('previewRequested') == digest
            values = {'released': True}
            if requested: values['previewLaunch'] = {'status': 'opening', 'sourceHash': digest}
            change(progress, flow['id'], values)
            if requested:
                try: result = preview.open(expected_source_hash=digest)
                except (OSError, ValueError, subprocess.SubprocessError):
                    change(progress, flow['id'], {'previewError': PREVIEW_ERROR,
                           'previewLaunch': {'status': 'needs-attention', 'sourceHash': digest}})
                    raise
                opened = result.get('opened') is True
                change(progress, flow['id'], {'previewError': None if opened else PREVIEW_ERROR,
                       'previewLaunch': {'status': 'opened' if opened else 'needs-attention', 'sourceHash': digest}})
                if opened: progress._record_preview_opened(result)
            return
        self.observe_play(progress, state, flow, preview, owned, digest)

    def observe_play(self, progress, state, flow, preview, owned, digest):
        if owned and state.get('playedHash') != digest:
            saved = json.loads(preview.record.read_text())
            if saved.get('sourceHash') != digest: return
            if self.input_source is None: self.input_source = DesktopInput()
            focused, idle = self.input_source.sample(owned['pid'])
            key = (flow['id'], digest, owned['pid'], owned['start'])
            if self.evidence.sample(key, focused, idle, time.monotonic()):
                progress.played(state['revision'], observed={'kind': 'foreground-game-input', 'sourceHash': digest,
                                'activeSeconds': round(self.evidence.seconds, 1), 'inputSamples': self.evidence.bursts})
                change(progress, flow['id'], {'observedPlayHash': digest})
        elif not owned:
            self.evidence.sample(None, False, None, time.monotonic())
            if (not flow.get('chapterLeftAt') and flow.get('observedPlayHash') == digest and state.get('playedHash') == digest
                    and state.get('tutorialId') == 1 and state.get('guidedChapter', 3) < 3):
                checked = progress.status()
                if (checked['revision'] != state['revision'] or not checked.get('testsCurrent')
                        or not checked.get('chapterReady') or checked['build']['sourceHash'] != digest):
                    return
                progress.select_chapter(state['guidedChapter']+1, state['revision'])
                focus_workshop()


def start_monitor():
    def loop():
        from quick_build import LOCK, environment
        os.environ.update(environment())
        monitor = Monitor()
        last_error = None
        while True:
            try:
                with LOCK: monitor.once()
                last_error = None
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
                # State remains recoverable; no automatic retry of build dispatch.
                if type(error).__name__ != last_error:
                    from voice_handoff import diagnostic
                    diagnostic('workshop-flow-retry', errorType=type(error).__name__)
                    last_error = type(error).__name__
            time.sleep(1)
    threading.Thread(target=loop, name='workshop-flow', daemon=True).start()
