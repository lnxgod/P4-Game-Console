"""Personalize a verified, ordinary Game Changer OS cartridge for the weekend event."""
import base64
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile


ASSETS = Path(__file__).resolve().parents[3] / 'share/codex-desktop/weekend-event/p4'
HEADER_SIZE = 256
PROFILE = struct.Struct('<12s48s16sII')
PROFILE_TAG = b'WEEKEND-P4!'
BASE_ID = b'org.p4console.weekend.base'
BASE_TITLE = b'Weekend Base'
BASE_LAUNCHER = 0x5AED4D31
BASE_RECORD = PROFILE.pack(PROFILE_TAG, BASE_ID, BASE_TITLE, 0x1F583673, 0)
GAMES = ('patrol', 'rally')
THEMES = ('space', 'ocean', 'garden')
POWERS = ('shield', 'boost')
SOUNDS = ('world', 'bells', 'pulse', 'pluck')


def _header_ok(data):
    return (HEADER_SIZE < len(data) <= 512 * 1024 and data[:8] == b'P4GAME1\0'
            and struct.unpack_from('<6I', data, 8) == (256, len(data), 256, len(data)-256, 1, 1)
            and data[256:263] == b'\x7fELF\x01\x01\x01'
            and data[48:80] == hashlib.sha256(data[256:]).digest())


def build(spec, output_dir):
    """Return the private .P4G path. Retrying the same design returns the same bytes."""
    if spec.get('target', 'p4') != 'p4':
        raise ValueError('Choose the P4 console for a P4 cartridge.')
    game, theme, power = (spec[k] for k in ('game', 'theme', 'power'))
    title, seed = spec['title'], spec['seed']
    sound = spec.get('sound', 'world')
    if sound not in SOUNDS:
        raise ValueError('Choose a supported Tab5 sound kit.')
    if game not in GAMES or theme not in THEMES or power not in POWERS:
        raise ValueError('Choose an event game, world, and power.')
    if not isinstance(title, str) or not title.strip() or not title.isascii() or not title.isprintable() or not 1 <= len(title) <= 15:
        raise ValueError('Use a short game title of up to 15 printable characters.')
    if type(seed) is not int or not 0 <= seed <= 0xffffffff:
        raise ValueError('Invalid event variation.')
    assets = Path(os.environ.get('WEEKEND_P4_ASSETS', ASSETS))
    entry = json.loads((assets/'bases/manifest.json').read_text())['bases'][game+'-'+theme]
    data = bytearray((assets/'bases'/(game+'-'+theme+'.p4g')).read_bytes())
    if hashlib.sha256(data).hexdigest() != entry['sha256'] or not _header_ok(data):
        raise ValueError('The prepared event cartridge failed its integrity check.')
    record, descriptor = entry['profile_offset'], entry['descriptor_launcher_offset']
    if (record < HEADER_SIZE or descriptor < HEADER_SIZE or data[record:record+PROFILE.size] != BASE_RECORD
            or data[descriptor:descriptor+4] != struct.pack('<I', BASE_LAUNCHER)):
        raise ValueError('The prepared cartridge has an incompatible customization record.')

    # Keep a 31-bit event-only launcher namespace and the same FAT name for retries.
    identity = json.dumps([entry['sha256'], title, seed, power, sound], separators=(',', ':')).encode('ascii')
    digest = hashlib.sha256(identity).digest()
    launcher = int.from_bytes(digest[:4], 'big') | 0x80000000
    name = 'E' + base64.b32encode(launcher.to_bytes(4, 'big')).decode('ascii').rstrip('=')
    package_id = ('org.p4console.weekend.' + name.lower()).encode('ascii')
    title_bytes = title.encode('ascii')
    PROFILE.pack_into(data, record, PROFILE_TAG, package_id, title_bytes, seed, POWERS.index(power) | SOUNDS.index(sound) << 1)
    struct.pack_into('<I', data, descriptor, launcher)
    struct.pack_into('<I', data, 32, launcher)
    data[80:128] = package_id.ljust(48, b'\0')
    data[128:144] = title_bytes.ljust(16, b'\0')
    data[48:80] = hashlib.sha256(data[256:]).digest()
    if not _header_ok(data):
        raise ValueError('The finished event cartridge failed its integrity check.')

    folder = Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/(name+'.P4G')
    with tempfile.NamedTemporaryFile(dir=folder, prefix='.event-', delete=False) as tmp:
        temp = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            try:
                os.link(temp, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise ValueError('An event cartridge with this identity already exists.')
        finally:
            temp.unlink(missing_ok=True)
    return path
