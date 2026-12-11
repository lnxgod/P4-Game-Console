"""Player container entry point. Never execute student inputs on the instructor host."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

BASE = 0x10000000
IMPORTS = {'memset', 'memcpy', 'memcmp', 'strcmp', 'free', 'calloc'}


def require(ok):
    if not ok:
        raise ValueError('Unsupported game format')


def relocate(elf, symbols):
    """Load only the little-endian ELF32 dynamic image used by native v1 carts."""
    require(elf[:7] == b'\x7fELF\1\1\1')
    kind, arch, version, entry, ph, sh, _, _, ps, pn, ss, sn, _ = struct.unpack_from('<HH5I6H', elf, 16)
    require((kind, arch, version, ps, ss) == (3,243,1,32,40) and 0 < pn <= 32 and 0 < sn <= 256)
    image, ranges = bytearray(), []
    for i in range(pn):
        typ, offset, address, _, size, mem, flags, _ = struct.unpack_from('<8I', elf, ph+i*ps)
        if typ != 1:
            continue
        end = address + mem
        require(size <= mem and offset+size <= len(elf) and end <= 2*1024*1024)
        require(all(end <= low or address >= high for low,high,_ in ranges))
        ranges.append((address,end,flags))
        if end > len(image):
            image.extend(bytes(end-len(image)))
        image[address:address+size] = elf[offset:offset+size]
    require(any(low <= entry < high and flags & 1 for low, high, flags in ranges))
    sections = [struct.unpack_from('<10I',elf,sh+i*ss) for i in range(sn)]

    def section(index, typ, stride):
        _, actual, _, _, pos, size, link, _, _, step = sections[index]
        require(typ == actual and pos+size <= len(elf) and step == stride and size % (step or 1) == 0)
        return elf[pos:pos+size], link

    left = 8192
    for i, header in enumerate(sections):
        require(header[1] != 9)  # REL (without explicit addend) is outside this ABI.
        if header[1] != 4:
            continue
        relocs, syms = section(i,4,12)
        table, names = section(syms,11,16)
        strings, _ = section(names,3,0)
        left -= len(relocs)//12
        require(left >= 0)
        for address, info, addend in struct.iter_unpack('<IIi',relocs):
            require(any(low <= address <= high-4 and flags & 2 for low,high,flags in ranges))
            typ, index = info & 255, info >> 8
            if typ == 3 and not index:  # R_RISCV_RELATIVE
                value = BASE + addend
            else:
                require(typ in (1,5) and index)
                name, value, _, _, _, defined = struct.unpack_from('<IIIBBH',table,16*index)
                if defined:
                    require(value < len(image))
                    value += BASE
                else:
                    end = strings.find(b'\0',name,name+32)
                    require(end > name)
                    value = symbols[strings[name:end].decode('ascii')]
                value += addend
            struct.pack_into('<I',image,address,value)
    return entry, image


def tab5(files):
    cart = files.pop('game.P4G')
    require(256 < len(cart) <= 524288 and cart[:8] == b'P4GAME1\0')
    require(struct.unpack_from('<6I',cart,8) == (256,len(cart),256,len(cart)-256,1,1))
    require(hashlib.sha256(cart[256:]).digest() == cart[48:80] and b'\0' in cart[80:128])
    resource = files.pop('game.P4R',b'')
    require(not files)
    if resource:
        require(128 < len(resource) <= 8*1024*1024 and resource[:8] == b'P4RES01\0')
        require(resource[64:112] == cart[80:128] and hashlib.sha256(resource[128:]).digest() == resource[32:64])
        resource = resource[128:]
    symbols = {intake[2]:int(intake[0],16) for line in Path('/symbols').read_text().splitlines()
               if len(intake := line.split()) == 3 and intake[2] in IMPORTS}
    entry, image = relocate(cart[256:], symbols)
    with open('/tmp/image','xb') as out:
        out.write(struct.pack('<III48s',entry,len(image),len(resource),cart[80:128]))
        out.write(image)
        out.write(resource)
    os.execl('/usr/bin/qemu-riscv32','qemu-riscv32','/bridge')


def core2(files):
    require('game.cpp' in files and len(files) <= 128 and sum(map(len,files.values())) <= 4*1024*1024)
    for name, data in files.items():
        require(re.fullmatch(r'(?:[\w-]{1,48}/){0,5}[\w.-]{1,72}\.(?:cpp|hpp|h|inc|c)',name,re.ASCII))
        path = Path(name)
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(data)
    subprocess.run(['/usr/bin/g++','-std=c++17','-O2','-I/','-I/tmp','/core2.cpp','game.cpp','-o','/tmp/player'],
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=20, check=True)
    os.execl('/tmp/player','player')


if __name__ == '__main__':
    raw = sys.stdin.buffer.readline(13_000_001)
    require(len(raw) <= 13_000_000 and raw.endswith(b'\n'))
    value = json.loads(raw)
    {'core2-faces':core2,'tab5':tab5}[value['device']](
        {k:base64.b64decode(v,validate=True) for k,v in value['files'].items()})
