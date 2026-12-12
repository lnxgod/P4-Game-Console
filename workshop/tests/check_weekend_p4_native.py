#!/usr/bin/env python3
"""Rebuild personalized cartridges and play both event powers with the native SDK."""
import argparse
from array import array
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw

REPO=Path(__file__).resolve().parents[1]
def module(name, path):
    spec=importlib.util.spec_from_file_location(name,path)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
prepare=module('prepare_weekend_p4',REPO/'scripts/prepare-weekend-p4.py')
p4=prepare.p4


def artwork_evidence(game, theme, cart, stage):
    name, _, width, height = prepare.PANORAMAS[game]
    if (game, theme) in prepare.ORIGINALS:
        source_path = prepare.TEMPLATES/prepare.FOUNDATIONS[game]/'files/src'/name
        colors = array('H', (int(value, 16) for value in re.findall(r'0x([0-9a-fA-F]{4})', source_path.read_text())))
    else:
        source_path = prepare.ART/f'{game}-{theme}.webp'
        colors = prepare.world_pixels(game, theme)
    assert len(colors) == width*height
    assert sys.byteorder == 'little', 'The P4 native verifier runs on the little-endian SDK image.'
    packed = colors.tobytes()
    assert cart.count(packed) == 1, 'The linked cartridge does not contain the complete expected world painting.'
    frame = memoryview((stage/'playing.rgb565').read_bytes()).cast('H')
    if game == 'patrol':
        visible = [(x, y) for y in range(0,height,6) for x in range(0,width,6)]
        hits = sum(frame[(60+y*2)*768 + x*2] == colors[y*width+x] for x, y in visible)
    else:
        # The camera pans through up to 112 pixels of overscan above the moving road.
        visible = [(x, y) for y in range(58,148,7) for x in range(4,768,13)]
        hits = max(sum(frame[y*768+x] == colors[y*width+x+offset] for x, y in visible)
                   for offset in range(113))
    match = round(hits/len(visible), 3)
    assert match >= 0.55, f'{game}-{theme}: only {match:.0%} of expected backdrop samples visible in native play'
    return {'source': str(source_path.relative_to(REPO)), 'source_sha256': hashlib.sha256(source_path.read_bytes()).hexdigest(),
            'rgb565_sha256': hashlib.sha256(packed).hexdigest(), 'rgb565_bytes': len(packed),
            'visible_background_sample_match': match}


def contact_sheet(out):
    """Export the six recorded native framebuffers as a labeled review sheet."""
    size = (384, 240)
    sheet = Image.new('RGB', (size[0]*3, (size[1]+24)*2), '#111529')
    draw = ImageDraw.Draw(sheet)
    for row, game in enumerate(p4.GAMES):
        for column, theme in enumerate(p4.THEMES):
            data = (out/f'{game}-{theme}-shield/playing.rgb565').read_bytes()
            frame = Image.frombytes('RGB', (768,480), data, 'raw', 'BGR;16')
            x, y = column*size[0], row*(size[1]+24)
            sheet.paste(frame.resize(size, Image.Resampling.LANCZOS), (x, y+24))
            draw.text((x+8, y+4), game.title()+' / '+theme.title(), fill='white')
    sheet.save(out/'six-worlds.png')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sdk',type=Path,required=True)
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    sdk=args.sdk.resolve()
    sys.path.insert(0,str(sdk/'scripts'))
    pack=module('weekend_sdk_packager',sdk/'scripts/build-game-package.py')
    bases=json.loads((p4.ASSETS/'bases/manifest.json').read_text())['bases']
    with tempfile.TemporaryDirectory() as dirname:
        work=Path(dirname)
        c=sdk/'components'
        includes=['-I'+str(c/f'{name}/include') for name in ('p4_game_api','p4_cp437','p4_game_package')]
        libsrc=[c/'p4_cp437/src/cp437.c']+[c/'p4_game_api/src'/f'{n}.c' for n in
               ('audio_mixer','audio_pack','draw','feedback','game_runtime','input','presentation_font','visual')]
        subprocess.run(['cc','-std=c11','-O2',*includes,'-c',*libsrc],cwd=work,check=True)
        objects=list(work.glob('*.o'))
        check=work/'check-cart'
        subprocess.run(['cc','-O2',*includes,c/'p4_game_package/src/game_package.c',prepare.TOOLS/'p4_maker_cartridge.c',*objects,'-lm','-o',check],check=True)
        cases=[(game,theme,power) for game in p4.GAMES for theme in p4.THEMES for power in p4.POWERS]

        def play(case):
            game,theme,power=case
            key='-'.join(case)
            stage=work/key
            project=stage/'games/weekend'
            project.mkdir(parents=True)
            (stage/'components').symlink_to(c,target_is_directory=True)
            dest=args.out/key
            dest.mkdir(exist_ok=True)
            entry=bases[game+'-'+theme]
            recipe={'target':'p4','game':game,'theme':theme,'power':power,'title':theme.title()+' '+game.title(),'seed':1253}
            # Cover a theme default and all three selectable sound kits on each game.
            sound = p4.SOUNDS[(p4.THEMES.index(theme)*2 + p4.POWERS.index(power)) % len(p4.SOUNDS)]
            if sound != 'world':
                recipe['sound'] = sound
            start=time.perf_counter()
            path=p4.build(recipe,dest)
            elapsed=time.perf_counter()-start
            data=path.read_bytes()
            subprocess.run([check,path],check=True,stdout=subprocess.DEVNULL)
            field=p4.PROFILE.unpack_from(data,entry['profile_offset'])
            game_id=field[1].split(b'\0')[0].decode()
            assert field[2].split(b'\0')[0].decode()==recipe['title'] and field[-2:]==(1253,p4.POWERS.index(power) | p4.SOUNDS.index(sound) << 1)
            launcher=int.from_bytes(data[32:36],'little')
            prepare.source(game,theme,project)
            source=project/'src'
            choices=source/'choices.h'
            choices.write_text(choices.read_text().replace('0x5aed4d31',hex(launcher)))
            options=source/'event_options.c'
            options.write_text(options.read_text().replace('"org.p4console.weekend.base"',json.dumps(game_id))
                               .replace('"Weekend Base"',json.dumps(recipe['title']))
                               .replace('0x1f583673U, 0U',f'{recipe["seed"]}U, {field[-1]}U'))
            meta=project/'game.json'
            manifest=json.loads(meta.read_text())
            manifest.update(id=game_id,title=recipe['title'],launcher_id=launcher,package_file=path.name)
            meta.write_text(json.dumps(manifest))
            manifest=pack.load_manifest(meta)
            elf=pack.build_elf(stage,manifest,args.compiler,args.compiler.with_name('riscv32-esp-elf-strip'),stage/'independent.elf')
            assert pack.build_header(manifest,elf)+elf==data,'Personalization differs from a fresh SDK compile for '+key
            runner=stage/'play'
            subprocess.run(['cc','-std=c11','-O2',*includes,'-I'+str(source),
                            *(['-DWEEKEND_PATROL'] if game=='patrol' else []),REPO/'tests/weekend-p4-play.c',
                            options,*objects,'-lm','-o',runner],check=True)
            gameplay=subprocess.check_output([runner],cwd=dest,text=True).strip()
            frames={name:hashlib.sha256((dest/(name+'.rgb565')).read_bytes()).hexdigest()
                    for name in ('opening','playing','outcome')}
            print(key,gameplay,flush=True)
            art = artwork_evidence(game,theme,data,dest)
            return key,{'artwork':art,'file':path.name,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest(),
                        'exact_sdk_recompile':True,'sdk_package_validation':True,'build_ms':round(1000*elapsed,2),
                        'gameplay':gameplay,'sound':sound,'opening_notes':(dest/'opening-tones.csv').read_text().splitlines(),'frame_sha256':frames}

        with ThreadPoolExecutor(max_workers=2) as pool:
            results=dict(pool.map(play,cases))
        for game in p4.GAMES:
            assert len({result['frame_sha256']['playing'] for key,result in results.items() if key.startswith(game+'-')})==6
        for game in p4.GAMES:
            assert len({results[f'{game}-{theme}-shield']['artwork']['rgb565_sha256'] for theme in p4.THEMES}) == 3
        contact_sheet(args.out)
        (args.out/'results.json').write_text(json.dumps(results,indent=2)+'\n')


if __name__=='__main__':
    main()
