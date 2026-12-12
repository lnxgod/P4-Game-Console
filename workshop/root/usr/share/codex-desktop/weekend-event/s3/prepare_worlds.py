#!/usr/bin/env python3
"""Prepare the four shared event illustrations as native-size, flash-resident RGB565."""
import argparse
from pathlib import Path
import subprocess
import tempfile


def pixels(source, width, height, preserve_landscape):
    # dwebp applies cropping before scaling, including its antialiasing filter.
    def decode(*options):
        command = ['dwebp', '-quiet', str(source), '-ppm', *map(str, options), '-o', '-']
        data = subprocess.check_output(command)
        signature, dimensions, maximum, rgb = data.split(b'\n', 3)
        w, h = map(int, dimensions.split())
        if signature != b'P6' or maximum != b'255' or len(rgb) != w * h * 3:
            raise ValueError(f'Invalid RGB image returned for {source}')
        return w, h, rgb

    sw, sh, _ = decode()
    crop_w = sw if preserve_landscape else min(sw, sh * width // height)
    crop_h = sh if preserve_landscape else min(sh, sw * height // width)
    x = (sw - crop_w) // 2
    y = (sh - crop_h) // 2
    w, h, rgb = decode('-crop', x, y, crop_w, crop_h, '-resize', width, height)
    if (w, h) != (width, height):
        raise ValueError(f'Unexpected crop dimensions for {source}')
    return [(r >> 3) << 11 | (g >> 2) << 5 | (b >> 3)
            for r, g, b in zip(rgb[::3], rgb[1::3], rgb[2::3])]


def prepare(art, output):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        staged = Path(tmp) / 'worlds.cpp'
        with staged.open('w', encoding='ascii') as cpp:
            cpp.write('#include "worlds.hpp"\nnamespace event_game::worlds {\n')
            for scene in ('patrol-ocean', 'patrol-garden', 'rally-space', 'rally-garden'):
                game = scene.split('-')[0]
                colors = pixels(art / (scene + '.webp'), 320, 184, game == 'rally')
                name = scene.replace('-', '_')
                cpp.write(f'alignas(4) const uint16_t {name}[scene_pixels] = {{\n')
                for i in range(0, len(colors), 20):
                    cpp.write(','.join(f'0x{p:04x}' for p in colors[i:i+20]) + ',\n')
                cpp.write('};\n')
            cpp.write('}\n')
        staged.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--art-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    prepare(args.art_dir, args.output)
