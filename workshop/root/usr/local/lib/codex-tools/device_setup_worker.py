#!/usr/bin/env python3
"""Pinned Tab5 ROM-loader operations. Never invoked for an automatic background probe."""
import contextlib
import binascii
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import signal
import stat
import struct
import sys
import termios
import time

LAYOUT = {0x2000: ('bootloader/bootloader.bin', 0x6000),
          0x8000: ('partition_table/partition-table.bin', 0x1000),
          0x10000: ('ota_data_initial.bin', 0x2000),
          0x20000: ('p4_console_os.bin', 0x7f0000)}
LEGACY_MANIFEST = 'e492edad93eb53bf93840ed5fb6ff56c2907576c952fa9a00c1152630b21179b'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def port_identity(port):
    from device_setup import port_identity as selected_identity
    return selected_identity(port)


def fresh_request(request):
    """A server-issued one-use operation has a bounded authorization window."""
    now = time.time()
    issued, expires = request.get('authorizedAt'), request.get('expiresAt')
    require(isinstance(request.get('operationId'), str) and re.fullmatch('[0-9a-f]{24}', request['operationId'])
            and isinstance(request.get('requestToken'), str) and re.fullmatch('[0-9a-f]{48}', request['requestToken'])
            and type(issued) in (int, float) and type(expires) in (int, float)
            and 0 < expires-issued <= 600 and issued <= now+5 and now < expires,
            'This install request expired. Choose Install device software again.')


def take_request(path):
    """Consume the private request before opening USB; never replay a job."""
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
                and info.st_size <= 32768, 'The device operation request is not private or valid.')
        with os.fdopen(fd, 'rb', closefd=False) as source:
            request = json.loads(source.read(32769))
        fresh_request(request)
        require(path.name == request['operationId']+'.request.json', 'The device operation identity changed.')
        claim = os.open(path.with_suffix('.used'), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(claim)
        path.unlink()
        return request
    finally:
        os.close(fd)


def firmware_member(digest, name):
    return name if digest == LEGACY_MANIFEST else 'firmware/' + name


def load_package(root, digest):
    root = Path(root)
    raw = (root/'manifest.json').read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, 'The included software manifest changed. Installation is blocked.')
    manifest = json.loads(raw)
    # Existing signed station packages also distribute this worker to 0.59
    # managers. Only their exact historical pin can use the legacy layout.
    legacy = digest == LEGACY_MANIFEST
    require(manifest.get('schema') == 1 and manifest.get('board') == 'm5stack-tab5',
            'This software does not match the supported Tab5 hardware.')
    if legacy:
        require(manifest['version'] == '0.59' and manifest['revisionMajor'] == 1
                and manifest['flashBytes'] == 16777216, 'Invalid legacy firmware.')
        records = {row['path']: row for row in manifest['files']}
        require({row['offset'] for row in records.values()} == set(LAYOUT), 'Unexpected firmware regions.')
    else:
        require(manifest.get('format') == 'p4-tab5-release-v1' and manifest.get('target') == 'esp32p4-tab5'
                and manifest.get('features', {}).get('kids_mode') is True
                and manifest.get('export_verification', {}).get('kids_mode') is True,
                'The classroom installer requires verified Tab5 Kids Mode firmware.')
        records = manifest['files']
    images = {}
    for offset, (name, limit) in LAYOUT.items():
        relative = firmware_member(digest, name)
        record = records.get(relative)
        require(isinstance(record, dict) and (not legacy or record['offset'] == offset),
                'The classroom firmware is incomplete.')
        path = root / relative
        require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(root.resolve()), 'Firmware file is missing.')
        data = path.read_bytes()
        require(0 < len(data) <= limit and len(data) == record['bytes']
                and hashlib.sha256(data).hexdigest() == record['sha256'], 'Firmware checksum changed. Installation is blocked.')
        if offset in (0x2000, 0x20000):
            require(len(data) > 24 and data[0] == 0xe9 and struct.unpack_from('<H', data, 12)[0] == 18
                    and struct.unpack_from('<HH', data, 15) == (100, 199), 'Firmware silicon revision does not match.')
        images[offset] = data
    return manifest, images


def live_identity(esp, expected=None):
    require(esp.CHIP_NAME == 'ESP32-P4', 'That USB device is not an ESP32-P4. No software was written.')
    require(not esp.secure_download_mode and not esp.get_secure_boot_enabled()
            and not esp.get_flash_encryption_enabled(), 'This device has protected flash. Ask your instructor for its provisioning tool.')
    major, minor = esp.get_major_chip_version(), esp.get_minor_chip_version()
    require(major == 1 and 0 <= minor <= 99, 'This software requires a Tab5 with ESP32-P4 revision 1.x.')
    require((esp.flash_id() >> 16) == 0x18, 'This software requires a Tab5 with 16 MiB flash.')
    identity = hashlib.sha256(bytes(esp.read_mac()).hex().encode('ascii')).hexdigest()
    require(expected is None or identity == expected, 'The connected device changed after its check. Nothing was written.')
    return identity


def firmware_state(esp, images):
    # Only these small boot headers are read. This is not a firmware backup and
    # does not claim that disconnected, protected or unresponsive flash is empty.
    boot = esp.read_flash(0x2000, 24)
    app = esp.read_flash(0x20000, 24)
    if boot == bytes([255])*24 and app == bytes([255])*24:
        return 'missing'
    ota = esp.read_flash(0x10000, 8192)
    if ota != bytes([255])*8192:
        sequences = []
        if len(ota) == 8192:
            for pos in (0, 4096):
                seq, state, crc = struct.unpack_from('<I20xII', ota, pos)
                if seq not in (0, 0xffffffff) and state not in (3, 4) and crc == binascii.crc32(ota[pos:pos+4], 0xffffffff):
                    sequences.append(seq)
        if not sequences or (max(sequences)-1) % 2 != 0:
            return 'other'
    if all(esp.flash_md5sum(offset, len(images[offset])) == hashlib.md5(images[offset]).hexdigest()
           for offset in (0x2000, 0x8000, 0x20000)):
        return 'current'
    return 'other'


def port_unused(path):
    """Refuse to interrupt a browser mapping, game upload or serial monitor."""
    target = Path(path).resolve()
    require(target.is_char_device() and re.fullmatch(r'tty(?:ACM|USB)\d+', target.name), 'Choose a connected native USB console.')
    for process in Path('/proc').glob('[0-9]*'):
        if process.name == str(os.getpid()):
            continue
        try:
            for descriptor in (process/'fd').iterdir():
                try:
                    if descriptor.resolve() == target:
                        raise ValueError('This USB port is in use. Disconnect its browser mapping or serial monitor, then check again.')
                except OSError:
                    pass
        except (OSError, PermissionError):
            continue


def open_exclusive_port(path, serial, *, content_only=False):
    """Reserve the actual tty before esptool can reset or write the device.

    pyserial exclusive=True uses advisory flock; Chromium need not honor that.
    TIOCEXCL rejects later non-privileged opens in the kernel. Recheck existing
    owners after acquiring it to catch an open between the first scan and ioctl.
    Never continue a device operation if the kernel cannot enforce exclusion.
    """
    exclusive = getattr(termios, 'TIOCEXCL', None)
    require(exclusive is not None, 'This laptop cannot reserve the USB console safely. Ask your instructor to check its USB tools.')
    port_unused(path)
    port_type = serial.Serial
    if content_only:
        # On the Tab5 native CDC port, either modem-line ioctl can reboot the
        # running console. Keep pyserial's raw data settings and timeouts, but
        # inherit both lines exactly as the kernel found them on this open.
        class ContentPort(serial.Serial):
            def _update_dtr_state(self):
                pass

            def _update_rts_state(self):
                pass

        port_type = ContentPort
    connection = port_type(port=None, baudrate=115200, timeout=.25, exclusive=True)
    if not content_only:
        connection.dtr = connection.rts = False
    connection.port = path
    try:
        connection.open()
        try:
            fcntl.ioctl(connection.fileno(), exclusive)
        except OSError:
            raise ValueError('The laptop could not reserve this USB port. Close other device tools and check again; nothing was written.') from None
        if content_only:
            # Keep the console running when the last content/debug handle closes.
            attributes = termios.tcgetattr(connection.fileno())
            if attributes[2] & termios.HUPCL:
                attributes[2] &= ~termios.HUPCL
                termios.tcsetattr(connection.fileno(), termios.TCSANOW, attributes)
        port_unused(path)
        return connection
    except BaseException:
        connection.close()
        raise


def boot_check(path, serial, duration=35):
    text = bytearray()
    deadline = time.monotonic()+duration
    while time.monotonic() < deadline:
        connection = serial.Serial(port=None, baudrate=115200, timeout=.25)
        connection.dtr = connection.rts = False
        connection.port = path
        try:
            connection.open()
            while time.monotonic() < deadline and len(text) < 1024*1024:
                text.extend(connection.read(4096))
                if any(marker in text for marker in (b'Guru Meditation', b'panic_abort', b'FATAL_HOLD', b'P4_CONSOLE_OS HALT')):
                    return False
                if b'P4_CONSOLE_OS READY board=m5stack-tab5' in text and b'OTA_BOOT_VALID result=ESP_OK' in text:
                    return True
        except (serial.SerialException, OSError):
            time.sleep(.25)
        finally:
            connection.close()
    return False


def operate(request, emit, esptool, serial):
    fresh_request(request)
    require(esptool.__version__ == '4.12.0', 'The pinned USB installer tools are missing.')
    require(request['action'] in ('probe', 'install'), 'Unknown device operation.')
    manifest, images = load_package(request['package'], request['manifestSha256'])
    require(port_identity(request['port']) == request.get('portIdentity'),
            'The selected USB console changed. Choose Install again for the connected console.')
    emit(phase='checking', percent=5, message='Checking the connected device and included software…')
    esp = None
    connection = None
    # esptool prints the raw hardware MAC; it must not enter logs or UI responses.
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            connection = open_exclusive_port(request['port'], serial)
            require(port_identity(request['port']) == request.get('portIdentity'),
                    'The selected USB console changed before setup. No software was written.')
            # Pinned esptool4.12 accepts an already-open pyserial object and
            # passes it through detection/stub loading without reopening tty.
            esp = esptool.detect_chip(connection, connect_mode='default_reset')
            require(esp._port is connection, 'The USB installer changed its connection. No software was written.')
            identity = live_identity(esp, request.get('identitySha256'))
            esp = esp.run_stub()
            require(esp._port is connection, 'The USB loader changed its connection. No software was written.')
            live_identity(esp, identity)
            esp.flash_set_parameters(16777216)
            state = firmware_state(esp, images)
            if request['action'] == 'probe':
                messages = {'missing': 'No software was found in the expected boot regions. Choose Install device software to set it up.',
                            'current': 'The included Console OS is already installed. Check your device screen and SD card; no reflash is needed.',
                            'other': 'Different software is installed. Install device software replaces it with the included Console OS.'}
                esp.watchdog_reset()
                emit(phase='ready', percent=100, firmware=state, version=manifest['version'],
                     identitySha256=identity, message=messages[state])
                return
            if state == 'current':
                esp.watchdog_reset()
                emit(phase='ready', percent=100, firmware='current', version=manifest['version'], noFlashNeeded=True,
                     message='The included Console OS is already installed. Your console is ready for games; no software was rewritten.')
                return
            fresh_request(request)
            live_identity(esp, identity)
            emit(phase='writing', percent=20, firmware=state, message='Installing Console OS. Keep the USB cable connected…')
            esp.change_baud(921600)
            # Immutable package inputs, one open loader connection, no erase-all,
            # no revision override, and only the four reviewed boot/app regions.
            command = ['--chip', 'esp32p4', '--port', request['port'], '--no-stub', '--baud', '921600',
                       '--after', 'no_reset_stub', 'write_flash', '--flash_mode', 'keep', '--flash_freq', 'keep', '--flash_size', 'keep']
            for offset, (name, _) in LAYOUT.items():
                path = Path(request['package']) / firmware_member(request['manifestSha256'], name)
                require(path.read_bytes() == images[offset], 'Software changed before writing.')
                command.extend([hex(offset), str(path)])
            esptool.main(command, esp=esp)
            emit(phase='checking', percent=80, message='Checking every installed software file…')
            for offset, data in images.items():
                require(esp.flash_md5sum(offset, len(data)) == hashlib.md5(data).hexdigest(),
                        'The device checksum did not match. Keep this device with your instructor for recovery.')
            live_identity(esp, identity)
            emit(phase='booting', percent=90, checksumVerified=True, message='Software verified. Waiting for the console to start…')
            esp.watchdog_reset()
            esp._port.close()
            esp = None
            connection = None
            boot_ready = boot_check(request['port'], serial)
            emit(phase='complete', percent=100, checksumVerified=True, bootReady=boot_ready, version=manifest['version'],
                 message=('Console OS is installed and its startup check passed. Your SD card games are preserved.' if boot_ready else
                          'Console OS was written and verified. We could not confirm startup; ask your instructor to check the device screen and SD card.'))
        finally:
            if esp is not None and esp._port is not connection:
                esp._port.close()
            if connection is not None:
                connection.close()


def main():
    request = take_request(sys.argv[1])
    result = Path(request['result'])
    latest = {}
    def emit(**fields):
        latest.update(fields)
        temp = result.with_suffix('.tmp')
        temp.write_text(json.dumps(latest))
        temp.chmod(0o600)
        temp.replace(result)
    def timeout(*_):
        raise TimeoutError('The USB operation took too long. Reconnect the console and check again.')
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(300)
    try:
        import esptool
        import serial
        operate(request, emit, esptool, serial)
    except ValueError as error:
        emit(phase='failed', message=str(error))
        return 1
    except Exception:
        emit(phase='failed', message='The USB connection did not finish. Check the data cable and power. Hold BOOT while tapping RESET only if your instructor asks, then check again.')
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == '__main__':
    sys.exit(main())
