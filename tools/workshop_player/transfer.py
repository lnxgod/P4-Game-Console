"""USB content worker for a provisioned Workshop or its instructor Mac.

The manager sends this fixed program in a pinned connection. No raw flash,
port path, Python module path or arbitrary file name comes from the browser.
"""
import base64
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import termios


def load_tools(local):
    if local:
        root = Path(__file__).resolve().parents[2]
        sys.path[:0] = [str(root/'native/station'),str(root/'root/usr/local/lib/codex-tools')]
    else:
        sys.path.insert(0,'/usr/local/lib/codex-tools')
    import device_send_worker
    import weekend_install_transfer
    if local:
        device_send_worker.TRANSPORT = root/'root/usr/share/codex-desktop/repo-support/files/scripts/p4-transfer.py'


def ports(device):
    import core2_flash
    import device_send
    result = {}
    if sys.platform == 'darwin':
        from serial.tools.list_ports import comports
        ids = {(int(v,16),int(p,16)) for v,p in core2_flash.BRIDGES} if device == 'core2-faces' else {(0x303a,0x1001)}
        for port in comports():
            if (port.vid,port.pid) not in ids or not re.fullmatch(r'/dev/cu\.[\w.-]{1,96}',port.device):
                continue
            try:
                info = os.lstat(port.device)
            except OSError:
                continue
            if not stat.S_ISCHR(info.st_mode):
                continue
            fields = [port.device,port.vid,port.pid,port.location,port.serial_number,info.st_ino,info.st_rdev,info.st_birthtime]
            result[hashlib.sha256(json.dumps(fields).encode()).hexdigest()] = port.device
    elif device == 'core2-faces':
        result = {p['portIdentity']:p['port'] for p in core2_flash.ports()}
    else:
        for path in Path('/dev').glob('ttyACM[0-9]*'):
            try:
                result[device_send.port_identity(str(path))] = str(path)
            except (OSError,ValueError):
                continue
    return result


def mac_connection(path):
    import serial

    class ContentPort(serial.Serial):
        # Never reset a console into a different boot mode.
        def _update_rts_state(self): pass
        def _update_dtr_state(self): pass

    def check_busy():
        names = [p for p in (path,path.replace('/cu.','/tty.')) if os.path.exists(p)]
        used = subprocess.run(['/usr/sbin/lsof','-nP','-t',*names],capture_output=True,timeout=5)
        if (used.returncode not in (0,1) or used.stderr or
                any(pid != str(os.getpid()).encode() for pid in used.stdout.split())):
            raise ValueError('USB port is in use')
    check_busy()
    board = ContentPort(path,baudrate=115200,exclusive=True,timeout=.25,write_timeout=2)
    try:
        fcntl.ioctl(board.fileno(),termios.TIOCEXCL)
        attrs = termios.tcgetattr(board.fileno())
        attrs[2] &= ~termios.HUPCL
        termios.tcsetattr(board.fileno(),termios.TCSANOW,attrs)
        check_busy()
        return closing(board)
    except BaseException:
        board.close()
        raise


def records(device, files):
    import core2_flash
    import core2_switcher_usb
    import device_send_worker
    from workshop_launcher import name_handheld_files
    def record(name, kind):
        data = base64.b64decode(files[name],validate=True)
        return dict(kind=kind,name=name.upper(),data=data,sha256=hashlib.sha256(data).hexdigest(),bytes=len(data))
    if device == 'core2-faces':
        if set(files) != {'core2-firmware.bin','game.json'}:
            raise ValueError()
        item = record('core2-firmware.bin','core2')
        info = json.loads(base64.b64decode(files['game.json'],validate=True))
        app = core2_flash.regions(item['data'])[-1][1]
        core2_switcher_usb.manifest_for(app,info['id'],info['title'])
        item['switcherGame'] = info
        return [item]
    if device != 'tab5':
        raise ValueError()
    result = [record(k,k[-3:].lower()) for k in sorted(files,reverse=True)]
    name_handheld_files(result)
    device_send_worker.validate_records(result)
    return result


def install(device, port, files):
    import weekend_install_transfer as usb
    import core2_flash
    items = records(device,files)
    path = ports(device).get(port)
    def guard():
        if not path or ports(device).get(port) != path:
            raise ValueError('USB device changed')
    guard()
    # No previous ownership receipt is assumed. A foreign slot must stay intact.
    def known(*_args): return False
    def emit(*_args): pass
    connection = mac_connection if sys.platform == 'darwin' else usb.connection
    with connection(path) as board:
        guard()
        if device == 'core2-faces':
            expected = hashlib.sha256(core2_flash.regions(items[0]['data'])[-1][1]).hexdigest()
            digest, wrote = usb.install_core2(board,items[0],known,emit,guard)
        else:
            expected = items[-1]['sha256']
            digest, wrote = usb.install_p4(board,items,known,emit,guard)
    if expected != digest:
        raise ValueError('Checksum mismatch')
    return {'verified':digest,'written':wrote}


def main():
    station, device, action = sys.argv[1:]
    local = station == 'local'
    if not local:
        state = json.loads(Path('/run/gamechangers-station/status.json').read_bytes())
        if state.get('state') != 'approved' or state.get('stationId') != station:
            raise ValueError()
    if device not in ('core2-faces','tab5'):
        raise ValueError()
    load_tools(local)
    # Confirm the serial stack and transfer module load before offering a port.
    import serial
    if not hasattr(serial,'Serial'):
        raise ValueError()
    if device == 'tab5':
        import device_send_worker
        device_send_worker.transport()
    if action == 'scan':
        return {'ports':[{'id':key,'name':Path(path).name} for key,path in ports(device).items()]}
    if action != 'install':
        raise ValueError()
    args = json.loads(sys.stdin.buffer.read(13_000_001))
    return install(device,args['port'],args['files'])


if __name__ == '__main__':
    try:
        print(json.dumps(main()))
    except (KeyError,ValueError,OSError) as exc:
        text = str(exc).lower()
        # Do not echo arbitrary device responses, filenames or exceptions.
        code = ('occupied' if 'occupies' in text else 'full' if 'library is full' in text else
                'busy' if 'in use' in text or 'reserve' in text else 'changed' if 'device changed' in text else 'failed')
        print(json.dumps({'failure':code}))
