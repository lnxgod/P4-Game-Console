"""Native-only, loopback workstation controls with a fixed command vocabulary."""
import json
import os
import re
import subprocess
import threading
import time
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

import audio_status
import app_login
import desktop_keyring
from quick_build import app_window, environment
from workshop_lab import Handler as WorkshopHandler
import quick_build
import system_health
import workshop_questions
import device_setup
import device_send
import question_speech
import workshop_activity

SANDBOX_READY = Path('/config/.codex/ipc/sandbox-ready')
SANDBOX_FAILED = Path('/config/.codex/ipc/sandbox-failed')
HELPER = Path('/usr/bin/chatgpt')
CONTROL_GATE = threading.Lock()
ACTIVE_CONTROLS = 0


class StartupWait:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending_profile = None
        self.since = None

    def is_slow(self, result):
        # A second readiness check after a long break starts its own wait.
        with self.lock:
            if all(result.get(key) is True for key in ('signedIn', 'projectReady', 'nativeReady')):
                self.since = None
                return False
            now = time.monotonic()
            profile = result.get('profileId')
            if self.since is None or profile != self.pending_profile:
                self.since = now
                self.pending_profile = profile
            return now - self.since > 90


STARTUP_WAIT = StartupWait()


def provider_reconnect_required():
    marker = workshop_activity.SIGN_IN_REQUIRED
    if not marker.is_file():
        return False
    if quick_build.API_KEY_PROFILE:
        try:
            # A rotated local key gets one real retry. A later rejection updates the marker.
            return (quick_build.HOME/'auth.json').stat().st_mtime_ns <= marker.stat().st_mtime_ns
        except OSError:
            pass
    return True


def network_route(proc=Path('/proc/net')):
    inspected = False
    for name in ('route', 'ipv6_route'):
        try:
            rows = (proc / name).read_text().splitlines()
        except (OSError, UnicodeError):
            continue
        inspected = True
        for row in rows:
            fields = row.split()
            try:
                if name == 'route':
                    interface, destination, flags, mask = fields[0], fields[1], int(fields[3], 16), fields[7]
                    default = destination == mask == '00000000'
                else:
                    destination, prefix, flags, interface = fields[0], fields[1], int(fields[8], 16), fields[9]
                    default = destination == '0' * 32 and prefix == '00'
            except (IndexError, ValueError):
                continue
            # Linux adds an unreachable IPv6 default on lo even with all radios off.
            if default and interface != 'lo' and flags & 1 and not flags & 0x200:
                return True
    return False if inspected else None


INSTRUCTOR_TOOL = Path('/usr/local/bin/workshop-account')
INSTRUCTOR_TERMINAL = Path('/usr/bin/xfce4-terminal')
ENROLLMENT_LOCK = threading.Lock()
enrollment_terminal = None


def remember_explicit_focus():
    # The session-start helper normally raises the child screen once. Never
    # override an instructor who has explicitly selected another window.
    try:
        (Path('/run/user')/str(os.getuid())/'workshop-user-focus').touch(mode=0o600)
    except OSError:
        pass


def instructor_device_signin():
    global enrollment_terminal
    if not (INSTRUCTOR_TOOL.is_file() and INSTRUCTOR_TERMINAL.is_file()):
        return 503, {'error': 'Choose Go to desktop sign-in on this laptop.'}
    if network_route() is False:
        return 409, {'error': 'Connect to Wi-Fi from the panel first. Then choose Use an instructor device code.'}
    if (quick_build.readiness().get('signedIn') is True
            and not workshop_activity.SIGN_IN_REQUIRED.is_file()):
        return 409, {'error': 'This laptop is already signed in. Return to the Workshop.'}
    try:
        env = environment()
        remember_explicit_focus()
        with ENROLLMENT_LOCK:
            if enrollment_terminal is not None and enrollment_terminal.poll() is None:
                subprocess.run(['xdotool','search','--onlyvisible','--pid',str(enrollment_terminal.pid),
                                'windowactivate'],env=env,check=False,timeout=2,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                return 200, {'launched': True}
            enrollment_terminal = subprocess.Popen(
                [str(INSTRUCTOR_TERMINAL),'--disable-server','--title=Instructor sign-in','--hold',
                 '--execute',str(INSTRUCTOR_TOOL),'login'],
                env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            return 202, {'launched': True}
    except (OSError, subprocess.SubprocessError):
        return 503, {'error': 'Open Instructor sign-in from the applications menu, or choose desktop sign-in.'}


def focus_desktop_window():
    """Focus an existing Codex window; the session supervisor owns startup."""
    pending = (202, {'opened': False, 'pending': True})
    manual = (503, {'error': 'Open Codex from the panel at the bottom of the screen. You can choose Sign in with ChatGPT there.'})
    remember_explicit_focus()
    try:
        env = environment()
        window = app_window(env)
    except subprocess.CalledProcessError as error:
        # xdotool search returns 1 before Electron maps its first window.
        return pending if error.returncode == 1 else manual
    except subprocess.TimeoutExpired:
        return pending
    except (OSError, ValueError):
        return manual
    try:
        subprocess.run(['xdotool', 'windowactivate', '--sync', window], env=env, check=True, timeout=3)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        # The splash window can disappear between search and activation.
        return pending
    except OSError:
        return manual
    return 200, {'opened': True}


def helper_processes():
    """Process names and owned workspace CWD only; no arguments or credentials."""
    native = False
    building = False
    try:
        processes = list(Path('/proc').glob('[0-9]*'))
        if not processes:
            return None, None
        for process in processes:
            try:
                if process.stat().st_uid != os.getuid():
                    continue
                name = (process / 'comm').read_text().strip().lower()
                if name in ('chatgpt', 'codex', 'codex.real'):
                    native = True
                if name in ('clang', 'clang++', 'cc1', 'cmake', 'ninja', 'make', 'gcc', 'g++'):
                    cwd = (process / 'cwd').resolve(strict=True)
                    if cwd == Path(quick_build.ROOT) or Path(quick_build.ROOT) in cwd.parents:
                        building = True
            except FileNotFoundError:
                continue  # A process exited during the read.
            except (OSError, RuntimeError):
                return None, None
        return native, building
    except OSError:
        return None, None


def serial_blockers():
    reasons = []
    try:
        with urllib.request.urlopen('http://127.0.0.1:8788/local/status', timeout=.75) as response:
            raw = response.read(1048577)
        if len(raw) > 1048576:
            raise ValueError('The USB bridge status is too large.')
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError('The USB bridge status is unavailable.')
        if value.get('mapped') is True or value.get('inUse') is True:
            reasons.append('A USB console is connected to the browser. Finish the transfer and disconnect it in the workshop first.')
    except (OSError, ValueError):
        pass  # A direct device lease below still catches a stopped bridge.
    for path in [*Path('/dev').glob('ttyACM*'), *Path('/dev').glob('ttyUSB*')]:
        if not re.fullmatch(r'tty(?:ACM|USB)\d+', path.name) or not path.is_char_device():
            continue
        try:
            result = subprocess.run(['/usr/bin/sudo', '-n', '/usr/bin/fuser', '-s', '--', str(path)],
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=2, check=False)
            if result.returncode == 0:
                reasons.append('A USB console is in use. Wait for flashing or copying to finish, then disconnect it.')
                break
            if result.returncode != 1:
                raise ValueError('The USB lease could not be checked.')
        except (OSError, ValueError, subprocess.SubprocessError):
            reasons.append('The USB console status is unavailable. Finish its transfer and unplug it before shutting down.')
            break
    return reasons


def shutdown_blockers():
    """Reject a power-off while a real build, device job or voice call is active."""
    from missions import Progress
    import voice_handoff
    reasons = serial_blockers()
    if system_health.package_activity.status().get('active') is True:
        reasons.append('Packages are being installed. Wait for setup to finish before shutting down.')
    if device_setup.active_work() or device_send.active_work():
        reasons.append('A device is being checked or flashed. Wait for it to finish.')
    helper, compiler = helper_processes()
    if compiler:
        reasons.append('Your game is still compiling. Wait for it to finish.')
    saved = Progress().read()
    if helper is not False and ((saved.get('intent') or {}).get('execution') or {}).get('status') in ('queued', 'building'):
        reasons.append('Your game is still building. Wait for it to finish.')
    thread = saved.get('threadId')
    if thread:
        observations = []
        for path in voice_handoff.relay_paths():
            try:
                value = voice_handoff.exchange(path, {'action': 'questions', 'threadId': thread}, timeout=.35)
                if value.get('connected') is True and isinstance(value.get('activity'), dict):
                    observations.append(value)
            except (OSError, ValueError):
                continue
        if not observations and helper is not False:
            reasons.append('The game helper status is unavailable. Ask your instructor to close Codex before shutting down.')
        elif any(value.get('voiceActive') for value in observations):
            reasons.append('End your voice conversation before shutting down.')
        if any(value['activity'].get('desktopBusy') for value in observations):
            reasons.append('The game helper is still working. Wait for it to finish.')
        if any(not (value['activity'].get('available') is True or value['activity'].get('idleDesktop') is True)
               for value in observations):
            reasons.append('The game helper status is still loading. Try again in a moment.')
    return reasons


def run(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.DEVNULL, timeout=5).strip()


def pulse_devices(kind):
    rows = json.loads(run('pactl', '-f', 'json', 'list', kind))
    # PulseAudio calls the backing sink "monitor_source" in its JSON output.
    # Keep synthetic playback monitors out of the microphone selector.
    return [row for row in rows if kind != 'sources' or (
        not row.get('monitor_source') and row.get('monitor_of_sink') in (None, 4294967295, '4294967295'))]


def choices(rows):
    return [dict(id=str(row['index']), name=row['name'], label=row.get('description') or row['name'])
            for row in rows]


def devices(kind):
    return choices(pulse_devices(kind))


def audio():
    defaults = json.loads(run('pactl', '-f', 'json', 'info'))
    sources, sinks = pulse_devices('sources'), pulse_devices('sinks')
    source = next((row for row in sources if row['name'] == defaults.get('default_source_name')), None)
    sink = next((row for row in sinks if row['name'] == defaults.get('default_sink_name')), None)
    if sink is None:
        raise ValueError('The default speakers disconnected.')
    levels = []
    for channel in sink.get('volume', {}).values():
        level = re.fullmatch(r'(\d+)%', str(channel.get('value_percent', '')))
        if level:
            levels.append(int(level[1]))
    if not levels:
        raise ValueError('Output volume is unavailable.')
    return {'sources': choices(sources), 'sinks': choices(sinks),
            'source': source['name'] if source else None, 'sink': sink['name'],
            'volume': max(levels), 'mic': source is not None and source.get('mute') is False,
            'sound': sink.get('mute') is False}


def control(body):
    if not isinstance(body, dict) or not isinstance(body.get('action'), str):
        raise ValueError('Choose an audio control.')
    action = body['action']
    if action in ('mic', 'sound'):
        if set(body) != {'action', 'enabled'} or type(body['enabled']) is not bool:
            raise ValueError('Choose on or off.')
        kind = 'source' if action == 'mic' else 'sink'
        target = f'@DEFAULT_{kind.upper()}@'
        if action == 'mic' and body['enabled']:
            target = run('pactl', 'get-default-source')
            if not any(row['name'] == target for row in devices('sources')):
                raise ValueError('Choose a connected microphone before talking.')
        run('pactl', f'set-{kind}-mute', target, '0' if body['enabled'] else '1')
    elif action == 'volume':
        if set(body) != {'action', 'percent'} or type(body['percent']) is not int or not 0 <= body['percent'] <= 110:
            raise ValueError('Volume must be between 0 and 110.')
        run('pactl', 'set-sink-volume', '@DEFAULT_SINK@', str(body['percent']) + '%')
    elif action in ('source', 'sink'):
        if set(body) != {'action', 'id'} or not isinstance(body['id'], str):
            raise ValueError('Select a connected device.')
        choices = devices('sources' if action == 'source' else 'sinks')
        selected = next((v for v in choices if v['id'] == body['id']), None)
        if selected is None:
            raise ValueError('That device disconnected. Refresh the device list.')
        # Keep the saved mute state of both devices when switching inputs.
        run('pactl', f'set-default-{action}', selected['name'])
        streams = json.loads(run('pactl', '-f', 'json', 'list', 'source-outputs' if action == 'source' else 'sink-inputs'))
        for stream in streams:
            properties = stream.get('properties', {})
            binary = Path(properties.get('application.process.binary', '')).name.lower()
            name = properties.get('application.name', '').lower()
            # Electron labels its stream Chromium. Match the native executable,
            # while leaving the workshop browser and unrelated apps untouched.
            if binary in ('chatgpt', 'codex') or not binary and name in ('chatgpt', 'codex'):
                run('pactl', 'move-source-output' if action == 'source' else 'move-sink-input', str(int(stream['index'])), selected['name'])
    else:
        raise ValueError('Unknown audio control.')
    return audio()


def device_status():
    setup = device_setup.status()
    sending = device_send.status()
    return {**setup, 'send': sending}


class ChatLaunches:
    """Keep one native launch in flight and recognize retries of an exact request."""
    def __init__(self):
        self.lock = threading.Lock()
        self.jobs = {}
        self.active = None

    def busy(self):
        with self.lock:
            return self.active is not None

    def request(self, body, *, start):
        if (set(body) != {'requestId', 'mode'} or not isinstance(body['requestId'], str)
                or body['mode'] not in ('voice', 'text')):
            raise ValueError('Choose voice or keyboard to open your game helper.')
        try:
            request_id = str(uuid.UUID(body['requestId']))
        except ValueError:
            raise ValueError('Reopen your game helper from Game Workshop.') from None
        mode = body['mode']
        with self.lock:
            job = self.jobs.get(request_id)
            if job is not None and job['mode'] != mode:
                raise ValueError('This request belongs to a different chat mode.')
            if job is None:
                job = {'requestId': request_id, 'mode': mode, 'launchState': 'unknown'}
                if not start:
                    return job
                if self.active is not None:
                    raise ValueError('A game helper is already opening. Give it a moment.')
                # Keep completed requests briefly so a reload or dropped HTTP reply
                # can collect its result without running the command a second time.
                if len(self.jobs) >= 32:
                    del self.jobs[next(iter(self.jobs))]
                job['launchState'] = 'opening'
                self.jobs[request_id] = job
                self.active = request_id
                try:
                    threading.Thread(target=self._run, args=(request_id, mode), daemon=True).start()
                except RuntimeError:
                    self.active = None
                    del self.jobs[request_id]
                    raise ValueError('Your helper could not start yet. Try again in a moment.') from None
            return job.copy()

    def _run(self, request_id, mode):
        try:
            quick_build.start(request_id, mode)
            outcome = {'launchState': 'ready'}
        except ValueError as error:
            outcome = {'launchState': 'failed', 'message': str(error)[:512]}
        except Exception:
            outcome = {'launchState': 'failed', 'message': 'Your helper could not open. Your game idea is saved.'}
        with self.lock:
            self.jobs[request_id].update(outcome)
            self.active = None


CHAT_LAUNCHES = ChatLaunches()


def workshop_game_voice_available():
    tools = Path(__file__).resolve().parent
    return all((tools / (name+'.py')).is_file() for name in
               ('workshop_voice_session', 'workshop_dialogue', 'workshop_voice_audio')) and Path('/usr/local/bin/p4-whisper').is_file() and Path('/usr/share/codex-desktop/p4-voice/base.en-q5_1.bin').is_file()


def workshop_game_voice_busy():
    if not workshop_game_voice_available():
        return False
    from workshop_voice_session import SESSIONS
    return SESSIONS.busy()



class Handler(WorkshopHandler):
    def reply(self, code, value):
        if self.path == '/workshop/activity' and code == 200:
            value = {**value, 'providerSignInRequired': provider_reconnect_required()}
        return super().reply(code, value)

    def download(self, data, content_type, filename):
        self.send_response(200)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Content-Disposition', 'attachment; filename="'+filename+'"')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(data)

    def library(self):
        from missions import Progress
        from workshop_preview import Preview
        from arcade import Arcade
        import workshop_library
        size = int(self.headers.get('Content-Length', '0'))
        importing = self.path == '/native/library/import'
        expected_type, maximum = ('application/zip', workshop_library.MAX_ARCHIVE) if importing else ('application/json', 16)
        if self.headers.get('Content-Type') != expected_type or not 0 < size <= maximum:
            raise ValueError('Choose a Workshop backup ZIP within the 128 MB limit.' if importing else 'Use the Export games button.')
        previous_timeout = self.connection.gettimeout()
        try:
            self.connection.settimeout(30)
            payload = self.rfile.read(size)
        finally:
            self.connection.settimeout(previous_timeout)
        if len(payload) != size:
            raise ValueError('The backup upload was incomplete. Nothing was restored.')
        if not importing and json.loads(payload) != {}:
            raise ValueError('Use the Export games button.')
        with quick_build.LOCK:
            progress = Progress()
            quick_build.assert_selection_idle(progress.read())
            if device_setup.active_work() or device_send.active_work():
                raise ValueError('Wait for the USB operation to finish before exporting or restoring games.')
            preview = Preview(progress)
            with preview.locked():
                if preview.current() or Arcade(progress).current():
                    raise ValueError('Close the game window before exporting or restoring games.')
                if importing:
                    return self.reply(200, workshop_library.import_library(progress, payload))
                return self.download(workshop_library.export_library(progress), 'application/zip', 'workshop-games.zip')

    def do_GET(self):
        if self.path == '/native/courseware':
            from courseware_web import serve
            return serve(self, 'GET')
        if self.path == '/auth/status' and provider_reconnect_required():
            if not self.authenticated():
                return self.reply(401, {'error': 'Open the local workshop.'})
            # Cached identity cannot complete a new OAuth flow after a provider rejection.
            # Preserve a real pending callback and leave its official receiver in control.
            flow = app_login.status()
            if flow.get('phase') in ('idle', 'complete'):
                flow = {'phase': 'expired'}
            return self.reply(200, {'flow': flow, 'keyring': desktop_keyring.status()})
        if self.path == '/native/device/test-ports':
            if not self.authenticated(): return self.reply(401, {'error':'Open the local workshop.'})
            from missions import Progress
            try: return self.reply(200, device_send.test_ports(Progress()))
            except (OSError, ValueError): return self.reply(503, {'error':'Reconnect your handheld and try again.'})
        if self.path in ('/native/questions', '/native/system', '/native/diagnostics', '/native/support-report', '/native/device/status'):
            if not self.authenticated():
                return self.reply(401, {'error': 'Open the local workshop.'})
            try:
                if self.path == '/native/support-report':
                    return self.download(json.dumps(system_health.diagnostics(), indent=2).encode(),
                                         'application/json', 'workshop-support-report.json')
                read = {'/native/questions': workshop_questions.pending,
                        '/native/system': system_health.status,
                        '/native/diagnostics': system_health.diagnostics,
                        '/native/device/status': device_status}[self.path]
                return self.reply(200, read())
            except (OSError, ValueError, subprocess.SubprocessError):
                return self.reply(503, {'error': 'This workstation status is still loading. Try again.'})
        if self.path == '/quick-build/status':
            if not self.authenticated():
                return self.reply(401, {'error': 'Open the local workshop.'})
            value = quick_build.readiness()
            ready = SANDBOX_READY.is_file()
            result = {**value, 'workshopGameVoice': workshop_game_voice_available(), 'sandboxReady': ready, 'nativeReady': value['nativeReady'] and ready}
            if provider_reconnect_required():
                result.update(signedIn=False, providerSignInRequired=True)
            result['networkRoute'] = network_route()
            result['instructorDeviceSignIn'] = INSTRUCTOR_TOOL.is_file() and INSTRUCTOR_TERMINAL.is_file()
            slow = STARTUP_WAIT.is_slow(result)
            if not HELPER.is_file():
                result['startupError'] = 'The game helper is missing. Ask your instructor to reinstall this laptop using the corrected workshop USB.'
            elif SANDBOX_FAILED.is_file():
                result['startupError'] = 'The workstation check did not pass. Ask your instructor to check the startup log before making a game.'
            elif slow and result.get('signedIn') is not False and (result.get('signedIn') is None or result['networkRoute'] is False):
                result['helperReconnecting'] = True
            elif slow and result.get('signedIn') is True:
                result['startupError'] = 'Your helper is taking longer than expected. Ask your instructor to check the connection and sign-in.'
            return self.reply(200, result)
        if self.path != '/native/status':
            return super().do_GET()
        if not self.authenticated():
            return self.reply(401, {'error': 'Open the local workshop.'})
        try:
            return self.reply(200, {**audio(),'voice':quick_build.voice_status()})
        except (OSError, ValueError, subprocess.SubprocessError):
            return self.reply(503, {'error': 'Laptop audio is starting or no device is available.'})

    def do_POST(self):
        global ACTIVE_CONTROLS
        # Serialize only the decision to begin a control. Long voice handoffs
        # must not hold this lock and prevent a question from being answered.
        with CONTROL_GATE:
            if system_health.shutdown_pending():
                return self.reply(409, {'error': 'The laptop is shutting down. Wait until it turns off.'})
            if self.path == '/native/shutdown':
                if ACTIVE_CONTROLS or CHAT_LAUNCHES.busy() or workshop_game_voice_busy():
                    return self.reply(409, {'error': 'A workstation action is finishing. Try shutting down again in a moment.'})
                return self._do_POST()
            ACTIVE_CONTROLS += 1
        try:
            return self._do_POST()
        finally:
            with CONTROL_GATE:
                ACTIVE_CONTROLS -= 1

    def _do_POST(self):
        if self.path == '/native/courseware/check':
            from courseware_web import serve
            return serve(self, 'POST')
        if (self.path in ('/quick-build/start', '/tutorial/build') and self.authenticated()
                and provider_reconnect_required()):
            message = ('Ask your instructor to check the Workshop API key. Your game idea is saved.'
                       if quick_build.API_KEY_PROFILE else 'Ask your instructor to sign in again. Your game idea is saved.')
            return self.reply(409, {'error': message})
        if self.path in ('/quick-build/start', '/tutorial/build', '/studio/new', '/studio/select', '/studio/remix') and not SANDBOX_READY.is_file():
            return self.reply(503, {'error': 'The workstation sandbox check has not passed yet. Wait a moment or ask your instructor to inspect the startup check.'})
        async_start = self.path == '/quick-build/start' and self.headers.get('Prefer') == 'respond-async'
        if not self.path.startswith('/native/') and not async_start:
            return super().do_POST()
        expected = 'http://' + self.headers.get('Host', '')
        if (not self.authenticated() or self.headers.get('Origin') != expected or
                self.headers.get('X-Codex-Action') != '1'):
            return self.reply(403, {'error': 'Use the controls in your local workshop.'})
        try:
            if self.path in ('/native/library/export', '/native/library/import'):
                return self.library()
            size = int(self.headers.get('Content-Length', '0'))
            maximum = workshop_questions.MAX_REQUEST_BYTES if self.path == '/native/questions/answer' else (4096 if self.path == '/native/game-voice/answer' else 1024)
            if self.headers.get('Content-Type') != 'application/json' or not 0 < size <= maximum:
                raise ValueError('Invalid control request.')
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError('Invalid control request.')
            if async_start or self.path == '/native/chat-status':
                try:
                    job = CHAT_LAUNCHES.request(body, start=async_start)
                except ValueError as error:
                    return self.reply(409, {'error': str(error)})
                return self.reply(202 if async_start and job['launchState'] == 'opening' else 200, job)
            if self.path.startswith('/native/game-voice/'):
                if not workshop_game_voice_available():
                    return self.reply(503, {'error': 'The installed game helper needs instructor attention.'})
                from workshop_voice_session import SESSIONS
                try:
                    value = SESSIONS.handle(self.path.rsplit('/', 1)[1], body)
                except ValueError as error:
                    return self.reply(409, {'error': str(error)[:250]})
                return self.reply(200, value)
            if self.path == '/native/questions/answer':
                with quick_build.LOCK:
                    value = workshop_questions.answer(body)
            elif self.path == '/native/questions/read-aloud':
                return self.download(question_speech.read_aloud(body), 'audio/wav', 'workshop-question.wav')
            elif self.path in ('/native/device/probe', '/native/device/install', '/native/device/send'):
                with quick_build.LOCK:
                    if device_setup.active_work() or device_send.active_work():
                        raise ValueError('A USB operation is already running. Leave its cable connected until it finishes.')
                    if self.path == '/native/device/send':
                        from missions import Progress
                        value = device_send.control(body, Progress())
                    else:
                        value = device_setup.control(self.path.rsplit('/', 1)[1], body)
            elif self.path == '/native/shutdown':
                with quick_build.LOCK:
                    value = system_health.request_shutdown(body, blockers=shutdown_blockers())
            elif self.path == '/native/audio':
                value = control(body)
            elif self.path == '/native/workflow':
                from missions import Progress
                from workshop_flow import control as flow_control
                with quick_build.LOCK:
                    value = flow_control(Progress(), body)
            elif self.path == '/native/voice-status' and set(body)=={'requestId'}:
                value = quick_build.voice_status(body['requestId'])
            elif self.path == '/native/focus' and body == {}:
                return self.reply(*focus_desktop_window())
            elif self.path == '/native/instructor/device-signin' and body == {}:
                return self.reply(*instructor_device_signin())
            else:
                raise ValueError('Unknown workstation control.')
            return self.reply(200, value)
        except ValueError as error:
            if self.path == '/native/questions/read-aloud':
                return self.reply(503 if isinstance(error, question_speech.Unavailable) else 409, {'error': str(error)[:512]})
            if self.path in ('/native/questions/answer', '/native/device/probe', '/native/device/install', '/native/device/send', '/native/shutdown', '/native/library/export', '/native/library/import'):
                return self.reply(409, {'error': str(error)[:1024]})
            return self.reply(400, {'error': 'The workstation control could not finish. Check the app or selected audio device.'})
        except (OSError, subprocess.SubprocessError):
            if self.path in ('/native/questions/answer', '/native/device/probe', '/native/device/install', '/native/device/send', '/native/shutdown', '/native/library/export', '/native/library/import'):
                return self.reply(503, {'error': 'This action did not confirm. Refresh its status or ask your instructor to check before trying again.'})
            return self.reply(400, {'error': 'The workstation control could not finish. Check the app or selected audio device.'})


if __name__ == '__main__':
    if os.environ.get('CODEX_NATIVE') != 'true':
        raise SystemExit('Native workstation mode is required.')
    os.umask(0o077)
    audio_status.SOURCE = '@DEFAULT_SOURCE@'
    from preview_handoff import start_receiver
    start_receiver()
    from workshop_flow import start_monitor
    start_monitor()
    ThreadingHTTPServer(('127.0.0.1', 8787), Handler).serve_forever()
