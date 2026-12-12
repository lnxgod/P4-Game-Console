#!/usr/bin/env python3
"""Deterministic build-time conversion of the ImageGen atlas; no runtime PNG decode."""
import argparse,hashlib,json
from pathlib import Path
from PIL import Image
parser=argparse.ArgumentParser();parser.add_argument('--assets',type=Path,default=Path(__file__).resolve().parents[1]/'root/usr/share/codex-desktop/mission-one');args=parser.parse_args();root=args.assets
image=Image.open(root/'sprites.png').convert('RGBA');w,h=image.size
output=['/* Packed ImageGen sprites. RGB565; 0xf81f is transparent. */','#include <stdint.h>']
for name,x,y,side in [('cart',0,0,112),('star',1,0,64),('gem',0,1,64),('rock',1,1,64)]:
    cell=image.crop((x*w//2,y*h//2,(x+1)*w//2,(y+1)*h//2))
    box=cell.getchannel('A').point(lambda a:255 if a>=128 else 0).getbbox()
    cell=cell.crop(box);cell.thumbnail((side-4,side-4),Image.Resampling.LANCZOS)
    tile=Image.new('RGBA',(side,side));tile.paste(cell,((side-cell.width)//2,(side-cell.height)//2))
    pixels=[]
    for r,g,b,a in tile.getdata():
        value=((r>>3)<<11)|((g>>2)<<5)|(b>>3)
        pixels.append('0x%04x'%(0xf81f if a<128 else 0xf81e if value==0xf81f else value))
    output.append(f'static const uint16_t sprite_{name}[{side*side}]={{'+','.join(pixels)+'};')
# Launcher cover uses the generated treasure, composed offline at the required aspect ratio.
cover=Image.new('RGBA',(256,144),(14,22,48,255))
star=image.crop((0,0,w//2,h//2));star=star.crop(star.getchannel('A').getbbox());star.thumbnail((126,126),Image.Resampling.LANCZOS)
cover.alpha_composite(star,((256-star.width)//2,(144-star.height)//2));cover.convert('RGB').save(root/'launcher.png')
(root/'sprites.h').write_text('\n'.join(output)+'\n')
# Preserve the original prompt and provenance on regeneration.
if (root/'artwork.json').exists():
    provenance=json.loads((root/'artwork.json').read_text())
    provenance['sha256']=hashlib.sha256((root/'sprites.png').read_bytes()).hexdigest()
    (root/'artwork.json').write_text(json.dumps(provenance,indent=2)+'\n')
print('Packed sprites:',(root/'sprites.h').stat().st_size,'bytes of C source')
