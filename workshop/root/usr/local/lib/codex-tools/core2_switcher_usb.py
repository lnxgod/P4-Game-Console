#!/usr/bin/env python3
"""Build Core2 game packages and manage a FACES switcher over its USB serial port."""
import argparse
from contextlib import contextmanager
from functools import reduce
import hashlib
import json
import operator
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile
import time
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

MODULE = Path(__file__).resolve()
FORMAT = 'core2-switcher-game-v1'
MAX_IMAGE = 0x1c0000  # Previously released five-game libraries accept larger packages.
NEW_GAME_BYTES = 0x110000
ID = re.compile(r'[a-zA-Z0-9._-]{1,48}')
SHA = re.compile(r'[0-9a-f]{64}')


def identity(game_id, title):
    if not isinstance(game_id, str) or not ID.fullmatch(game_id):
        raise ValueError('Game ID must be 1–48 ASCII letters, digits, dots, underscores or dashes.')
    if (not isinstance(title, str) or not re.fullmatch(r'[A-Za-z0-9 ._-]{1,31}', title)
            or not re.search(r'[A-Za-z0-9]', title)):
        raise ValueError('Choose a 1–31 character title using letters, digits, spaces, dots, dashes or underscores, with at least one letter or digit.')


def check_image(app):
    if (not 288 <= len(app) <= MAX_IMAGE or app[0] != 0xe9 or not 1 <= app[1] <= 16
            or app[12:14] != b'\0\0' or app[32:36] != bytes.fromhex('3254cdab')
            or app[48:80].split(b'\0')[0] != b'c2sw-v1'
            or app[80:112].split(b'\0')[0] != b'core2_switcher_game'):
        raise ValueError('Expected a switcher-aware original ESP32 app image built by the game wrapper.')
    # ESP-IDF standalone image: segment headers/data, padded XOR checksum,
    # then (when enabled) SHA-256 of everything through the checksum byte.
    view = memoryview(app)
    offset = 24
    checksum = 0xef
    for _ in range(app[1]):
        if offset + 8 > len(app):
            raise ValueError('Incomplete ESP32 segment header.')
        length = struct.unpack_from('<I', app, offset + 4)[0]
        offset += 8
        end = offset + length
        if end > len(app):
            raise ValueError('Incomplete ESP32 segment.')
        checksum = reduce(operator.xor, view[offset:end], checksum)
        offset = end
    image_end = (offset // 16 + 1) * 16
    if (app[23] not in (0, 1) or len(app) != image_end + app[23] * 32
            or app[image_end - 1] != checksum):
        raise ValueError('ESP32 image length or checksum mismatch.')
    if app[23] and app[image_end:] != hashlib.sha256(view[:image_end]).digest():
        raise ValueError('ESP32 image SHA-256 mismatch.')


def manifest_for(app, game_id, title):
    identity(game_id, title)
    check_image(app)
    return {'format': FORMAT, 'id': game_id, 'title': title, 'chip': 'esp32',
            'bytes': len(app), 'sha256': hashlib.sha256(app).hexdigest()}


def read_package(path):
    with ZipFile(path) as kit:
        if sorted(kit.namelist()) != ['app.bin', 'manifest.json']:
            raise ValueError('Expected exactly manifest.json and app.bin in the game package.')
        if kit.getinfo('manifest.json').file_size > 4096 or kit.getinfo('app.bin').file_size > MAX_IMAGE:
            raise ValueError('Game package exceeds the supported size.')
        manifest = json.loads(kit.read('manifest.json'))
        app = kit.read('app.bin')
    if not isinstance(manifest, dict):
        raise ValueError('Invalid game manifest.')
    expected = manifest_for(app, manifest.get('id'), manifest.get('title'))
    if manifest != expected:
        raise ValueError('Game package content does not match its manifest.')
    return manifest, app


def pack_image(path, game_id, title, output):
    size = path.stat().st_size
    if size > NEW_GAME_BYTES:
        raise ValueError(f'This game uses {size:,} bytes. The 12-game Core2 supports {NEW_GAME_BYTES:,} '
                         'bytes per game. Reduce embedded artwork or audio and rebuild.')
    if path.resolve() == output.resolve():
        raise ValueError('Choose a package output separate from the input app.')
    app = path.read_bytes()
    manifest = manifest_for(app, game_id, title)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / 'game.zip'
        with ZipFile(staged, 'w', compression=ZIP_DEFLATED) as kit:
            kit.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
            kit.writestr('app.bin', app)
        read_package(staged)
        os.replace(staged, output)
    return manifest


def pack_source(args):
    # Resolve the SDK only for a source build. An extracted operator kit
    # contains this file alone and needs no Workshop installation for USB.
    sdk_root = next((parent for parent in MODULE.parents
                     if (parent / 'usr/share/codex-desktop/core2-switcher/game/CMakeLists.txt').is_file()), None)
    if sdk_root is None:
        raise ValueError('Run pack in the LinuxDockerCodex source checkout or a Workshop with the Core2 SDK.')
    share = sdk_root / 'usr/share/codex-desktop'
    game = args.source.resolve()
    manifest = {}
    if (game / 'core2/main/game.cpp').is_file():
        if (game / 'game.json').is_file():
            manifest = json.loads((game / 'game.json').read_text())
            if not isinstance(manifest, dict) or manifest.get('format') != 'core2-faces-esp32':
                raise ValueError('Expected a Core2 FACES Workshop project.')
        game = game / 'core2'
    source = game / 'main/game.cpp'
    if not source.is_file():
        raise ValueError('Choose a Workshop creation or its core2 folder containing main/game.cpp.')
    game_id = args.id or manifest.get('id')
    title = args.title or manifest.get('title')
    identity(game_id, title)
    if not os.environ.get('IDF_PATH'):
        raise ValueError('Activate ESP-IDF 5.5.4 before packing from source.')
    if args.output.resolve().is_relative_to(game):
        raise ValueError('Choose an output path outside the game source.')
    # The Workshop helper verifies the pinned driver archive before caching it.
    driver_env = os.environ.get('CORE2_M5_DRIVERS')
    if driver_env:
        drivers = Path(driver_env).resolve()
    else:
        import runpy
        helper = runpy.run_path(str(sdk_root / 'usr/local/bin/workshop-core2'))
        cache = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'gamechangers/core2-esp32-v1'
        cache.mkdir(parents=True, exist_ok=True)
        drivers = helper['cached_drivers'](cache)
    env = {**os.environ, 'CORE2_GAME_CPP': str(source), 'CORE2_M5_DRIVERS': str(drivers),
           'IDF_COMPONENT_MANAGER': '0'}
    with tempfile.TemporaryDirectory(prefix='core2-game-') as tmp:
        build = Path(tmp)
        subprocess.run(['cmake', '-G', 'Ninja', '-S', str(share / 'core2-switcher/game'),
                        '-B', str(build), '-DSDKCONFIG=' + str(build / 'sdkconfig'),
                        '-DPYTHON=' + sys.executable], env=env, check=True)
        subprocess.run(['cmake', '--build', str(build), '--target', 'app', '--parallel', str(args.jobs)],
                       env=env, check=True)
        return pack_image(build / 'core2_switcher_game.bin', game_id, title, args.output)


def serial_module():
    try:
        import serial
    except ImportError as exc:
        raise ValueError('USB commands require pyserial. Install it with python -m pip install pyserial.') from exc
    return serial


@contextmanager
def connection(port):
    # Keep the reset/boot pins deasserted while opening a running launcher.
    board = serial_module().Serial(port=None, baudrate=460800, timeout=.20, write_timeout=5)
    board.dtr = False
    board.rts = False
    board.port = port
    board.open()
    try:
        yield board
    finally:
        board.close()


def send(board, command):
    line = ('C2SW ' + command + '\n').encode('ascii')
    if board.write(line) != len(line):
        raise OSError('USB write interrupted.')


def response(board, timeout):
    deadline = time.monotonic() + timeout
    partial = bytearray()
    while time.monotonic() < deadline:
        part = board.read_until(b'\n', size=256)
        if not part:
            continue
        partial.extend(part)
        if len(partial) > 4096:
            raise ValueError('USB response line exceeds 4096 bytes.')
        if not partial.endswith(b'\n'):
            continue
        data = bytes(partial).rstrip(b'\r\n')
        partial.clear()
        if data.startswith(b'C2SW '):
            line = data[5:].decode('ascii')
            if line.startswith('ERROR '):
                raise ValueError('Switcher reported: ' + line[6:])
            return line
    raise TimeoutError('No switcher reply. Open the library screen, check the USB data cable and retry.')


def hello(board):
    # A USB bridge can briefly reset when opened on some operating systems.
    for _ in range(5):
        send(board, 'HELLO')
        try:
            reply = response(board, 1.5)
        except TimeoutError:
            continue
        fields = reply.split()
        if len(fields) == 4 and fields[:2] == ['READY', '1']:
            slots, maximum = map(int, fields[2:])
            if 1 <= slots <= 16 and 288 <= maximum <= MAX_IMAGE:
                return slots, maximum
        raise ValueError('This port returned an unsupported switcher handshake.')
    raise TimeoutError('No Core2 switcher found. Return to its library screen and check the selected port.')


def expected(board, message, timeout=6):
    reply = response(board, timeout)
    if reply != message:
        raise ValueError(f'Unexpected switcher reply: {reply!r}; expected {message!r}.')


def installed_games(board):
    send(board, 'LIST')
    games = {}
    while True:
        line = response(board, 6)
        if line == 'OK LIST':
            return games
        fields = line.split()
        if len(fields) != 4 or fields[0] != 'GAME' or not SHA.fullmatch(fields[2]):
            raise ValueError('Invalid switcher library reply: ' + line)
        _, game_id, sha, title_hex = fields
        title = bytes.fromhex(title_hex).decode('utf-8')
        identity(game_id, title)
        if game_id in games or len(games) >= 16:
            raise ValueError('Invalid switcher library size or duplicate game ID.')
        games[game_id] = (sha, title)


def upload(board, manifest, app):
    _, maximum = hello(board)
    if len(app) > maximum:
        raise ValueError(f'This game uses {len(app):,} bytes. This switcher reports {maximum:,} bytes per game.')
    game_id, title, sha = manifest['id'], manifest['title'], manifest['sha256']
    send(board, f'BEGIN {game_id} {len(app)} {sha} {title.encode("utf-8").hex()}')
    opening = response(board, 20)
    if opening == 'OK BEGIN':
        try:
            for offset in range(0, len(app), 512):
                part = app[offset:offset + 512]
                send(board, f'DATA {offset} {part.hex()}')
                expected(board, f'OK DATA {offset + len(part)}')
                if (offset + 512) % 65536 == 0:
                    print(f'Uploaded {offset + 512:,} of {len(app):,} bytes', file=sys.stderr, flush=True)
            send(board, 'END')
            expected(board, 'OK SAVED', 20)
        except (OSError, ValueError, KeyboardInterrupt):
            # END may already have committed. Re-running add checks the hash.
            try:
                send(board, 'ABORT')
            except OSError:
                pass
            raise
    elif opening != 'OK EXISTS':
        raise ValueError('Unexpected switcher reply to BEGIN: ' + opening)
    if installed_games(board).get(game_id) != (sha, title):
        raise ValueError('The switcher library did not confirm the installed ID, title and checksum.')


def choose(label, options):
    if not options:
        raise ValueError(f'No {label} found.')
    if len(options) == 1:
        print(f'Using {label}: {options[0][0]}')
        return options[0][1]
    print(f'Select {label}:')
    for number, (description, _) in enumerate(options, 1):
        print(f'  {number}. {description}')
    while True:
        try:
            entry = input(f'Enter 1–{len(options)}, or q to cancel: ').strip()
        except EOFError as exc:
            raise ValueError('Selection cancelled.') from exc
        if entry.lower() == 'q':
            raise ValueError('Selection cancelled.')
        if entry.isascii() and entry.isdecimal() and 1 <= int(entry) <= len(options):
            return options[int(entry) - 1][1]


def usb_port_choices(ports):
    # macOS can expose call-in and call-out paths to the same physical bridge.
    names = {port.device for port in ports}
    options = []
    for port in sorted(ports, key=lambda item: item.device):
        if port.vid is None and not (port.hwid or '').upper().startswith('USB'):
            continue
        if port.device.startswith('/dev/tty.') and port.device.replace('/dev/tty.', '/dev/cu.', 1) in names:
            continue
        options.append((f'{port.device} ({port.description})', port.device))
    return options


def add_file(port, path):
    manifest, app = read_package(path)
    with connection(port) as board:
        upload(board, manifest, app)
    print(f'Installed and verified {manifest["title"]} ({manifest["id"]}).')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    build = sub.add_parser('pack', help='Build a compatible package from a Workshop Core2 creation.')
    build.add_argument('source', type=Path)
    build.add_argument('--jobs', type=int, default=4)
    raw = sub.add_parser('pack-image', help='Package an app-only binary from the switcher game wrapper.')
    raw.add_argument('image', type=Path)
    for cmd in (build, raw):
        cmd.add_argument('--id', required=cmd is raw)
        cmd.add_argument('--title', required=cmd is raw)
        cmd.add_argument('--output', type=Path, required=True)
    inspect = sub.add_parser('inspect', help='Verify a local game package and display its manifest.')
    inspect.add_argument('package', type=Path)
    sub.add_parser('ports', help='List serial ports without opening them.')
    sub.add_parser('load', help='Choose a connected USB port and a .c2game from the current folder.')
    library = sub.add_parser('list', help='List games saved on a switcher.')
    remove = sub.add_parser('remove', help='Remove a USB-added game by ID.')
    remove.add_argument('id')
    add = sub.add_parser('add', help='Add or update a packaged game over USB.')
    add.add_argument('package', type=Path)
    for cmd in (library, add, remove):
        cmd.add_argument('--port', required=True, help='Serial port shown by the ports command.')
    args = parser.parse_args()
    if args.action == 'ports':
        serial_module()
        from serial.tools.list_ports import comports
        for port in sorted(comports()):
            print(f'{port.device}\t{port.description}')
    elif args.action == 'load':
        serial_module()
        from serial.tools.list_ports import comports
        choices = usb_port_choices(comports())
        if not choices:
            raise ValueError('Connect the Core2 with a USB data cable and open its library screen. If your bridge reports no USB metadata, use ports, then add with --port.')
        port = choose('USB port', choices)
        paths = sorted(path for path in Path.cwd().glob('*.c2game') if path.is_file())
        if not paths:
            raise ValueError('Place a .c2game in this folder and run load again.')
        package = choose('game package', [(path.name, path) for path in paths])
        add_file(port, package)
    elif args.action in ('inspect', 'pack', 'pack-image'):
        if args.action == 'inspect':
            manifest, _ = read_package(args.package)
        elif args.action == 'pack':
            if not 1 <= args.jobs <= 32:
                parser.error('--jobs must be between 1 and 32.')
            manifest = pack_source(args)
        else:
            manifest = pack_image(args.image, args.id, args.title, args.output)
        print(json.dumps(manifest, indent=2, ensure_ascii=False))
    elif args.action == 'list':
        with connection(args.port) as board:
            slots, _ = hello(board)
            games = installed_games(board)
        print(f'{len(games)} of {slots} USB game slots used')
        for game_id, (sha, title) in games.items():
            print(f'{game_id}\t{title}\t{sha}')
    elif args.action == 'remove':
        if not ID.fullmatch(args.id):
            raise ValueError('Invalid game ID.')
        with connection(args.port) as board:
            hello(board)
            send(board, 'REMOVE ' + args.id)
            expected(board, 'OK REMOVED')
            if args.id in installed_games(board):
                raise ValueError('Removal was not confirmed by the switcher library.')
        print(f'Removed {args.id} from USB game slots.')
    else:
        add_file(args.port, args.package)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, BadZipFile, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
