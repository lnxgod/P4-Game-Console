"""Make a checked guest game for the prepared M5Stack CoreS3 event launcher."""
import os
from pathlib import Path
import struct
import tempfile
import zlib

GAMES = ('patrol', 'rally')
THEMES = ('space', 'ocean', 'garden')
POWERS = ('shield', 'boost')
BODY = struct.Struct('<4sBBBBI16s')
CHECKSUM = struct.Struct('<I')
MAGIC = b'WFS1'


def decode(card):
    if len(card) != BODY.size + CHECKSUM.size:
        raise ValueError('Invalid CoreS3 game length.')
    body = card[:BODY.size]
    if CHECKSUM.unpack_from(card, BODY.size)[0] != zlib.crc32(body):
        raise ValueError('CoreS3 game checksum mismatch.')
    magic, game, theme, power, length, seed, name = BODY.unpack(body)
    if (magic != MAGIC or game >= len(GAMES) or theme >= len(THEMES) or power >= len(POWERS)
            or not 1 <= length <= 15 or any(name[length:])
            or not all(32 <= c <= 126 for c in name[:length])):
        raise ValueError('Invalid CoreS3 game settings.')
    return dict(target='s3', game=GAMES[game], theme=THEMES[theme], power=POWERS[power],
                title=name[:length].decode('ascii'), seed=seed)


def encode_card(spec):
    title = spec.get('title')
    if (not isinstance(title, str) or not 1 <= len(title) <= 15 or
            not all(32 <= ord(c) <= 126 for c in title)):
        raise ValueError('Choose a short printable game title.')
    seed = spec.get('seed')
    if type(seed) is not int or not 0 <= seed <= 0xffffffff:
        raise ValueError('Invalid event course seed.')
    body = BODY.pack(MAGIC, GAMES.index(spec['game']), THEMES.index(spec['theme']),
                     POWERS.index(spec['power']), len(title), seed, title.encode('ascii'))
    checksum = zlib.crc32(body)
    return body + CHECKSUM.pack(checksum)


def build(spec, output_dir):
    if spec.get('target') != 's3':
        raise ValueError('Choose the CoreS3 event station.')
    card = encode_card(spec)
    checksum = CHECKSUM.unpack(card[-CHECKSUM.size:])[0]
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{checksum:08X}.GCF'
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(card)
            stream.flush()
            actual = decode(temp.read_bytes())
            if any(spec.get(k) != v for k, v in actual.items()):
                raise ValueError('CoreS3 game settings changed during packing.')
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)
    return path
