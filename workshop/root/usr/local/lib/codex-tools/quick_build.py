"""Fixed P4 voice launcher. No caller-supplied commands, paths, or prompts."""
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
import uuid

from voice_accessibility import DesktopVoice
import voice_handoff
from voice_handoff import REAL, greet as greet_voice, ready as voice_ready, native_ready, prepare_chat as prepare_native_chat, observe_voice, diagnostic
from missions import Progress, install_defaults
from studio_prompts import model_settings, lesson_for, preparation_guide, workshop_agent_config
from workshop_policy import rpc_settings

ASSETS = Path(__file__).resolve().parents[3] / 'share/codex-desktop'
DEFAULTS = json.loads((ASSETS / 'quick-build-defaults.json').read_text())
ROOT = DEFAULTS['projectPath']
HOME = Path('/config/.codex')
STATE = Path('/config/.local/state/codex-desktop/quick-build.json')
GUIDE = ASSETS / 'quick-build-prompt.txt'
WORKER_GUIDE = ASSETS / 'quick-build-worker.txt'
GUIDE_VERSION = 9
CODEX = '/usr/lib/chatgpt/resources/codex'
LOCK = threading.Lock()
COMMANDS = {action: (value['command'], value['key']) for action, value in DEFAULTS['keybindings'].items()}


def environment():
    env = {**os.environ, 'HOME': '/config', 'CODEX_HOME': str(HOME)}
    try:
        session = json.loads((HOME / 'ipc/desktop-environment.json').read_text())
        for key in ('DISPLAY', 'XAUTHORITY', 'DBUS_SESSION_BUS_ADDRESS', 'XDG_RUNTIME_DIR'):
            if session.get(key):
                env[key] = session[key]
    except (OSError, ValueError):
        pass
    if not env.get('DISPLAY'):
        raise ValueError('The desktop is still starting. Try Quick build again in a moment.')
    return env


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name('.' + path.name + '.' + str(uuid.uuid4()))
    try:
        with temporary.open('x') as output:
            os.chmod(temporary, 0o600)
            json.dump(value, output)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def install_shortcuts():
    path = HOME / 'keybindings.json'
    bindings = json.loads(path.read_text()) if path.exists() else []
    if not isinstance(bindings, list):
        raise ValueError('The desktop shortcut file needs attention.')
    changed = False
    for command, key in COMMANDS.values():
        if any(x.get('command') == command for x in bindings):
            continue
        if any(x.get('key', '').lower() == key.lower() for x in bindings if isinstance(x.get('key'), str)):
            raise ValueError('A Quick build shortcut is already used by another app action.')
        bindings.append({'command': command, 'key': key})
        changed = True
    if changed:
        save(path, bindings)


def shortcut(action):
    bindings = json.loads((HOME / 'keybindings.json').read_text())
    command = COMMANDS[action][0]
    values = [x.get('key') for x in bindings if x.get('command') == command]
    key = next((x for x in values if isinstance(x, str)), None)
    if key is None or not re.fullmatch(r'(?:(?:Ctrl|Control|Alt|Shift|Super|Command|CmdOrCtrl)\+)+(?:[A-Za-z0-9]|F(?:[1-9]|1[0-9]|2[0-4]))', key):
        raise ValueError('Set an End voice chat keyboard shortcut in Codex Settings.')
    if any(x.get('key') == key and x.get('command') != command for x in bindings):
        raise ValueError('The voice shortcut conflicts with another app action.')
    parts = key.replace('CmdOrCtrl', 'Ctrl').replace('Control', 'Ctrl').replace('Command', 'Super').split('+')
    return '+'.join([p.lower() for p in parts[:-1]] + [parts[-1] if parts[-1].startswith('F') else parts[-1].lower()])


def run(args, env, timeout=5):
    return subprocess.run(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, check=True, timeout=timeout).stdout.strip()


def app_window(env):
    windows = run(['xdotool', 'search', '--onlyvisible', '--class', '^chatgpt$'], env).splitlines()
    # Voice opens a second window. Reuse the main window captured before launch.
    if STATE.exists():
        previous = json.loads(STATE.read_text()).get('windowId')
        if previous in windows:
            return previous
    # Only target the app, never the sign-in browser or an arbitrary focused window.
    if len(windows) != 1:
        raise ValueError('Keep one Codex desktop window open, then try Quick build again.')
    return windows[0]


def send_key(action, env):
    window = app_window(env)
    run(['xdotool', 'windowactivate', '--sync', window], env)
    if run(['xdotool', 'getactivewindow'], env) != window:
        raise ValueError('Click the Codex desktop and try again.')
    run(['xdotool', 'key', '--clearmodifiers', shortcut(action)], env)


class AppServerError(ValueError):
    """Classify one recovery case without exposing native error payloads to HTTP."""
    def __init__(self, method, error):
        super().__init__('Codex could not prepare the project chat. Open the app and check that you are signed in.')
        self.method = method
        self.code = error.get('code') if isinstance(error, dict) else None
        self.native_message = error.get('message', '') if isinstance(error, dict) else ''

    def active_writer(self, thread_id):
        return (self.method == 'thread/resume' and self.code == -32600 and
                isinstance(self.native_message, str) and
                self.native_message.strip().lower() == f'thread {thread_id} already has an active writer'.lower())


class AppServer:
    def __init__(self, env, *, executable=CODEX):
        self.process = subprocess.Popen([executable, 'app-server'], cwd=ROOT, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, bufsize=1)
        self.messages = queue.Queue()
        self.sequence = 0
        self.notifications = []
        threading.Thread(target=self.read, daemon=True).start()

    def read(self):
        try:
            for line in self.process.stdout:
                self.messages.put(json.loads(line))
        finally:
            self.messages.put(None)

    def send(self, value):
        self.process.stdin.write(json.dumps(value) + '\n')
        self.process.stdin.flush()

    def rpc(self, method, params, *, timeout=20):
        self.sequence += 1
        self.send({'id': self.sequence, 'method': method, 'params': params})
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                value = self.messages.get(timeout=max(.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            if value is None:
                break
            if value.get('id') != self.sequence:
                self.notifications.append(value)
                continue
            if 'error' in value:
                raise AppServerError(method, value['error'])
            return value['result']
        raise ValueError('Codex took too long to prepare the chat. Please try again.')

    def finish_intro(self, thread_id):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                value = self.notifications.pop(0) if self.notifications else self.messages.get(timeout=max(.01, deadline-time.monotonic()))
            except queue.Empty:
                break
            if value is None:
                break
            params = value.get('params', {})
            if value.get('method') == 'turn/completed' and params.get('threadId') == thread_id:
                if params.get('turn', {}).get('status') != 'completed':
                    raise ValueError('The greeting could not finish. Check the app connection, then try again.')
                return
        raise ValueError('The greeting took too long. Check the app connection, then try again.')

    def close(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()


def create_chat(env, mode="voice", *, settings_only=False, desktop_owner=None, progress=None):
    progress = progress if progress is not None else Progress()
    saved = progress.read()
    if settings_only and not saved.get("threadId"):
        return None
    if (not settings_only and (not saved.get('threadId') or mode in ('voice','text')) and saved.get('learnerId')
            and desktop_owner is None and hasattr(voice_handoff, 'create_for_selection')
            and os.environ.get('CODEX_NATIVE') == 'true'
            and os.environ.get('CODEX_WORKSHOP_LAB') == 'true'):
        return voice_handoff.create_on_desktop(saved, mode)
    settings = model_settings(saved, building=mode == 'build')
    api = desktop_owner if desktop_owner is not None else AppServer(env)
    try:
        if desktop_owner is None:
            api.rpc('initialize', {'clientInfo': {'name': 'p4_quick_build', 'version': '1.0'},
                                   'capabilities': {'experimentalApi': True}}, timeout=60 if os.environ.get('CODEX_WORKSHOP_LAB') == 'true' else 20)
            api.send({'method': 'initialized'})
        cursor, project = None, None
        while True:
            page = api.rpc('project/list', {'limit': 100, 'cursor': cursor})
            project = next((p for p in page['data'] if any(r['path'] == ROOT for r in p['roots'])), None)
            cursor = page.get('nextCursor')
            if project or not cursor:
                break
        if not project:
            raise ValueError('P4-Game-Console is not ready yet. Wait for desktop startup to finish.')
        if saved['threadId']:
            thread = api.rpc('thread/read', {'threadId': saved['threadId'], 'includeTurns': not settings_only and desktop_owner is None})['thread']
        else:
            thread = api.rpc('thread/start', {'cwd': ROOT, 'projectId': project['id'],
                'runtimeWorkspaceRoots': [ROOT], 'model': settings['model'],
                **rpc_settings(ROOT),
                'config': workshop_agent_config(settings)})['thread']
        if thread['cwd'] != ROOT or thread.get('projectId') != project['id']:
            raise ValueError('The saved mission chat is not in P4-Game-Console. Ask an instructor to check it.')
        thread_id = str(uuid.UUID(thread['id']))
        if settings_only:
            # Startup may repair saved settings, but never creates a chat or AI turn
            # and never claims that a new worker guide was already delivered.
            try:
                api.rpc('thread/resume', {'threadId': thread_id, 'model': settings['model'], 'config': workshop_agent_config(settings),
                    **rpc_settings(ROOT), 'runtimeWorkspaceRoots': [ROOT]})
                api.rpc('thread/settings/update', {'threadId': thread_id, **rpc_settings(ROOT), 'model': settings['model'], 'effort': settings['effort']})
            except AppServerError as error:
                if not error.active_writer(thread_id): raise
                # The desktop owns the writer. Do not claim this migration finished,
                # steal the writer, or start a turn; apply through it at next launch.
                progress.change('native-settings-deferred', lambda s:s.update(nativeSettingsPending={
                    'model':settings['model'], 'effort':settings['effort'], 'reason':'desktop-owner'}))
            return thread_id
        if saved['threadId'] and os.environ.get('CODEX_WORKSHOP_LAB') == 'true':
            # Read-only validation is safe while Electron owns this saved chat.
            # Its native writer applies settings after the exact deep link opens.
            return thread_id
        progress.bind_thread(thread_id)
        title = saved['choices'].get('title') or lesson_for(saved)['title']
        api.rpc('thread/name/set', {'threadId': thread_id, 'name': title})
        if mode == 'build':
            if saved['threadId']:
                api.rpc('thread/resume', {'threadId':thread_id, 'model':settings['model'], 'config':workshop_agent_config(settings),
                    **rpc_settings(ROOT), 'runtimeWorkspaceRoots':[ROOT]})
            # The native build turn already contains the full guide. Preparing it must not spend a second model turn.
            api.rpc('thread/settings/update', {'threadId': thread_id, **rpc_settings(ROOT), 'model': settings['model'], 'effort': settings['effort']})
            progress.change('intro-completed', lambda s: s.update(introDone=True, guideVersion=GUIDE_VERSION, guideMode=mode))
            return thread_id
        if os.environ.get('CODEX_WORKSHOP_LAB') == 'true':
            # Prepare a conversation, not an AI text turn. The connected voice
            # session (or explicit keyboard handoff) receives the child coach.
            api.rpc('thread/settings/update', {'threadId': thread_id, **rpc_settings(ROOT), 'model': settings['model'], 'effort': settings['effort']})
            return thread_id
        if not saved['introDone'] or saved.get('guideVersion') != GUIDE_VERSION:
            if saved['threadId']:
                api.rpc('thread/resume', {'threadId': thread_id, 'model': settings['model'], 'config': workshop_agent_config(settings),
                    **rpc_settings(ROOT), 'runtimeWorkspaceRoots': [ROOT]})
            if mode in ('voice', 'build') or os.environ.get('CODEX_WORKSHOP_LAB') == 'true':
                # The native writer delivers the conversational cue after the chat opens.
                prompt = preparation_guide(progress)
            else:
                from voice_handoff import conversation_guide
                prompt = conversation_guide(progress, thread_id, 'text')
            api.rpc('turn/start', {'threadId': thread_id, 'input': [{'type': 'text', 'text': prompt}],
                                  'model': settings['model'], 'effort': settings['effort'],
                                  **rpc_settings(ROOT), 'runtimeWorkspaceRoots': [ROOT]})
            api.finish_intro(thread_id)
            # Persist the named profile too: the desktop derives future-turn permissions
            # from activePermissionProfile, not just a legacy preparation-turn sandbox.
            api.rpc('thread/settings/update', {'threadId': thread_id, **rpc_settings(ROOT), 'model': settings['model'], 'effort': settings['effort']})
            progress.change('intro-completed', lambda s: s.update(introDone=True, guideVersion=GUIDE_VERSION, guideMode=mode))
        return thread_id
    finally:
        if desktop_owner is None:
            api.close()


def open_chat_link(thread_id, env, *, native):
    process = subprocess.Popen(['/usr/bin/chatgpt', '--no-sandbox', 'codex://threads/' + thread_id],
        env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        # Electron can forward this link after eight seconds on a small machine.
        # The native caller must still observe ownership of this exact thread.
        if not native:
            raise ValueError('Codex did not open the project chat. Please try again.')


def voice_status(request_id=None):
    unknown={'known':False,'active':False,'guideDelivered':False}
    try:
        if request_id is not None:request_id=str(uuid.UUID(request_id))
        saved=json.loads(STATE.read_text())
        if request_id is not None and saved.get('requestId')!=request_id:return unknown
        thread_id=str(uuid.UUID(saved.get('threadId')))
        if Progress().read().get('threadId')!=thread_id:return unknown
        return observe_voice(thread_id)
    except (OSError,ValueError,TypeError,AttributeError):
        return unknown


def start(request_id, mode="voice"):
    if mode not in ("voice", "text"):
        raise ValueError("Choose voice or keyboard mode.")
    stage='readiness'
    try:
        request_id = str(uuid.UUID(request_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Invalid Quick build request.')
    if not LOCK.acquire(blocking=False):
        raise ValueError('Quick build is already opening. Give it a moment.')
    try:
        if not native_ready():
            raise ValueError('Your game helper is still starting. Your saved work is safe; try again in a moment.')
        env = environment()
        window = app_window(env)
        shortcut('stop')
        prior = json.loads(STATE.read_text()) if STATE.exists() else {}
        if (prior.get('requestId')==request_id and prior.get('threadId')==Progress().read().get('threadId')):
            if mode=='text' and prior.get('phase')=='opened':
                return {'phase':'opened','threadId':prior['threadId']}
            if mode=='voice':
                actual=voice_status(request_id)
                if actual['active']:
                    stage='resume-guide'
                    if not actual['guideDelivered']:greet_voice(prior['threadId'])
                    save(STATE,{**prior,'phase':'requested'})
                    return {'phase':'requested','threadId':prior['threadId']}
        # A retried preparation reuses its chat and never appends a duplicate guide.
        stage='prepare-chat'
        thread_id = create_chat(env, mode)
        save(STATE, {'requestId': request_id, 'threadId': thread_id, 'phase': 'prepared', 'windowId': window})
        send_key('stop', env)
        native = os.environ.get('CODEX_WORKSHOP_LAB') == 'true'
        stage='open-chat'
        open_chat_link(thread_id, env, native=native)
        # Wait for observed native ownership; no fixed delay can prove the chat loaded.
        if native:
            stage='native-owner'
            prepare_native_chat(thread_id)
        else:
            time.sleep(1.5)
        if mode == 'voice':
            stage='voice-connect'
            # The relay checks the exact thread ID on the native start request.
            # A child's freely chosen name is never an automation selector.
            save(STATE, {'requestId': request_id, 'threadId': thread_id, 'phase': 'prepared', 'windowId': window,
                         'mode': 'voice', 'voiceLaunchUntil': time.time()+90})
            DesktopVoice(env).start(None, verified=True, ready=lambda: voice_ready(thread_id))
            stage='voice-guide'
            greet_voice(thread_id)
        elif os.environ.get('CODEX_WORKSHOP_LAB') == 'true':
            from voice_handoff import keyboard_guide
            keyboard_guide(thread_id)
        phase = 'requested' if mode == 'voice' else 'opened'
        save(STATE, {'requestId': request_id, 'threadId': thread_id, 'phase': phase, 'windowId': window})
        return {'phase': phase, 'threadId': thread_id}
    except Exception as error:
        diagnostic('launch-failed',stage=stage,errorType=type(error).__name__)
        raise
    finally:
        LOCK.release()


def launch_build(request_id, intent_id, revision):
    """Launch only the saved, confirmed tutorial plan through the native writer."""
    try:
        request_id = str(uuid.UUID(request_id))
        intent_id = str(uuid.UUID(intent_id))
    except (ValueError, TypeError, AttributeError):
        raise ValueError('Refresh your saved game idea before building.')
    if not LOCK.acquire(blocking=False):
        raise ValueError('Your game chat is opening. Give it a moment.')
    try:
        progress = Progress()
        state = progress.read()
        intent = state.get('intent') or {}
        if intent.get('id') != intent_id or intent.get('confirmed') is not True:
            raise ValueError('Confirm this saved idea before building.')
        delivery = intent.get('delivery') or {}
        # The durable intent, not a browser refresh or new click id, owns deduplication.
        if delivery.get('status') == 'delivered':
            return {'ok': True, 'alreadyDelivered': True, 'threadId': state['threadId'],
                    'requestId': request_id, 'status': progress.status()}
        if delivery.get('status') == 'pending' and delivery.get('id'):
            raise ValueError('This build handoff has not confirmed. Open your game chat before trying again.')
        if type(revision) is not int or revision != state['revision']:
            raise ValueError('Your game idea changed. Refresh it before building.')
        if not native_ready():
            raise ValueError('Your game helper is still starting. Your saved idea is safe; try Build in a moment.')
        from voice_handoff import assert_idle, build_saved_idea
        if state.get('threadId'):
            prior = json.loads(STATE.read_text()) if STATE.exists() else {}
            if prior.get('threadId') != state['threadId']:
                # A prior preparation can save a chat before Electron opens it. Observe that exact chat on retry.
                save(STATE, {'requestId':request_id, 'threadId':state['threadId'], 'phase':'preparing',
                             'windowId':prior.get('windowId')})
            assert_idle(state['threadId'], allow_voice=True)
        env = environment()
        # A signed Weekend click opens an authenticated thread by deep link. No
        # window shortcut is sent. The desktop helper can be minimized while
        # the child is in the Weekend browser.
        native_weekend = (state.get('weekendEvent') is True and os.environ.get('CODEX_NATIVE') == 'true'
                          and os.environ.get('CODEX_WORKSHOP_LAB') == 'true')
        window = None if native_weekend else app_window(env)
        thread_id = create_chat(env, 'build')
        save(STATE, {'requestId': request_id, 'threadId': thread_id, 'phase': 'prepared', 'windowId': window})
        open_chat_link(thread_id, env, native=True)
        prepare_native_chat(thread_id)
        build_saved_idea(thread_id, intent_id)
        save(STATE, {'requestId': request_id, 'threadId': thread_id, 'phase': 'building', 'windowId': window})
        return {'ok': True, 'threadId': thread_id, 'requestId': request_id, 'status': progress.status()}
    finally:
        LOCK.release()



def assert_selection_idle(current, require_observed=False):
    """Navigation checks the observed desktop, even before the selected chat opens."""
    thread = current.get('threadId')
    try:
        prepared = json.loads(STATE.read_text()).get('threadId')
        if prepared:
            thread = str(uuid.UUID(prepared))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    if thread:
        from voice_handoff import assert_idle
        assert_idle(thread)
    elif require_observed:
        raise ValueError('Open your current game chat before changing creations; its status is unavailable.')


def select_tutorial(number, revision):
    if not LOCK.acquire(blocking=False):
        raise ValueError('Wait for your game chat to open before changing tutorials.')
    try:
        progress = Progress()
        current = progress.read()
        if number != current.get('tutorialId', 1):
            assert_selection_idle(current)
        return progress.select_tutorial(number, revision)
    finally:
        LOCK.release()


def select_chapter(number, revision):
    if not LOCK.acquire(blocking=False):
        raise ValueError('Wait for your game chat to open before changing chapters.')
    try:
        progress = Progress()
        current = progress.read()
        if number != current.get('guidedChapter', 1) or current.get('tutorialId', 1) != 1:
            assert_selection_idle(current)
        return progress.select_chapter(number, revision)
    finally:
        LOCK.release()



def studio_action(action, identity, revision, foundation_id=None):
    # HTTP and CLI share one coordinator; no HTTP loopback or model requests.
    if action not in ('new', 'select'):
        raise ValueError('Choose a saved creation or make a new one.')
    if not LOCK.acquire(blocking=False):
        raise ValueError('Wait for your game chat to open before changing creations.')
    try:
        progress = Progress()
        if not native_ready():
            raise ValueError('The workshop is still starting. Your saved creations are safe.')
        assert_selection_idle(progress.read(), require_observed=True)
        if action == 'new':
            return (progress.create_studio(identity, revision, foundation_id) if foundation_id is not None
                    else progress.create_studio(identity, revision))
        return progress.select_studio(identity, revision)
    finally:
        LOCK.release()


def stop():
    with LOCK:
        send_key('stop', environment())
    return {'phase': 'stopped'}


if __name__ == '__main__':
    install_defaults(HOME)
    install_shortcuts()


PROFILE = Path('/config/.local/state/codex-desktop/workshop-profile.json')
API_KEY_PROFILE = Path('/etc/gamechangers/api-key-profile').is_file()


def profile_id():
    try:
        return str(uuid.UUID(json.loads(PROFILE.read_text())['id']))
    except (FileNotFoundError, ValueError, TypeError, KeyError, AttributeError):
        ident = str(uuid.uuid4())
        save(PROFILE, {'id': ident})
        return ident


def file_version(path, *, directory=False):
    try:
        stat = path.stat()
    except OSError:
        return None
    return (stat.st_dev, stat.st_ino) if directory else (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)


def setup_key(ident):
    return (ident, API_KEY_PROFILE, file_version(HOME/'auth.json'), file_version(HOME/'config.toml'),
            file_version(Path(ROOT), directory=True))


def discover_setup():
    # Use the actual CLI directly for account discovery. A status request must not
    # create its own desktop voice relay and report that relay as the child's window.
    api = None
    signed_in = None
    project = None
    deadline = time.monotonic() + 70
    def rpc(method, params):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        return api.rpc(method, params, timeout=min(45, remaining))
    try:
        api = AppServer(environment(), executable=REAL)
        rpc('initialize', {'clientInfo': {'name': 'p4_workshop_setup', 'version': '1.0'},
                           'capabilities': {'experimentalApi': True}})
        api.send({'method': 'initialized'})
        try:
            cursor = None
            seen = set()
            while True:
                page = rpc('project/list', {'limit': 100, 'cursor': cursor})
                found = any(any(root['path'] == ROOT for root in project['roots']) for project in page['data'])
                cursor = page.get('nextCursor')
                if found or not cursor:
                    project = found
                    break
                if cursor in seen:
                    raise ValueError('Repeated project page')
                seen.add(cursor)
        except (KeyError, TypeError, ValueError, OSError, TimeoutError):
            project = None
        # Project discovery is local. A slow remote account route must not hide
        # a project already found on this laptop.
        account = rpc('account/read', {'refreshToken': False}).get('account')
        signed_in = (isinstance(account, dict) and account.get('type') == 'apiKey'
                     if API_KEY_PROFILE else account is not None)
        return signed_in, project
    except Exception:
        return signed_in, project
    finally:
        if api:
            api.close()


class SetupReadiness:
    def __init__(self):
        self.lock = threading.Lock()
        self.key = None
        self.result = (None, False)
        self.valid_until = 0
        self.retry_at = 0
        self.running = False

    def refresh(self, key):
        try:
            signed, project = discover_setup()
        except Exception:
            signed, project = None, None
        with self.lock:
            self.running = False
            if key != self.key or key != setup_key(key[0]):
                return
            now = time.monotonic()
            complete = signed is not None and project is not None
            if complete or signed is False or now >= self.valid_until:
                self.result = (signed, project is True)
                # Keep a confirmed signed-out project visible while its slow
                # recheck runs. A changed auth/config/root key invalidates it
                # immediately; unknown or missing projects keep the short TTL.
                self.valid_until = now + (60 if signed is not None and project else 3)
            # A failed refresh cannot extend the hard expiry of an older result.
            self.retry_at = now + (30 if complete and signed and project else 3)

    def read(self):
        with self.lock:
            ident = profile_id()
            key = setup_key(ident)
            now = time.monotonic()
            if self.key != key:
                self.key = key
                self.result = (None, False)
                self.valid_until = self.retry_at = 0
            if now >= self.retry_at and not self.running:
                self.running = True
                try:
                    threading.Thread(target=self.refresh, args=(key,), daemon=True).start()
                except RuntimeError:
                    self.running = False
                    self.retry_at = now + 3
            signed, project = self.result if now < self.valid_until else (None, False)
        result = {'profileId': ident, 'signedIn': signed, 'projectReady': project}
        if API_KEY_PROFILE:
            result['apiKeyProfile'] = True
        return {**result, 'nativeReady': native_ready()}


SETUP_READINESS = SetupReadiness()


def readiness():
    return SETUP_READINESS.read()
