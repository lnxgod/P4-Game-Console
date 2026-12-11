"""Instructor-only session and one-use game transfer controls."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import threading
import time

from .host import DIMENSIONS, GameError, Player, package

USB = Path(__file__).with_name('transfer.py')
# Match device_setup.PYTHON on the installed Linux Workshop. The system
# interpreter can enumerate sysfs but lacks the serial driver for transfers.
DEVICE_PYTHON = '/opt/espressif/python_env/idf5.5_py3.13_env/bin/python'
ID = re.compile(r'[a-f0-9]{32}')
SHA = re.compile(r'[a-f0-9]{64}')


def fields(value, *names):
    if not isinstance(value,dict) or set(value)!=set(names):
        raise ValueError('Invalid fields')


def source(game):
    device = game['device']
    if device not in DIMENSIONS:
        raise ValueError()
    if 'share' in game:
        fields(game,'device','share')
        if device != 'tab5' or not ID.fullmatch(game['share']):
            raise ValueError()
    else:
        fields(game,'device','station','ref')
        if not ID.fullmatch(game['station']) or not SHA.fullmatch(game['ref']):
            raise ValueError()
    return device


def retrieve(game, purpose, laptop, store):
    device = source(game)
    if 'share' in game:
        result = store(game['share'])
        row = result['game']
        raw = base64.b64decode(result['cartridge'],validate=True)
        if (row['share'] != game['share'] or len(raw) != row['bytes'] or
                hashlib.sha256(raw).hexdigest()!=row['sha256']):
            raise GameError('The store cartridge failed verification. Refresh the catalog.')
        files = {row['name']:result['cartridge']}
    else:
        result = laptop(game['station'],game['ref'],purpose)
        fields(result,'ref','device','files')
        if result['ref']!=game['ref'] or result['device']!=device:
            raise GameError('This project changed. Refresh Student games.')
        files = result['files']
    return package(device, files, purpose=='flash')


def usb_worker(fleet, target, device, request=None):
    if target == 'local':
        cmd = [sys.executable,'-I','-B',str(USB)]
    else:
        if not ID.fullmatch(target):
            raise ValueError()
        fp = '-'.join(target[i:i+4].upper() for i in (0,4,8))
        cmd = [sys.executable,'-B',str(fleet),'--via-broker','ssh',fp,
               DEVICE_PYTHON,'-I','-B','-c',USB.read_text()]
    cmd += [target,device,'install' if request else 'scan']
    # Keep game bytes off the command line. Bound peer output even on a broken SSH link.
    with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                          start_new_session=True,bufsize=0) as proc:
        def write():
            try:
                with proc.stdin:
                    if request:
                        data = memoryview(json.dumps(request,separators=(',',':')).encode())
                        while data:
                            data = data[proc.stdin.write(data):]
            except OSError:
                pass
        def kill():
            if proc.poll() is None:
                try: os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError: pass
        writer = threading.Thread(target=write,daemon=True)
        timer = threading.Timer(210 if request else 20,kill)
        timer.daemon = True
        timer.start()
        writer.start()
        try:
            output = bytearray()
            while len(output) <= 8192:
                block = proc.stdout.read(8193-len(output))
                if not block: break
                output.extend(block)
            if len(output)>8192 or proc.wait(timeout=2):
                raise GameError('No USB response. Check the connection and the handheld menu.')
            value = json.loads(output)
            if not isinstance(value,dict): raise ValueError()
            return value
        finally:
            timer.cancel()
            kill()
            writer.join(timeout=1)


class Service:
    def __init__(self, fleet):
        self.fleet = fleet
        self.lock = threading.RLock()
        self.players = {}
        self.selections = {}
        self.jobs = {}
        self.busy = False

    def expire(self, all_players=False):
        now = time.monotonic()
        with self.lock:
            stale = [self.players.pop(key) for key,player in list(self.players.items())
                     if all_players or now-player.last > 45]
            self.selections = {k:v for k,v in self.selections.items() if v[0]>now}
            self.jobs = {k:v for k,v in self.jobs.items() if v[0]>now}
        for player in stale:
            player.close()

    def authorized_frame(self, owner, request):
        # Only existing isolated local frames can use this very short lease.
        # USB, game reads, launches and other dashboard actions always reauthorize.
        with self.lock:
            player = self.players.get((owner,request.get('session'))) if isinstance(request,dict) else None
            return player is not None and time.monotonic()-player.authorized < 3

    def action(self, op, owner, request, laptop, store, fresh=True):
        if op == 'start':
            fields(request,'game')
            game = retrieve(request['game'],'play',laptop,store)
            player = Player(game)
            session = secrets.token_hex(16)
            player.authorized = time.monotonic()
            with self.lock:
                self.players[owner,session] = player
            return {'session':session,'width':player.width,'height':player.height}
        if op in ('frame','stop'):
            if op=='frame': fields(request,'session','input')
            else: fields(request,'session')
            key = owner,request['session']
            with self.lock:
                player = self.players.get(key)
                if player and fresh: player.authorized = time.monotonic()
            if op=='frame':
                if not player:
                    raise GameError('This play session ended. Press Restart to play again.')
                try:
                    return player.frame(request['input'])
                except GameError:
                    with self.lock:
                        self.players.pop(key,None)
                    player.close()
                    raise
            if player:
                with self.lock:
                    self.players.pop(key,None)
                player.close()
            return {'closed':True}
        if op=='ports':
            fields(request,'game','target')
            device = source(request['game'])
            target = request['target']
            result = usb_worker(self.fleet,target,device)
            if not isinstance(result.get('ports'),list) or len(result['ports'])>24:
                raise GameError('Unable to check USB. Check the Workshop USB tools and reconnect.')
            choices = []
            with self.lock:
                if len(self.selections) >= 256:
                    raise GameError('Please wait a moment and refresh USB.')
                for port in result['ports']:
                    fields(port,'id','name')
                    if not SHA.fullmatch(port['id']) or not re.fullmatch(r'(cu\.[\w.-]{1,96}|tty(?:USB|ACM)\d+)',port['name']):
                        raise ValueError()
                    key = secrets.token_hex(16)
                    self.selections[owner,key] = time.monotonic()+90,request['game'],target,port['id']
                    choices.append({'port':key,'name':port['name']})
            return {'ports':choices}
        if op=='flash':
            fields(request,'game','target','port')
            with self.lock:
                selected = self.selections.pop((owner,request['port']),None)
                if (not selected or selected[0]<time.monotonic() or
                        request['game']!=selected[1] or request['target']!=selected[2]):
                    raise GameError('USB selection changed or expired. Scan again.')
                if self.busy: raise GameError('Finish the current transfer first.')
                # Invalidate stale port pickers in other tabs. Never retry a write automatically.
                self.selections.clear()
                self.busy = True
                key = owner,secrets.token_hex(16)
                self.jobs[key] = (time.monotonic()+600,{'state':'checking'})
            threading.Thread(target=self._install,args=(key,selected,laptop,store),daemon=True).start()
            return {'job':key[1]}
        if op=='status':
            fields(request,'job')
            with self.lock:
                item = self.jobs.get((owner,request['job']))
                if not item: raise GameError('The transfer report expired. Check the device before retrying.')
                return item[1]
        raise ValueError()

    def _install(self, key, selected, laptop, store):
        _,game,target,port = selected
        outcome = {'state':'error','message':'Could not verify this install. Check the USB cable and handheld menu before retrying.'}
        try:
            data = retrieve(game,'flash',laptop,store)
            if time.monotonic()>selected[0]:
                raise GameError('USB selection expired. Scan again.')
            with self.lock:
                self.jobs[key] = (time.monotonic()+600,{'state':'sending'})
            files = data['files']
            if data['device']=='core2-faces':
                payload = base64.b64decode(files['core2-firmware.bin'])[0x10000:]
            else:
                payload = base64.b64decode(next(value for name,value in files.items() if name.endswith('.P4G')))
            digest = hashlib.sha256(payload).hexdigest()
            result = usb_worker(self.fleet,target,data['device'],{'port':port,'files':files})
            if result.get('verified')==digest and type(result.get('written')) is bool:
                outcome = {'state':'done','sha256':digest,'written':result['written']}
            elif result.get('failure') in ('occupied','full','busy','changed'):
                outcome['message'] = {
                    'occupied':'A different version is in that slot. It was preserved. Remove it on the handheld to replace it.',
                    'full':'Core2 Games is full. Free a slot on the handheld and scan again.',
                    'busy':'Close the serial monitor or browser USB connection and scan again.',
                    'changed':'The USB device changed. Scan again.'
                }[result['failure']]
        except GameError as error:
            outcome['message'] = str(error)
        except Exception:
            # No peer tracebacks, secrets or request bodies in the UI.
            pass
        finally:
            with self.lock:
                self.jobs[key] = time.monotonic()+600,outcome
                self.busy = False
