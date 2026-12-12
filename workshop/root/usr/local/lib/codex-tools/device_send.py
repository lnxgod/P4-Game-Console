"""One explicit request sends the current checked cartridge to one native USB unit."""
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

import device_setup
from workshop_launcher import name_handheld_files

STATE = Path('/config/.codex/workshop-device-send')
WORKER = Path(__file__).with_name('device_send_worker.py')
CORE2_WORKER = Path(__file__).with_name('core2_flash_worker.py')
PYTHON = device_setup.PYTHON
LOCK = threading.RLock()
JOB = None


def require(ok, message):
    if not ok:
        raise ValueError(message)


def port_identity(port):
    """Bind the selected current USB enumeration, including disconnect/reconnect."""
    require(isinstance(port, str) and re.fullmatch(r'/dev/ttyACM[0-9]+', port),
            'Choose a connected native USB console.')
    tty = Path('/sys/class/tty') / Path(port).name
    target = tty.resolve(strict=True)
    info = Path(port).stat()
    require(stat.S_ISCHR(info.st_mode), 'The selected USB console is no longer connected.')
    for parent in (target, *target.parents):
        try:
            values = [(parent/name).read_text().strip() for name in
                      ('idVendor', 'idProduct', 'serial', 'busnum', 'devnum')]
        except OSError:
            continue
        require(values[:2] == ['303a', '1001'] and all(values),
                'This USB connection does not identify the supported classroom console.')
        identity = [str(target), info.st_rdev, parent.stat().st_ino, *values]
        return hashlib.sha256(json.dumps(identity).encode()).hexdigest()
    raise ValueError('The USB console identity is unavailable. Reconnect it and choose Send my game again.')


def read_bounded(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit,
                'The checked game file is missing or too large. Run its checks again.')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            data = source.read(limit + 1)
        require(len(data) == info.st_size, 'The game changed while preparing its transfer. Run its checks again.')
        return data
    finally:
        os.close(fd)


def checked_artifacts(progress):
    """Do not accept a caller path or a stale/changed build as the selected game."""
    state = progress.status()
    require(state.get('targetDevice') != 'core2-faces' and state.get('gameDevice') != 'core2-faces',
            'This game is for the little Core2. The Tab5 cartridge sender works with big-screen games.')
    progress._require_requested_version(state)
    require(state.get('testsCurrent') is True, 'Build and check your current game before sending it.')
    build = state.get('build') or {}
    digest = build.get('sourceHash')
    require(isinstance(digest, str) and re.fullmatch('[0-9a-f]{64}', digest), 'The checked game record is incomplete.')
    game = progress.game_dir(state)
    if state.get('weekendEvent'):
        from weekend_native_game import require_authored
        require_authored(game, state)
    project = progress.project.resolve(strict=True)
    expected = progress.project/'build-host'/('mission-'+game.name)/(game.name+'.P4G')
    snapshot = progress.directory/'mission-builds'/digest
    require(build.get('cartridge') == str(expected) and build.get('snapshot') == str(snapshot),
            'The saved cartridge does not match this game. Run its checks again.')
    records = []
    for extension, maximum in (('.P4R', 8*1024*1024), ('.P4G', 512*1024)):
        source = expected.with_suffix(extension)
        archived = snapshot/source.name
        if extension == '.P4R' and not source.exists() and not archived.exists():
            continue
        if extension == '.P4R':
            require(archived.is_file(), 'This game has an unchecked resource file. Ask your helper to check and save its matching resource before sending.')
        require(source.resolve(strict=True).is_relative_to(project),
                'A game file points outside its saved project. Run its checks again.')
        data = read_bounded(source, maximum)
        if extension == '.P4G' and 'cartridgeSha256' in build:
            checked_digest = build['cartridgeSha256']
            require(isinstance(checked_digest, str) and re.fullmatch('[0-9a-f]{64}', checked_digest)
                    and hashlib.sha256(data).hexdigest() == checked_digest,
                    'The cartridge changed since its checks. Run workshop-mission check again.')
        else:
            # R25 saved games did not record package digests. Their checked
            # snapshot is the only reliable proof of those exact package bytes.
            require(archived.resolve(strict=True).is_relative_to(progress.directory.resolve(strict=True)),
                    'The saved game copy points outside its private project.')
            require(data == read_bounded(archived, maximum),
                    'The cartridge changed since its checks. Run workshop-mission check again.')
        records.append({'name': source.name.upper(), 'kind': extension[1:].lower(), 'data': data,
                        'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    name_handheld_files(records)
    # Selection or source edits during file reads must not silently send another version.
    current = progress.read()
    progress.assert_current()
    require(current.get('revision') == state.get('revision') and progress.source_hash(current) == digest,
            'The selected game changed. Finish its checks and choose Send my game again.')
    return state, records


def active_work():
    with LOCK:
        if JOB is not None and JOB['process'].poll() is None:
            return True
        for path in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                args = path.read_bytes().split(b'\0')
                if any(str(worker).encode() in args for worker in (WORKER, CORE2_WORKER, WORKER.with_name('weekend_install.py'))) and any(
                        arg.startswith((str(STATE)+'/').encode()) and arg.endswith(b'.request.json') for arg in args):
                    return True
            except OSError:
                continue
        return False


def status():
    with LOCK:
        if JOB is None:
            busy = active_work()
            return {'phase': 'sending' if busy else 'idle', 'busy': busy,
                    'message': 'A game transfer is still running. Keep its cable connected.' if busy else
                    'Your checked game is ready to send when you ask.'}
        value = {'operation': 'send', 'operationId': JOB['id'], 'phase': 'sending',
                 'busy': JOB['process'].poll() is None, 'message': 'Sending your checked game. Keep its USB cable connected…'}
        value.update({k: JOB[k] for k in ('targetDevice','sourceHash','portIdentity') if k in JOB})
        try:
            raw = JOB['result'].read_bytes()
            if len(raw) <= 32768:
                report = json.loads(raw)
                if isinstance(report, dict):
                    value.update({key: report[key] for key in
                                  ('phase', 'message', 'percent', 'checksumVerified', 'game', 'sha256') if key in report})
        except (OSError, ValueError):
            pass
        if not value['busy'] and value['phase'] != 'failed' and (JOB['process'].returncode != 0 or value['phase'] != 'complete'):
            check = 'the Core2 and its USB cable' if JOB.get('targetDevice') == 'core2-faces' else 'the USB cable and SD card'
            value.update(phase='failed', message=f'The game transfer stopped. Check {check}, then choose Test game on device again.')
        return value


def transfer_tools(target):
    if target == 'core2-faces':
        import core2_flash
        return core2_flash.ports, core2_flash.port_identity, core2_flash.checked_artifacts, CORE2_WORKER
    require(target in (None, 'tab5'), 'Choose the handheld for this game first.')
    return device_setup.ports, port_identity, checked_artifacts, WORKER


def test_ports(progress):
    from core2_mission import target_device
    state = progress.read()
    target = target_device(state)
    ports, identify, _, _ = transfer_tools(target)
    choices = []
    for item in ports():
        try:
            choices.append({**item, 'identity': identify(item['port'])})
        except (OSError, ValueError):
            continue  # A USB device may disappear during enumeration.
    return {'targetDevice': target, 'ports': choices, 'send': status(),
            'setupBusy': device_setup.active_work()}


def control(body, progress):
    global JOB
    with LOCK:
        bound = {'port', 'portIdentity', 'targetDevice', 'sourceHash', 'revision'}
        require(isinstance(body, dict) and set(body) in (set(), {'port'}, bound),
                'Choose a connected USB port for this checked game.')
        ui_request = set(body) == bound
        require(not active_work() and not device_setup.active_work(), 'A USB operation is already running. Leave its cable connected.')
        from core2_mission import target_device
        saved = progress.status()
        target = saved.get('targetDevice') or target_device(saved)
        ports, identify, artifacts, worker = transfer_tools(target)
        if ui_request:
            require(body['targetDevice'] == target and isinstance(body['sourceHash'], str)
                    and re.fullmatch('[a-f0-9]{64}', body['sourceHash'])
                    and type(body['revision']) is int and body['revision'] == saved.get('revision')
                    and body['sourceHash'] == (saved.get('build') or {}).get('sourceHash'),
                    'Your game changed. Open it and choose Test game on device again.')
        connected = ports()
        if 'port' in body:
            require(isinstance(body['port'], str) and body['port'] in {item['port'] for item in connected},
                    'That handheld is no longer connected. Choose its USB port again.')
            port = body['port']
        elif len(connected) == 1:
            port = connected[0]['port']
        else:
            return {'operation': 'send', 'busy': False, 'phase': 'selection-needed' if connected else 'not-connected',
                    'ports': connected, 'message': 'Choose which connected console gets your game.' if connected else
                    'Connect your handheld with its USB data cable, then choose Test game on device.'}
        identity = identify(port)
        if ui_request:
            require(body['portIdentity'] == identity, 'The USB device changed. Choose its port again.')
        with progress.build_lock():
            state, records = artifacts(progress)
            require((state.get('targetDevice') or target_device(state)) == target,
                    'The selected game changed. Choose Test game on device again.')
            if ui_request:
                require(state.get('revision') == body['revision'] and state['build']['sourceHash'] == body['sourceHash'],
                        'The checked game changed. Choose Test game on device again.')
        STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
        require(not STATE.is_symlink() and STATE.stat().st_uid == os.getuid()
                and not STATE.stat().st_mode & 0o077, 'The private USB transfer folder needs instructor attention.')
        job_id = secrets.token_hex(12)
        folder = STATE/job_id
        folder.mkdir(mode=0o700)
        files = []
        for record in records:
            (folder/record['name']).write_bytes(record['data'])
            (folder/record['name']).chmod(0o600)
            files.append({key: record[key] for key in ('name', 'kind', 'sha256', 'bytes')})
            if target == 'core2-faces' and 'switcherGame' in record:
                files[-1]['switcherGame'] = record['switcherGame']
        request_path, result_path = STATE/(job_id+'.request.json'), STATE/(job_id+'.json')
        issued = time.time()
        request = {'action': 'send', 'targetDevice': target, 'port': port, 'portIdentity': identity, 'files': files,
                   'folder': str(folder), 'result': str(result_path), 'sourceHash': state['build']['sourceHash'],
                   'operationId': job_id, 'requestToken': secrets.token_hex(24), 'authorizedAt': issued, 'expiresAt': issued+600}
        request_path.write_text(json.dumps(request))
        request_path.chmod(0o600)
        process = subprocess.Popen([str(device_setup.INHIBITOR), '--what=sleep:idle:shutdown:handle-lid-switch', '--mode=block',
                                    '--who=Game Workshop', '--why=Sending a checked game',
                                    str(PYTHON), str(worker), str(request_path)],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   start_new_session=True)
        JOB = {'id': job_id, 'process': process, 'result': result_path, 'targetDevice': target,
               'sourceHash': request['sourceHash'], 'portIdentity': identity}
        return status()
