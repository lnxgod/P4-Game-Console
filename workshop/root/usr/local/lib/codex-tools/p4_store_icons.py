"""Bounded optional Store previews from the cartridge's actual .p4icon artwork.

This parser is not a substitute for the release/game ELF verification gate.
It never executes ELF and returns no preview for malformed layouts or artwork.
Wire format: 16 RGB565 LE colors + 48x32 indices, high nibble first (800 B).
"""
from collections import Counter
import hashlib
import struct

SOURCE_BYTES = 16 + 512 + 128*72
ICON_BYTES = 32 + 48*32//2
VERSION = 1


def _part(data, offset, size):
    if not 0 <= offset <= len(data) or not 0 <= size <= len(data)-offset:
        raise ValueError('Out-of-range icon data.')
    return data[offset:offset+size]


def _u16(data, offset):
    return struct.unpack('<H', _part(data, offset, 2))[0]


def _u32(data, offset):
    return struct.unpack('<I', _part(data, offset, 4))[0]


def _artwork(cart):
    if (not isinstance(cart, bytes) or not 256 < len(cart) <= 512*1024 or cart[:8] != b'P4GAME1\0'
            or _u32(cart,8) != 256 or _u32(cart,12) != len(cart) or _u32(cart,16) != 256
            or _u32(cart,20) != len(cart)-256 or cart[48:80] != hashlib.sha256(cart[256:]).digest()):
        raise ValueError('Invalid cartridge envelope.')
    elf=cart[256:]
    if (len(elf)<52 or elf[:7]!=b'\x7fELF\x01\x01\x01' or _u16(elf,16)!=3 or _u16(elf,18)!=243
            or _u32(elf,20)!=1 or _u16(elf,40)!=52 or _u16(elf,42)!=32 or _u16(elf,46)!=40):
        raise ValueError('Unsupported ELF header.')
    ph,sh,count,names=_u32(elf,28),_u32(elf,32),_u16(elf,48),_u16(elf,50)
    phcount=_u16(elf,44)
    if not 1<=phcount<=12 or not 1<=count<=96 or names>=count:
        raise ValueError('Invalid ELF table.')
    _part(elf,ph,phcount*32);_part(elf,sh,count*40)
    for n in range(phcount):
        p=ph+n*32;offset,size,memory=_u32(elf,p+4),_u32(elf,p+16),_u32(elf,p+20)
        if size>memory:raise ValueError('Invalid segment.')
        _part(elf,offset,size)
    headers=[struct.unpack('<10I',_part(elf,sh+n*40,40)) for n in range(count)]
    strings=headers[names]
    if strings[1]!=3:raise ValueError('No section string table.')
    names=_part(elf,strings[4],strings[5]);icon=None
    for h in headers:
        name,kind,flags,_,offset,size,*_=h
        if kind!=8:_part(elf,offset,size)
        if name>=len(names):raise ValueError('Invalid section name.')
        end=names.find(b'\0',name)
        if end<0:raise ValueError('Unterminated section name.')
        if names[name:end]!=b'.p4icon':continue
        if icon is not None or kind!=1 or flags!=0 or size!=SOURCE_BYTES:
            raise ValueError('Invalid icon section.')
        icon=_part(elf,offset,size)
    if icon is None:return None
    if icon[:8]!=b'P4ICON1\0' or _u16(icon,8)!=128 or _u16(icon,10)!=72 or _u32(icon,12)!=1:
        raise ValueError('Invalid artwork format.')
    return icon


def _rgb(color):
    return ((color>>11)*255//31, ((color>>5)&63)*255//63, (color&31)*255//31)


def _palette(colors):
    """Small weighted median cut; deterministic and no image-library dependency."""
    counts=Counter(colors);boxes=[list(counts)]
    def extent(box):
        triples=[_rgb(c) for c in box]
        widths=[max(c[n] for c in triples)-min(c[n] for c in triples) for n in range(3)]
        axis=max(range(3),key=lambda n:widths[n])
        return widths[axis],axis
    while len(boxes)<16:
        eligible=[(extent(box)[0]*sum(counts[c] for c in box),i) for i,box in enumerate(boxes) if len(box)>1]
        if not eligible:break
        _,index=max(eligible);box=boxes.pop(index);axis=extent(box)[1]
        box.sort(key=lambda c:(_rgb(c)[axis],c));half=sum(counts[c] for c in box)/2;sofar=0;split=1
        for j,c in enumerate(box[:-1],1):
            sofar+=counts[c];split=j
            if sofar>=half:break
        boxes.extend((box[:split],box[split:]))
    palette=[]
    for box in boxes:
        total=sum(counts[c] for c in box)
        r,g,b=[sum(_rgb(c)[n]*counts[c] for c in box)//total for n in range(3)]
        palette.append(((r*31+127)//255)<<11 | ((g*63+127)//255)<<5 | (b*31+127)//255)
    return palette


def compact_icon(cart):
    try:
        icon=_artwork(cart)
        if icon is None:return None
        palette=struct.unpack('<256H',icon[16:528]);pixels=icon[528:]
        # Center crop 128x72 to108x72, then nearest-neighbor sample to48x32.
        colors=[palette[pixels[(((2*y+1)*72)//64)*128 + 10 + ((2*x+1)*108)//96]]
                for y in range(32) for x in range(48)]
        small=_palette(colors);rgb=[_rgb(c) for c in small]
        mapping={c:min(range(len(small)),key=lambda n:sum((a-b)**2 for a,b in zip(_rgb(c),rgb[n]))) for c in set(colors)}
        packed=bytes((mapping[colors[n]]<<4)|mapping[colors[n+1]] for n in range(0,len(colors),2))
        result=struct.pack('<16H',*(small+[0]*(16-len(small))))+packed
        return result if len(result)==ICON_BYTES else None
    except (ValueError,TypeError,struct.error,IndexError,OverflowError):
        return None
