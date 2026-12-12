#!/usr/bin/env python3
"""Identify a Core2 and send a checked game using its installed flash layout."""
from contextlib import redirect_stderr, redirect_stdout, suppress
import hashlib
import io
import json
from pathlib import Path
import signal
import struct
import sys

import core2_flash
from core2_board import BoardBus, check_chip, confirm_board
import core2_switcher_usb
import device_send
from device_setup_worker import fresh_request, open_exclusive_port, take_request

require = device_send.require


def staged(request):
    require(request.get('action') == 'send', 'Choose Test game on device in Game Workshop.')
    folder = device_send.STATE/request['operationId']
    require(Path(request['folder']) == folder and not folder.is_symlink(), 'The saved game transfer changed.')
    files = request.get('files')
    require(isinstance(files,list) and len(files)==1 and isinstance(files[0],dict)
            and files[0].get('name') == core2_flash.NAME and files[0].get('kind') == 'core2',
            'Only the checked Core2 game can be flashed.')
    data = device_send.read_bounded(folder/core2_flash.NAME,core2_flash.LIMIT)
    sha = hashlib.sha256(data).hexdigest()
    require(len(data) == files[0].get('bytes') and sha == files[0].get('sha256'),
            'Your game changed after the check. Check the game again.')
    return sha,core2_flash.regions(data)


def switcher_table(table):
    require(len(table) == 4096, 'The Core2 partition table could not be read. Reconnect and try again.')
    # Either known partition identifies the switcher, including a table left
    # partially written during provisioning. Other devices can also call a
    # factory app "launcher", so check that app's subtype, offset and size.
    for i in range(0, len(table), 32):
        kind, sub, offset, size, label = struct.unpack_from('<BBII16s', table, i+2)
        label = label.rstrip(b'\0')
        known_launcher = (label, kind, sub, offset) == (b'launcher', 0, 0, 0x10000)
        if label == b'c2library' or (known_launcher and size in (0x210000, 0x300000)):
            return True
    return False


def operate(request, emit, esptool, serial):
    fresh_request(request)
    require(esptool.__version__ == '4.12.0','The installed Workshop flash tools need attention.')
    sha, regions = staged(request)
    port = request['port']
    def same_port():
        require(core2_flash.port_identity(port) == request.get('portIdentity'),
                'Your USB device changed. Pick the connected little handheld again.')
    same_port()
    emit(phase='checking', percent=5, message='Looking for your little Core2…')
    with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        connection = open_exclusive_port(port, serial)
        esp = None
        try:
            same_port()
            esp = esptool.detect_chip(connection,connect_mode='default_reset')
            require(esp._port is connection,'The USB connection changed before its check.')
            mac = check_chip(esp)
            esp = esp.run_stub()  # Espressif's pinned RAM stub. Flash remains untouched during detection.
            require(esp._port is connection and check_chip(esp) == mac, 'The connected little handheld changed.')
            with BoardBus(esp).connected() as bus:
                confirm_board(bus)
            same_port()
            fresh_request(request)
            esp.flash_set_parameters(0x1000000)
            esp.change_baud(460800)
            table = esp.read_flash(0x8000, 4096)
            require(esp.flash_md5sum(0x8000, len(table)) == hashlib.md5(table).hexdigest(),
                    'The Core2 partition table did not read back correctly. Reconnect and try again.')
            if switcher_table(table):
                item = request['files'][0].get('switcherGame')
                require(isinstance(item, dict),
                        'This Core2 has a game library. Run the game check again with the updated Workshop, '
                        'then choose Install game on Core2. You can also add a .c2game with the USB loader.')
                app = regions[-1][1]
                manifest = core2_switcher_usb.manifest_for(app, item.get('id'), item.get('title'))
                same_port()
                esp.hard_reset()
                esp = None
                connection.baudrate = 460800
                connection.timeout = .2
                connection.write_timeout = 5
                connection.reset_input_buffer()
                fresh_request(request)
                emit(phase='writing', percent=20, message='Adding your game to the Core2 library. Keep the cable connected.')
                core2_switcher_usb.upload(connection, manifest, app)
                same_port()
                emit(phase='complete',percent=100,checksumVerified=True,sha256=manifest['sha256'],game=manifest['title'],
                     message='Your game is saved and checked. Pick it in the Core2 Games menu and press A.')
                return
            # A 4 KiB packet never crosses into neighboring NVS/PHY sectors.
            esp.FLASH_WRITE_SIZE = 4096
            total = sum(len(data) for _,data in regions)
            written = 0
            for offset, data in regions:
                same_port()
                if esp.flash_md5sum(offset,len(data)) != hashlib.md5(data).hexdigest():
                    emit(phase='writing', percent=15+int(written*62/total), message='Putting your game on the Core2. Keep the cable plugged in.')
                    # Recheck authorization immediately before the first sector erase.
                    if not written:
                        fresh_request(request)
                    esp.flash_begin(len(data),offset)
                    for start in range(0,len(data),4096):
                        block=data[start:start+4096]
                        esp.flash_block(block.ljust(4096,b'\xff'),start//4096)
                    esp.flash_finish(reboot=False)
                written += len(data)
            emit(phase='checking', percent=85, message='Reading your game back from the handheld…')
            for offset,data in regions:
                require(esp.read_flash(offset,len(data)) == data,
                        'The game did not read back correctly. Keep the cable plugged in and try Test game on device again.')
            same_port()
            require(bytes(esp.read_mac()) == mac, 'Your USB device changed during the transfer.')
            esp.hard_reset()
            esp = None
            emit(phase='complete',percent=100,checksumVerified=True,sha256=sha,game=core2_flash.NAME,
                 message='Your game is on the Core2 and checked. Try it with the gamepad!')
        finally:
            if esp is not None and esp._port is connection:
                # Return to the installed firmware even when identification declines.
                with suppress(Exception): esp.hard_reset()
            connection.close()


def main():
    request = take_request(sys.argv[1])
    result = device_send.STATE/(request['operationId']+'.json')
    require(Path(request['result']) == result, 'The Core2 transfer report changed.')
    def emit(**fields):
        temp = result.with_suffix('.tmp')
        temp.write_text(json.dumps(fields))
        temp.chmod(0o600)
        temp.replace(result)
    def timeout(*_):
        raise TimeoutError('The handheld did not finish in time. Check its cable and try again.')
    signal.signal(signal.SIGALRM,timeout)
    signal.alarm(540)
    try:
        import esptool
        import serial
        operate(request,emit,esptool,serial)
    except (ValueError,TimeoutError) as error:
        emit(phase='failed',message=str(error)[:400]); return 1
    except Exception:
        emit(phase='failed',message='The USB connection stopped. Check the little handheld and its cable, then try again.'); return 1
    finally:
        signal.alarm(0)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
