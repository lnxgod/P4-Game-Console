"""Independent, bounded Tab5 setup jobs for the native workshop.

The UI never supplies shell commands, images, offsets or a device identity.
An explicit install request authorizes one fresh probe-and-install operation.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import threading
import time

PACKAGE = Path('/usr/share/codex-desktop/device-firmware/tab5-kids')
PACKAGE_VERSION = '1.21'
MANIFEST_SHA256 = '00eaa7cdab2484cd6dc23e8705793f3970a64f72243958f4e4e8c0fb8a2aa293'
WORKER = Path(__file__).with_name('device_setup_worker.py')
STATE = Path('/config/.codex/workshop-device')
PYTHON = Path('/opt/espressif/python_env/idf5.5_py3.13_env/bin/python')
INHIBITOR = Path('/usr/bin/systemd-inhibit')
LOCK = threading.RLock()
JOB = None
PROBE = None


def ports():
    """Enumerate only native Espressif USB candidates; this is not model detection."""
    result = []
    for tty in sorted(Path('/sys/class/tty').glob('ttyACM*')):
        for parent in (tty.resolve(), *tty.resolve().parents):
            try:
                vendor = (parent / 'idVendor').read_text().strip().lower()
                product = (parent / 'idProduct').read_text().strip().lower()
            except OSError:
                continue
            if (vendor, product) == ('303a', '1001'):
                path = '/dev/' + tty.name
                if Path(path).is_char_device():
                    result.append({'port': path, 'label': 'USB console · ' + tty.name})
            break
    return result


def package_ready():
    try:
        return (hashlib.sha256((PACKAGE / 'manifest.json').read_bytes()).hexdigest() == MANIFEST_SHA256
                and PYTHON.is_file() and INHIBITOR.is_file())
    except OSError:
        return False


def port_identity(port):
    """Bind a selected live USB enumeration before its worker can start."""
    if not isinstance(port, str) or not re.fullmatch(r'/dev/ttyACM[0-9]+', port):
        raise ValueError('Choose a connected classroom Tab5.')
    target = (Path('/sys/class/tty') / Path(port).name).resolve(strict=True)
    info = Path(port).stat()
    if not stat.S_ISCHR(info.st_mode):
        raise ValueError('The selected USB console is no longer connected.')
    for parent in (target, *target.parents):
        try:
            values = [(parent/name).read_text().strip() for name in
                      ('idVendor', 'idProduct', 'serial', 'busnum', 'devnum')]
        except OSError:
            continue
        if values[:2] != ['303a', '1001'] or not all(values):
            raise ValueError('The selected USB connection is not a supported classroom console.')
        identity = [str(target), info.st_rdev, parent.stat().st_ino, *values]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    raise ValueError('The USB console identity is unavailable. Reconnect it and choose Install again.')


def active_work():
    with LOCK:
        if JOB is not None and JOB['process'].poll() is None:
            return True
        # A receiver restart must not make a still-running USB writer invisible
        # to either a second install request or the safe-shutdown control.
        for path in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                args = path.read_bytes().split(b'\0')
                if (str(WORKER).encode() in args and
                        any(arg.startswith((str(STATE)+'/').encode()) and arg.endswith(b'.request.json') for arg in args)):
                    return True
            except OSError:
                continue
        return False


def _refresh():
    global PROBE
    if JOB is None:
        return {'phase': 'idle', 'busy': False, 'message': 'Plug in your Tab5 with its SD card and a USB data cable.'}
    value = {'phase': JOB['kind'], 'busy': JOB['process'].poll() is None,
             'message': 'Checking the USB console…' if JOB['kind'] == 'probe' else 'Installing device software…'}
    try:
        raw = JOB['result'].read_bytes()
        if len(raw) <= 32768:
            report = json.loads(raw)
            if isinstance(report, dict):
                value.update({k: report[k] for k in ('phase', 'message', 'percent', 'firmware', 'version', 'checksumVerified', 'bootReady', 'noFlashNeeded') if k in report})
                # Keep the live identity private, bound to this server-created job.
                if not value['busy'] and JOB['kind'] == 'probe' and report.get('phase') == 'ready':
                    identity = report.get('identitySha256')
                    if (isinstance(identity, str) and re.fullmatch('[0-9a-f]{64}', identity)
                            and report.get('firmware') in ('missing', 'current', 'other')):
                        if PROBE is None or PROBE['job'] != JOB['id']:
                            PROBE = {'job': JOB['id'], 'id': secrets.token_urlsafe(24),
                                     'port': JOB['port'], 'identity': identity,
                                     'firmware': report.get('firmware'), 'expires': time.monotonic()+600}
                        if PROBE['expires'] > time.monotonic():
                            value['probeId'] = PROBE['id']
                            value['port'] = PROBE['port']
    except (OSError, ValueError):
        pass
    if not value['busy'] and value['phase'] in ('probe', 'install', 'writing', 'checking', 'booting'):
        value.update(phase='failed', message='The device check stopped. Reconnect the USB cable and check again.')
    if not value['busy'] and JOB['process'].returncode != 0:
        value.update(phase='failed')
        value.pop('probeId', None)
    return value


def status():
    with LOCK:
        value = _refresh()
        if not value['busy'] and active_work():
            value.update(phase='install', busy=True, message='A USB operation is still running. Keep the cable connected; reopen this panel shortly.')
            value.pop('probeId', None)
        return {**value, 'available': package_ready(), 'ports': ports(), 'packageVersion': PACKAGE_VERSION}


def control(action, body):
    global JOB, PROBE
    with LOCK:
        _refresh()
        if active_work():
            raise ValueError('A device check or install is already running. Leave its USB cable connected.')
        if not package_ready():
            raise ValueError('The checked device software or USB tools are missing. Ask your instructor to inspect this installation.')
        if not isinstance(body, dict):
            raise ValueError('Choose a connected classroom Tab5.')
        connected = ports()
        if action == 'probe':
            if set(body) != {'port'} or not isinstance(body['port'], str) or body['port'] not in {p['port'] for p in connected}:
                raise ValueError('Select one of the connected USB consoles, then check it again.')
            port = body['port']
            PROBE = None
        elif action == 'install':
            if set(body) not in (set(), {'port'}):
                raise ValueError('Install accepts only a connected classroom Tab5 port.')
            if 'port' in body:
                if not isinstance(body['port'], str) or body['port'] not in {p['port'] for p in connected}:
                    raise ValueError('That USB console is no longer connected. Choose a connected Tab5.')
                port = body['port']
            elif len(connected) != 1:
                return {**status(), 'phase': 'selection-needed' if connected else 'not-connected',
                        'message': ('Choose which connected Tab5 to install.' if connected else
                                    'Connect your Tab5 with its SD card, then choose Install device software.'),
                        'ports': connected}
            else:
                port = connected[0]['port']
            # Probe and write share one reserved connection in the worker. No
            # status poll, connection event or saved proof starts a later write.
            PROBE = None
        else:
            raise ValueError('Unknown device control.')
        selected_identity = port_identity(port)
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        job_id = secrets.token_hex(12)
        request_path, result_path = STATE/(job_id+'.request.json'), STATE/(job_id+'.json')
        issued = time.time()
        request = {'action': action, 'port': port, 'portIdentity': selected_identity, 'package': str(PACKAGE),
                   'manifestSha256': MANIFEST_SHA256, 'identitySha256': None, 'result': str(result_path),
                   'operationId': job_id, 'requestToken': secrets.token_hex(24),
                   'authorizedAt': issued, 'expiresAt': issued+600}
        request_path.write_text(json.dumps(request))
        request_path.chmod(0o600)
        process = subprocess.Popen([str(INHIBITOR), '--what=sleep:idle:shutdown:handle-lid-switch', '--mode=block',
                                   '--who=Game Workshop', '--why=USB console setup in progress',
                                   str(PYTHON), str(WORKER), str(request_path)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        JOB = {'id': job_id, 'kind': action, 'port': port, 'process': process, 'result': result_path}
        return status()
