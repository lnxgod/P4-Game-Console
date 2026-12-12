"""Bind an official Workshop WebRTC call to one positively ended native Talk action."""
from pathlib import Path
import json
import os
import stat
import time
import uuid


class NativeStartEnded(ValueError):
    """The vendor canceled this exact native startup attempt."""


class NativeHomeOnly(ValueError):
    """Only project home was observed, before any desktop media dispatch."""


class NativeEndProof:
    # Only this vendor-issued terminal event establishes that its pending
    # microphone/connection attempt was canceled. No log text leaves the laptop.
    MARKER = b'[avatar-overlay-realtime] Voice chat took too long to start cancellationOrigin=host_timeout '

    def __init__(self, path=Path('/config/.local/state/codex-desktop/app.log')):
        self.path = path
        self.ident = None
        self.position = None
        self.prefix = b''
        self.at_boundary = True
        try:
            with self._open() as stream:
                attributes = os.fstat(stream.fileno())
                if not stat.S_ISREG(attributes.st_mode) or attributes.st_uid != os.getuid():
                    return
                self.ident = (attributes.st_dev, attributes.st_ino)
                self.position = attributes.st_size
                if self.position:
                    stream.seek(self.position - 1)
                    self.at_boundary = stream.read(1) == b'\n'
        except OSError:
            pass

    def _open(self):
        return os.fdopen(os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb')

    def ended(self):
        if self.ident is None:
            return False
        try:
            with self._open() as stream:
                attributes = os.fstat(stream.fileno())
                if (attributes.st_dev, attributes.st_ino) != self.ident or not self.position <= attributes.st_size <= self.position + 262144:
                    self.ident = None
                    return False
                stream.seek(self.position)
                data = stream.read(262144)
                self.position += len(data)
        except OSError:
            return False
        chunks = data.split(b'\n')
        for index, piece in enumerate(chunks):
            self.prefix = (self.prefix + piece[:len(self.MARKER)])[:len(self.MARKER)]
            if index < len(chunks) - 1:
                if self.at_boundary and self.prefix == self.MARKER:
                    return True
                self.at_boundary = True
                self.prefix = b''
        return False


def preferred_voice_transport(meminfo=Path('/proc/meminfo'), dmi=Path('/sys/class/dmi/id')):
    """Join Codex's duplex media peer inside Workshop on event Latitudes and small laptops."""
    try:
        vendor = (dmi/'sys_vendor').read_text().strip().casefold()
        product = (dmi/'product_name').read_text().strip().casefold()
        if vendor in ('dell inc.', 'dell computer corporation') and product == 'latitude 5400':
            return 'codex-webrtc'
    except OSError:
        pass
    try:
        for line in meminfo.read_text().splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[0] == 'MemTotal:' and parts[2] == 'kB':
                kb = int(parts[1])
                if 0 < kb <= 4608 * 1024:
                    return 'codex-webrtc'
                break
    except (OSError, ValueError):
        pass
    return 'codex-desktop'


def canonical(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError('Open voice from your current Workshop game.')
    try:
        result = str(uuid.UUID(value))
    except ValueError:
        raise ValueError('Open voice from your current Workshop game.') from None
    if value != result:
        raise ValueError('Open voice from your current Workshop game.')
    return result


def checked_selection(request_id, *, starting=False):
    from missions import Progress
    from quick_build import STATE
    try:
        record = json.loads(STATE.read_text())
        if record.get('phase') not in ('desktop-ended','workshop-ready') or record.get('requestId') != canonical(request_id):
            return None
        if starting and not 0 <= record['fallbackUntil'] - time.time() <= 180:
            return None
        thread = canonical(record.get('threadId'))
        progress = Progress()
        active = progress.read()
        progress.assert_current()
        if active.get('threadId') == thread and active.get('learnerId') == record.get('learnerId'):
            return thread
    except (ValueError, OSError, TypeError, KeyError, AttributeError):
        pass
    return None


def offer_workshop(request_id, thread, selected, *, reason='native-ended'):
    from quick_build import STATE, save
    from voice_handoff import observe_voice, diagnostic
    from workshop_flow import focus_workshop
    selected.assert_current()
    current = selected.read()
    status = observe_voice(thread, timeout=2)
    if (current.get('threadId') != thread or not current.get('learnerId') or
            not status.get('known') or status.get('active')):
        raise ValueError('Your saved game is open. Return to Workshop to reconnect voice.')
    if reason not in ('native-ended', 'project-home', 'low-memory'):
        raise ValueError('Reopen the game helper from Workshop.')
    phase = 'desktop-ended' if reason == 'native-ended' else 'workshop-ready'
    save(STATE, {'requestId':request_id, 'threadId':thread, 'mode':'voice', 'phase':phase, 'voiceReason':reason,
                 'learnerId':current['learnerId'], 'fallbackUntil':time.time()+180})
    diagnostic({'low-memory':'workshop-voice-selected', 'project-home':'desktop-voice-unopened',
                'native-ended':'desktop-voice-ended'}[reason])
    focus_workshop()
    return {'phase':'requested', 'threadId':thread, 'voiceTransport':'codex-webrtc'}


def check_pending_notebook(progress, rpc, thread):
    """Reconcile a prior desktop opening without starting another text turn."""
    progress.assert_current()
    state = progress.read()
    if state.get('threadId') != thread:
        raise ValueError('Your game changed. Open its helper again.')
    pending = state.get('openingChatPending')
    if not pending:
        return
    # The old release persisted its intent before sending turn/start. An RPC
    # timeout may have left a running turn, even when it never recorded a turn ID.
    terminal = rpc.completed_turn(thread, pending.get('turnId'))
    if terminal not in ('completed', 'failed', 'interrupted'):
        if time.time() - pending.get('at', time.time()) < 90:
            raise ValueError('Your helper is finishing a previous request. Try Talk again in a moment.')
        from quick_build import ROOT
        record = rpc.rpc('thread/read', {'threadId':thread, 'includeTurns':False})['thread']
        if (record.get('id') != thread or record.get('cwd') != ROOT or not record.get('projectId') or
                (record.get('status') or {}).get('type') not in ('idle', 'notLoaded')):
            raise ValueError('Your game is busy. Let it finish before starting voice.')

    def clear_settled(current):
        if current.get('threadId') != thread or current.get('openingChatPending') != pending:
            raise ValueError('Your game changed. Open its helper again.')
        current['openingChatPending'] = None
    progress.change('game-notebook-opening', clear_settled)


def prepare_workshop_voice(relay, thread, guide):
    """Verify the saved game's exact project and own its writer before guide attachment."""
    from missions import Progress
    from voice_handoff import diagnostic
    from quick_build import ROOT, workshop_agent_config
    from studio_prompts import model_settings
    from workshop_policy import rpc_settings
    progress = Progress()
    state = progress.read()
    if state.get('threadId') != thread:
        raise ValueError('Your game changed. Open its helper again.')
    progress.assert_current()
    with relay.lock:
        activity = relay.activity.snapshot(thread)
    if activity.get('desktopBusy') or activity.get('busy') or activity.get('blockingAttention') and not activity.get('voiceRecoveryAvailable'):
        raise ValueError('Your game needs attention. Finish its current step before starting voice.')
    record = relay.private_rpc('thread/read', {'threadId':thread, 'includeTurns':False}, timeout=12)['thread']
    project_id = record.get('projectId')
    if record.get('id') != thread or record.get('cwd') != ROOT or not project_id:
        raise ValueError('Open the helper from your saved Workshop game.')
    cursor = None
    while True:
        page = relay.private_rpc('project/list', {'limit':100,'cursor':cursor}, timeout=12)
        if any(project.get('id') == project_id and any(root.get('path') == ROOT for root in project.get('roots', []))
               for project in page['data']):
            break
        cursor = page.get('nextCursor')
        if not cursor:
            raise ValueError('The game is outside your Workshop project.')
    progress.assert_current()
    settings = model_settings(state)
    if (record.get('status') or {}).get('type') == 'notLoaded':
        record = relay.private_rpc('thread/resume', {'threadId':thread, 'cwd':ROOT, 'model':settings['model'],
            'config':workshop_agent_config(settings), **rpc_settings(ROOT), 'runtimeWorkspaceRoots':[ROOT]}, timeout=45)['thread']
    if (record.get('id') != thread or record.get('cwd') != ROOT or record.get('projectId') != project_id
            or (record.get('status') or {}).get('type') != 'idle'):
        raise ValueError('Your game is busy. Let it finish before starting voice.')
    progress.assert_current()
    relay.private_rpc('thread/settings/update', {'threadId':thread, 'cwd':ROOT, 'model':settings['model'],
                      'effort':settings['effort'], **rpc_settings(ROOT)}, timeout=12)
    progress.assert_current()
    diagnostic('workshop-voice-writer-ready')
    return guide(thread)


PLAYOUT_FIELDS = frozenset(('packetsReceived', 'packetsLost', 'concealmentEvents',
    'concealedMs', 'silentConcealedMs', 'jitterMs', 'meanBufferMs',
    'outputStarvationEvents', 'outputStarvationMs', 'requestedBufferMs'))
PLAYOUT_PATH = Path('/run/user') / str(os.getuid()) / 'gamechangers-voice-playout.json'


def valid_playout(value):
    return (isinstance(value, dict) and 'packetsReceived' in value and value.keys() <= PLAYOUT_FIELDS
            and all(type(n) is int and 0 <= n <= 2**32 - 1 for n in value.values()))


def latest_playout(path=PLAYOUT_PATH):
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)) as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_size > 1024:
                return None
            value = json.loads(f.read(1025))
        if (isinstance(value, dict) and set(value) == {'sampledAt', 'counters'}
                and type(value['sampledAt']) is int and 0 < value['sampledAt'] <= time.time() + 1
                and valid_playout(value['counters'])):
            return value
    except (OSError, ValueError, UnicodeError):
        pass
    return None


def forward(action, body, launches):
    import voice_handoff
    expected = {'requestId', 'callId', 'sdp'} if action == 'start' else {'requestId', 'callId'}
    if action == 'answer' and 'connected' in body:
        if type(body['connected']) is not bool:
            raise ValueError('Check your voice connection again.')
        expected = expected | {'connected'}
    # Only the station reads receiver counters. Keep the Codex relay payload
    # identical across old and new versions, including a running older relay.
    sample = None
    if action == 'answer' and body.get('connected') is True and 'playout' in body:
        body = body.copy()
        value = body.pop('playout')
        if valid_playout(value):
            sample = value
    if action not in ('start', 'answer', 'stop') or set(body) != expected:
        raise ValueError('Reopen voice from this game.')
    owner = canonical(launches.owner(canonical(body['requestId'])))
    call = canonical(body['callId'])
    payload = {**body, 'requestId':owner, 'callId':call}
    if action == 'start':
        thread = checked_selection(owner, starting=True)
        if not thread:
            raise ValueError('Start a new voice call from your current Workshop game.')
        sdp = payload['sdp']
        if (not isinstance(sdp,str) or len(sdp.encode('utf-8')) > 20000 or not sdp.startswith('v=0') or
                '\nm=audio ' not in sdp or '\nm=application ' not in sdp):
            raise ValueError('Your microphone connection could not be prepared. Try again.')
    owners = []
    for path in voice_handoff.relay_paths():
        try:
            if voice_handoff.exchange(path, {'action':'desktop-status'},timeout=1).get('nativeReady') is True:
                owners.append(path)
        except (OSError,ValueError):
            pass
    if len(owners) != 1:
        raise ValueError('Your Codex connection is reopening. Try again in a moment.')
    reply = voice_handoff.exchange(owners[0], {'action':'workshop-call', 'operation':action, 'body':payload}, timeout=45)
    if action == 'answer' and body.get('connected') is True and reply.get('phase') == 'ready':
        reply = {**reply, 'playoutDiagnostics': True}
        if sample is not None:
            from quick_build import save
            try:
                save(PLAYOUT_PATH, {'sampledAt':int(time.time()), 'counters':sample})
            except OSError:
                pass  # Diagnostics must not interrupt a connected voice call.
    return reply
