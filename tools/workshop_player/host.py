"""Bounded, disposable, non-networked playback of checked Workshop builds."""
import base64
import hashlib
import json
import os
import re
import secrets
import selectors
import shutil
import struct
import subprocess
import threading
import time

IMAGE = 'gamechangers-workshop-player:v1'
DIMENSIONS = {'tab5':(768,480), 'core2-faces':(320,240)}
SOURCE = re.compile(r'(?:[\w-]{1,48}/){0,5}[\w.-]{1,72}\.(?:cpp|hpp|h|inc|c)',re.ASCII)
SLOTS = threading.BoundedSemaphore(2)


class GameError(Exception):
    """A message suitable for an instructor. Never include tool output."""


def tools_path():
    return shutil.which('docker') or next((p for p in ('/usr/local/bin/docker','/opt/homebrew/bin/docker',
        '/Applications/Docker.app/Contents/Resources/bin/docker') if os.access(p,os.X_OK)), 'docker')


def package(device, files, flashing=False):
    """Accept only the minimum game format for the requested target and operation."""
    if device not in DIMENSIONS or not isinstance(files,dict) or not 1 <= len(files) <= 128:
        raise ValueError()
    raw = {key:base64.b64decode(value,validate=True) for key,value in files.items()}
    if device == 'core2-faces':
        if flashing:
            data = raw['core2-firmware.bin']
            if (set(raw) != {'core2-firmware.bin','game.json'} or len(raw['game.json']) > 4096
                    or not 0x10070 < len(data) <= 0x110000 or data[0x10050:0x10070].rstrip(b'\0') != b'core2_switcher_game'):
                raise GameError('This game needs a new check for the Core2 Games menu.')
        elif ('game.cpp' not in raw or not all(SOURCE.fullmatch(n) for n in raw)
              or sum(map(len,raw.values())) > 4*1024*1024):
            raise ValueError()
    else:
        cart, = [key for key in raw if re.fullmatch(r'[A-Za-z0-9_-]{1,40}\.P4G',key)]
        res = cart[:-4]+'.P4R'
        data = raw[cart]
        if (set(raw)-{cart,res} or not 256 < len(data) <= 524288 or data[:8] != b'P4GAME1\0'
                or struct.unpack_from('<6I',data,8) != (256,len(data),256,len(data)-256,1,1)
                or hashlib.sha256(data[256:]).digest()!=data[48:80]):
            raise ValueError()
        if res in raw:
            blob = raw[res]
            if (not 128 < len(blob) <= 8388608 or blob[:8] != b'P4RES01\0' or blob[64:112] != data[80:128]
                    or hashlib.sha256(blob[128:]).digest()!=blob[32:64]):
                raise ValueError()
        if not flashing:
            files = {'game'+key[-4:]:value for key,value in files.items()}
    return {'device':device,'files':files}


class Player:
    """One game, one instructor session. Stdout only carries bounded binary frames."""
    def __init__(self, game):
        self.width,self.height = DIMENSIONS[game['device']]
        self.lock = threading.Lock()
        self.proc = None
        self.name = 'gc-play-'+secrets.token_hex(12)
        self.docker = tools_path()
        if not SLOTS.acquire(blocking=False):
            raise GameError('Close another game and try again.')
        try:
            args = [self.docker,'run','--rm','-i','--pull=never','--name',self.name,
                    '--read-only','--network=none','--cap-drop=ALL','--security-opt=no-new-privileges',
                    '--user=65534:65534','--memory=384m','--memory-swap=384m','--cpus=1','--pids-limit=32',
                    '--ulimit','core=0:0','--ulimit','fsize=16777216:16777216',
                    '--log-driver=none','--tmpfs=/tmp:rw,nosuid,nodev,exec,size=64m',IMAGE]
            self.proc = subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                         bufsize=0,start_new_session=True)
            # Wait for the genuine first frame. Never report a static screenshot as a launched game.
            self.last = time.monotonic()
            self.first = self.exchange(json.dumps(game,separators=(',',':')).encode()+b'\n',30)
            self.last = time.monotonic()
        except BaseException as error:
            self.close()
            if not isinstance(error,Exception):
                raise
            raise GameError('The game did not start. Check Docker and the Workshop player image, then retry.') from error

    def exchange(self, data, timeout):
        limit = time.monotonic()+timeout
        with selectors.DefaultSelector() as selector:
            def ready():
                if not selector.select(max(0,limit-time.monotonic())):
                    raise TimeoutError()
            fd = self.proc.stdin.fileno()
            os.set_blocking(fd,False)
            selector.register(fd,selectors.EVENT_WRITE)
            pending = memoryview(data)
            while pending:
                ready()
                pending = pending[os.write(fd,pending[:65536]):]
            selector.unregister(fd)
            fd = self.proc.stdout.fileno()
            selector.register(fd,selectors.EVENT_READ)
            packet = bytearray()
            length = 4
            while len(packet) < length:
                ready()
                chunk = os.read(fd,min(262144,length-len(packet)))
                if not chunk:
                    raise EOFError()
                packet.extend(chunk)
                if len(packet) == 4:
                    tones,frames = struct.unpack('<HH',packet)
                    if tones > 16 or frames > 2048:
                        raise ValueError()
                    length += tones*8 + frames*4 + self.width*self.height*2
            return bytes(packet)

    def frame(self, sample):
        if (not isinstance(sample,list) or len(sample)!=5 or
                not all(type(x) is int and 0 <= x <= high for x, high in zip(sample,(255,1,319,199,100)))
                or not sample[-1]):
            raise ValueError()
        with self.lock:
            if self.first is not None:
                first,self.first = self.first,None
                return first
            if self.proc is None:
                raise GameError('The player has closed. Press Play to start again.')
            self.last = time.monotonic()
            try:
                return self.exchange(struct.pack('<BBHHH',*sample),4)
            except (OSError,EOFError,ValueError) as error:
                raise GameError('Game ended. Choose Restart to play again.') from error

    def close(self):
        with self.lock:
            if getattr(self,'closed',False):
                return
            self.closed = True
            try:
                if self.proc is None:
                    return
                p,self.proc = self.proc,None
                p.stdin.close()
                p.stdout.close()
                try:
                    p.wait(timeout=.8)
                except subprocess.TimeoutExpired:
                    try:
                        subprocess.run([self.docker,'rm','-f',self.name],stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL,timeout=3)
                    except (OSError,subprocess.TimeoutExpired):
                        pass
                    if p.poll() is None:
                        p.kill()
                    p.wait(timeout=2)
            finally:
                SLOTS.release()
