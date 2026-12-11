#!/usr/bin/env python3
"""Rehearse an actual .P4G or a checked Core2 main directory without a USB device."""
import argparse
import base64
import hashlib
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from workshop_player import host


def local_game(path):
    if path.is_symlink():
        raise ValueError('Choose an ordinary file or directory.')
    files = {}
    def add(name, item, limit):
        if not item.is_file() or item.is_symlink() or item.stat().st_size > limit:
            raise ValueError('Invalid game file.')
        files[name] = base64.b64encode(item.read_bytes()).decode()

    if path.is_dir():
        size = 4*1024*1024
        for file in sorted(path.rglob('*')):
            name = str(file.relative_to(path))
            if host.SOURCE.fullmatch(name):
                if len(files) >= 128:
                    raise ValueError('Too many game files.')
                add(name,file,size)
                size -= file.stat().st_size
        return host.package('core2-faces',files)
    if path.suffix.lower() != '.p4g':
        raise ValueError('Select a .P4G or a Core2 source directory.')
    add('game.P4G',path,524288)
    resource = path.with_suffix('.P4R')
    if resource.is_file():
        add('game.P4R',resource,8*1024*1024)
    return host.package('tab5',files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('game',type=Path)
    parser.add_argument('--frames',type=int,default=90)
    args = parser.parse_args()
    if not 5 <= args.frames <= 1800:
        parser.error('Choose between 5 and 1800 frames.')
    player = host.Player(local_game(args.game))
    images = set()
    sound = 0
    try:
        for i in range(args.frames):
            mask = 16 if i%30==4 else 8 if i%60 >= 12 else 0
            packet = player.frame([mask,0,0,0,33])
            tones, samples = struct.unpack_from('<HH',packet)
            sound += bool(tones or samples)
            images.add(hashlib.sha256(packet[4+8*tones+4*samples:]).digest())
    finally:
        player.close()
    print(f'{player.width}×{player.height}, {args.frames} frames, {len(images)} distinct images, {sound} frames with audio')


if __name__=='__main__':
    try:
        main()
    except (host.GameError,ValueError,OSError) as exc:
        raise SystemExit(str(exc)) from None
