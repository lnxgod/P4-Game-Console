"""Make a native game for the original Core2 library from two interview answers."""
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import core2_switcher_usb as usb
import weekend_face

ASSETS = Path(__file__).resolve().parents[3] / 'share/codex-desktop/weekend-event/core2'
TAG = b'CORE2-GUEST-V1'.ljust(16, b'\0')
STARTER = weekend_face.encode_card(dict(game='patrol', theme='space', power='shield',
                                         title='Arcade Kit', seed=0x17bcec40))


def describe_template(app):
    usb.check_image(app)
    record = TAG + STARTER
    start = app.find(record)
    if start < 0 or app.count(record) != 1 or app[23] != 1:
        raise ValueError('The prepared Core2 game is missing its customization record.')
    pos = 24
    for _ in range(app[1]):
        length = struct.unpack_from('<I', app, pos + 4)[0]
        pos += 8
        if pos <= start and start + len(record) <= pos + length:
            return {'sha256': hashlib.sha256(app).hexdigest(), 'cardOffset': start + len(TAG)}
        pos += length
    raise ValueError('The Core2 customization record is outside its application data.')


def build(spec, output_dir):
    if spec.get('target') != 'core2':
        raise ValueError('Choose the little Core2 gamepad.')
    card = weekend_face.encode_card(spec)
    game_id = 'weekend-' + hashlib.sha256(card).hexdigest()[:24]
    usb.identity(game_id, spec['title'])
    folder = Path(os.environ.get('WEEKEND_CORE2_ASSETS', ASSETS))
    app = bytearray((folder / 'base.bin').read_bytes())
    base = json.loads((folder / 'base.json').read_text())
    if describe_template(app) != base:
        raise ValueError('The prepared Core2 game failed its integrity check.')
    start = base['cardOffset']
    # The app's XOR checksum covers segment data. The only changed bytes are
    # in the card. ESP-IDF also appends a SHA-256 over the updated image.
    for old, new in zip(STARTER, card):
        app[-33] ^= old ^ new
    app[start:start + len(card)] = card
    app[-32:] = hashlib.sha256(app[:-32]).digest()
    manifest = usb.manifest_for(app, game_id, spec['title'])
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / (game_id + '.c2game')
    with tempfile.TemporaryDirectory(dir=out) as temp:
        staged = Path(temp) / 'game.c2game'
        with ZipFile(staged, 'w') as archive:
            # Keeping app.bin uncompressed lets Web Serial send the exact bytes
            # from the same downloadable package on the offline laptop.
            archive.writestr(ZipInfo('app.bin'), app)
            archive.writestr(ZipInfo('manifest.json'), json.dumps(manifest, sort_keys=True))
        os.replace(staged, path)
    return path


def install_info(path):
    manifest, app = usb.read_package(path)
    with ZipFile(path) as archive, open(path, 'rb') as stream:
        entry = archive.getinfo('app.bin')
        stream.seek(entry.header_offset)
        header = stream.read(30)
        if header[:4] != b'PK\x03\x04' or entry.compress_type != ZIP_STORED:
            raise ValueError('Use an uncompressed app from the Core2 interview package.')
        name_bytes, extra_bytes = struct.unpack_from('<HH', header, 26)
        offset = entry.header_offset + 30 + name_bytes + extra_bytes
        stream.seek(offset)
        if stream.read(len(app)) != app:
            raise ValueError('The USB game differs from its downloadable package.')
    return {key: manifest[key] for key in ('id', 'title', 'bytes', 'sha256')} | {'offset': offset}
