#!/usr/bin/env python3
"""Build the six editable weekend bases once with the same SDK used by the classroom."""
import argparse
from array import array
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

from PIL import Image, ImageOps

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO/'root/usr/local/lib/codex-tools'
sys.path.insert(0, str(TOOLS))
import weekend_p4 as p4

TEMPLATES = p4.ASSETS.parent.parent/'tutorials/foundations'
FOUNDATIONS = {'patrol':'arcade-shooter', 'rally':'track-racer'}
WORLDS = {
    'space': ('MOON CIRCUIT', 'MOON PATROL', ['EMBER REEF','TWIN MOONS','VIOLET GATE'], 0xe7bf),
    'ocean': ('CORAL COAST', 'REEF PATROL', ['TIDE POOL','CORAL CAVE','ABYSS GATE'], 0x5fff),
    'garden': ('FERN GARDEN', 'LEAF PATROL', ['MOSS BANK','FERN GROVE','LILY GATE'], 0xbfe8),
}


ART = p4.ASSETS.parent/'art'
ORIGINALS = {('patrol', 'space'), ('rally', 'ocean')}
PANORAMAS = {'patrol': ('patrol_backdrop.h', 'space_backdrop', 384, 192),
             'rally': ('rally_harbor.h', 'rally_harbor', 880, 150)}


def world_pixels(game, theme):
    """Crop source paintings to the existing row blitters' exact dimensions."""
    _, _, width, height = PANORAMAS[game]
    with Image.open(ART/f'{game}-{theme}.webp') as original:
        if original.format != 'WEBP' or original.width < width//2 or original.height < height:
            raise ValueError(f'Expected a full-resolution WebP for {game}-{theme}.')
        rgb = original.convert('RGB')
        if game == 'rally':
            # Fit the landmarks and a small strip of terrain. The last 24 rows also
            # supply the rolling off-track surface in the existing race renderer.
            top, bottom = (0.01, 0.61) if theme == 'space' else (0.04, 0.69)
            bounds = (0, round(rgb.height*top), rgb.width, round(rgb.height*bottom))
            painting = rgb.resize((width, height), Image.Resampling.LANCZOS, box=bounds)
        else:
            painting = ImageOps.fit(rgb, (width, height), Image.Resampling.LANCZOS)
    rgb = iter(painting.tobytes())
    return array('H', ((r >> 3) << 11 | (g >> 2) << 5 | b >> 3 for r, g, b in zip(rgb, rgb, rgb)))


def write_panorama(game, theme, destination):
    if (game, theme) in ORIGINALS:
        return
    filename, symbol, width, height = PANORAMAS[game]
    pixels = world_pixels(game, theme)
    # The stock Patrol renderer addresses one flat array. Rally indexes overscan rows.
    dimensions = f'[{width} * {height}]' if game == 'patrol' else f'[{height}][{width}]'
    with (destination/filename).open('w') as out:
        out.write(f'/* Packed from weekend-event/art/{game}-{theme}.webp. */\n'
                  f'#pragma once\n#include <stdint.h>\nstatic const uint16_t {symbol}{dimensions} = {{\n')
        for y in range(height):
            if game == 'rally':
                out.write('  {\n')
            row = pixels[y*width:(y+1)*width]
            for x in range(0, width, 16):
                out.write('    ' + ','.join(f'0x{v:04x}' for v in row[x:x+16]) + ',\n')
            if game == 'rally':
                out.write('  },\n')
        out.write('};\n')


def locate_record(payload, value):
    offset = payload.find(value, p4.HEADER_SIZE)
    if offset < p4.HEADER_SIZE or payload.find(value, offset+1) != -1:
        raise ValueError('Expected one event record inside the compiled ELF.')
    return offset


def source(game, theme, folder):
    base = TEMPLATES/FOUNDATIONS[game]
    shutil.copytree(base/'files/src',folder/'src',dirs_exist_ok=True)
    (folder/'assets').mkdir()
    shutil.copyfile(base/'files/assets/launcher.p4i',folder/'assets/launcher.p4i')
    code = folder/'src/starter.c'
    shutil.copyfile(base/'starter.c',code)
    subprocess.run(['patch','--quiet','-i',str(p4.ASSETS/(game+'.patch')),str(code)],check=True)
    code.write_text(code.read_text().replace('@SLUG@','weekend'))
    audio = folder/'src/rally_audio.h'
    if game == 'patrol':
        shutil.copyfile(TEMPLATES/'track-racer/files/src/rally_audio.h', audio)
    subprocess.run(['patch','--quiet','-i',str(p4.ASSETS/'rally_audio.patch'),str(audio)],check=True)
    for filename in ('choices.h','event_options.c','event_audio.h'):
        shutil.copyfile(p4.ASSETS/filename,folder/'src'/filename)
    race, patrol, locations, ink = WORLDS[theme]
    (folder/'src/event_theme.h').write_text(
        '#pragma once\n#define WEEKEND_LOCATION '+json.dumps(race if game=='rally' else patrol)+'\n'
        +'#define WEEKEND_SECTORS {'+', '.join(map(json.dumps,locations))+'}\n'
        +f'#define WEEKEND_INK 0x{ink:04x}U\n#define WEEKEND_WORLD_{theme.upper()} 1\n')
    write_panorama(game,theme,folder/'src')
    manifest=dict(schema=1,format='p4-native-elf-v1',api_version=1,enabled=True,version='1.0.0',
                  title=p4.BASE_TITLE.decode(),id=p4.BASE_ID.decode(),launcher_id=p4.BASE_LAUNCHER,
                  subtitle=race if game=='rally' else patrol,folder='GAMES/EVENT',license='MIT',
                  component='weekend',entry_symbol='p4_weekend_game',sources=['starter.c','event_options.c'],
                  package_file='EVENT.P4G',accent_rgb565=f'0x{ink:04x}',launcher_icon='assets/launcher.p4i',
                  required_capabilities=['video','controls','video-highres'],optional_capabilities=['audio-tone'])
    (folder/'game.json').write_text(json.dumps(manifest,indent=2)+'\n')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, default=p4.ASSETS/'bases')
    args=parser.parse_args()
    sdk,compiler=args.sdk.resolve(),args.compiler.resolve()
    sys.path.insert(0,str(sdk/'scripts'))
    spec=importlib.util.spec_from_file_location('weekend_sdk_packager',sdk/'scripts/build-game-package.py')
    packager=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packager)
    args.out.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        work=Path(tmp)
        checker=work/'console-check'
        components=sdk/'components'
        subprocess.run(['cc','-O2','-I'+str(components/'p4_game_package/include'),
                        '-I'+str(components/'p4_game_api/include'),'-I'+str(components/'p4_cp437/include'),
                        components/'p4_game_package/src/game_package.c',components/'p4_game_api/src/game_runtime.c',
                        TOOLS/'p4_maker_cartridge.c','-ffunction-sections',
                        '-Wl,-dead_strip' if sys.platform == 'darwin' else '-Wl,--gc-sections','-o',checker],check=True)
        def compile_base(pair):
            game,theme=pair
            key=game+'-'+theme
            root=work/key
            project=root/'games/weekend'
            project.mkdir(parents=True)
            (root/'components').symlink_to(components,target_is_directory=True)
            source(game,theme,project)
            manifest=packager.load_manifest(project/'game.json')
            elf=packager.build_elf(root,manifest,compiler,compiler.with_name('riscv32-esp-elf-strip'),root/'game.elf')
            cart=packager.build_header(manifest,elf)+elf
            output=root/(key+'.p4g')
            output.write_bytes(cart)
            subprocess.run([checker,output],check=True,stdout=subprocess.DEVNULL)
            entry={'profile_offset':locate_record(cart,p4.BASE_RECORD),
                   'descriptor_launcher_offset':locate_record(cart,struct.pack('<I',p4.BASE_LAUNCHER)),
                   'sha256':hashlib.sha256(cart).hexdigest(),'bytes':len(cart)}
            print(key,len(cart),entry['sha256'],flush=True)
            return key,entry,output
        with ThreadPoolExecutor(max_workers=2) as pool:
            variants=list(pool.map(compile_base,((g,t) for g in p4.GAMES for t in p4.THEMES)))
        for key,_,output in variants:
            shutil.copyfile(output,args.out/(key+'.p4g'))
        (args.out/'manifest.json').write_text(json.dumps({'version':1,'bases':{k:v for k,v,_ in variants}},sort_keys=True,indent=2)+'\n')


if __name__=='__main__':
    main()
