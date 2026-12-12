import hashlib
import importlib.util
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
import struct
import tempfile
import unittest
from unittest.mock import patch
import sys
from zipfile import ZipFile


root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'core2_switcher_usb', root / 'root/usr/local/lib/codex-tools/core2_switcher_usb.py')
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)


def make_image(segment_bytes=1036):
    # Minimal ESP32 app descriptor and three USB blocks, including a partial tail.
    header = bytearray(24)
    header[0:2] = b'\xe9\x01'
    header[23] = 1
    segment = bytearray(segment_bytes)
    segment[:4] = bytes.fromhex('3254cdab')
    segment[16:23] = b'c2sw-v1'
    segment[48:67] = b'core2_switcher_game'
    checksum = 0xef
    for value in segment:
        checksum ^= value
    app = header + struct.pack('<II', 0x3f400020, len(segment)) + segment
    app.extend(bytes((-len(app) - 1) % 16))
    app.append(checksum)
    return bytes(app + hashlib.sha256(app).digest())


class Switcher:
    capacity = 5
    maximum = 0x1c0000
    def __init__(self, exists=False, confirm=True, fail_chunk=False):
        self.buffer = bytearray()
        self.replies = bytearray(b'bootloader output\r\n')
        self.exists = exists
        self.confirm = confirm
        self.fail_chunk = fail_chunk
        self.aborted = False
        self.saved = False

    def write(self, data):
        prefix, action, *args = data.decode().split()
        assert prefix == 'C2SW'
        if action == 'HELLO':
            reply = f'READY 1 {self.capacity} {self.maximum}'
        elif action == 'BEGIN':
            self.game_id, self.size, self.sha, self.title = args
            reply = 'OK EXISTS' if self.exists else 'OK BEGIN'
        elif action == 'DATA':
            offset = int(args[0])
            if offset != len(self.buffer) or self.fail_chunk:
                reply = 'ERROR offset'
            else:
                self.buffer.extend(bytes.fromhex(args[1]))
                reply = f'OK DATA {len(self.buffer)}'
        elif action == 'END':
            self.saved = (int(self.size) == len(self.buffer)
                          and hashlib.sha256(self.buffer).hexdigest() == self.sha)
            reply = 'OK SAVED' if self.saved else 'ERROR hash'
        elif action == 'LIST':
            if (self.saved or self.exists) and self.confirm:
                self.replies.extend(f'C2SW GAME {self.game_id} {self.sha} {self.title}\n'.encode())
            reply = 'OK LIST'
        elif action == 'ABORT':
            self.aborted = True
            reply = 'OK ABORT'
        else:
            raise AssertionError(action)
        self.replies.extend(f'C2SW {reply}\r\n'.encode())
        return len(data)

    def read_until(self, expected, size):
        # A slow serial stream can return only part of a line on each read.
        count = min(size, 9, self.replies.index(expected) + 1)
        value = bytes(self.replies[:count])
        del self.replies[:count]
        return value


class Core2USBTest(unittest.TestCase):
    def setUp(self):
        self.app = make_image()
        self.manifest = usb.manifest_for(self.app, 'star-scout', 'Star Scout')

    def test_old_large_package_only_runs_on_a_large_slot(self):
        app = make_image(usb.NEW_GAME_BYTES)
        manifest = usb.manifest_for(app, 'large', 'Old Large Game')
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            raw, kit = folder / 'app.bin', folder / 'old.c2game'
            raw.write_bytes(app)
            with self.assertRaisesRegex(ValueError, '12-game Core2 supports 1,114,112'):
                usb.pack_image(raw, 'large', 'Old Large Game', kit)
            with ZipFile(kit, 'w') as archive:
                archive.writestr('app.bin', app)
                archive.writestr('manifest.json', json.dumps(manifest))
            self.assertEqual(usb.read_package(kit), (manifest, app))
            board = Switcher()
            self.assertEqual(usb.hello(board), (5, 0x1c0000))
            board.capacity, board.maximum = 12, usb.NEW_GAME_BYTES
            with self.assertRaisesRegex(ValueError, '1,114,112'):
                usb.upload(board, manifest, app)
            self.assertEqual(board.buffer, b'')

    def test_commit_and_catalog_confirmation(self):
        board = Switcher()
        usb.upload(board, self.manifest, self.app)
        self.assertEqual(board.buffer, self.app)
        self.assertTrue(board.saved)

    def test_retry_checks_existing_content_without_writing(self):
        board = Switcher(exists=True)
        usb.upload(board, self.manifest, self.app)
        self.assertEqual(board.buffer, b'')

    def test_partial_failure_aborted_and_unconfirmed_not_success(self):
        board = Switcher(fail_chunk=True)
        with self.assertRaisesRegex(ValueError, 'offset'):
            usb.upload(board, self.manifest, self.app)
        self.assertTrue(board.aborted)
        self.assertFalse(board.saved)
        with self.assertRaisesRegex(ValueError, 'did not confirm'):
            usb.upload(Switcher(confirm=False), self.manifest, self.app)

    def test_checked_package_and_wrong_image_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / 'app.bin'
            kit = Path(tmp) / 'star.c2game'
            image.write_bytes(self.app)
            usb.pack_image(image, 'star-scout', 'Star Scout', kit)
            self.assertEqual(usb.read_package(kit), (self.manifest, self.app))
            with ZipFile(kit, 'w') as changed:
                changed.writestr('app.bin', self.app)
                changed.writestr('manifest.json', json.dumps({**self.manifest, 'sha256': '0' * 64}))
            with self.assertRaisesRegex(ValueError, 'manifest'):
                usb.read_package(kit)
        for off in (12, 32, 48, 80, 512, len(self.app) - 1):
            changed = bytearray(self.app)
            changed[off] ^= 1
            with self.assertRaises(ValueError):
                usb.check_image(changed)
        for title in ('', '  ---', 'Alias\nName', 'A' * 32, '🌟'):
            with self.assertRaises(ValueError):
                usb.identity('ok', title)

    def test_interactive_selection_prefers_usb_callout_and_retries_invalid_input(self):
        def port(name, vid, hwid=''):
            return SimpleNamespace(device=name, vid=vid, hwid=hwid, description='bridge')
        ports = [port('/dev/tty.BT', None), port('COM5', None, 'USB VID:PID=1234:0001'),
                 port('/dev/tty.one', 1234), port('/dev/cu.one', 1234)]
        options = usb.usb_port_choices(ports)
        self.assertEqual([value for _, value in options], ['/dev/cu.one', 'COM5'])
        with patch('builtins.print'), patch('builtins.input', side_effect=['x', '0', '2']):
            self.assertEqual(usb.choose('port', options), 'COM5')
        with patch('builtins.print'), patch('builtins.input', side_effect=AssertionError):
            self.assertEqual(usb.choose('port', options[:1]), '/dev/cu.one')

    def test_load_from_extracted_kit_with_one_package_and_port(self):
        board = Switcher()
        bridge = SimpleNamespace(device='COM4', vid=4292, hwid='USB', description='CP210x')
        ports = SimpleNamespace(comports=lambda: [bridge])
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            image = folder / 'app.bin'
            image.write_bytes(self.app)
            usb.pack_image(image, 'star-scout', 'Star Scout', folder / 'star.c2game')
            with patch.object(Path, 'cwd', return_value=folder), patch.object(usb, 'serial_module'), \
                 patch.dict(sys.modules, {'serial.tools.list_ports': ports}), \
                 patch.object(usb, 'connection', return_value=nullcontext(board)) as connect, \
                 patch.object(sys, 'argv', ['core2-switcher.py', 'load']), patch('builtins.print'):
                usb.main()
            connect.assert_called_once_with('COM4')
            self.assertTrue(board.saved)


if __name__ == '__main__':
    unittest.main()
