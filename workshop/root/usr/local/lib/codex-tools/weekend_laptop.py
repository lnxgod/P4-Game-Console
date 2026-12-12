"""Native laptop workshop: skill-guided authoring and local browser play."""
from collections import OrderedDict
from http.client import HTTPConnection, HTTPException
from http.server import ThreadingHTTPServer
from pathlib import Path
import fcntl
import hashlib
import json
import os
import re
import sys
import threading
import time
from urllib.parse import parse_qs, urlsplit

import weekend_author
import weekend_booth
from weekend_play_assets import FILES as PLAY_FILES

FILES = {'/': ('devices.html','text/html; charset=utf-8'),
         '/laptop.js': ('laptop.js','text/javascript'), '/laptop.css':('laptop.css','text/css'),
         **PLAY_FILES}
# Native Weekend admission and the keyboard writer share this advisory lock.
# Keep the file in place. The OS releases the lock even on a service restart.
WRITER_PATH = Path('/config/.codex/weekend-writer.lock')
BUSY = (429, {'error':'Another game is still building. Your plan is saved. Try again when it finishes.'})
# This in-process mutex only protects snapshots and receipts, never I/O.
BUILD_LOCK = threading.Lock()
ACTIVE = {}
COMPLETED = OrderedDict()
CACHE_SECONDS = 900
CALL_ID = re.compile(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}')

def expire_receipts():
    now = time.monotonic()
    while COMPLETED and next(iter(COMPLETED.values()))[0] <= now:
        COMPLETED.popitem(last=False)


def status(job):
    return {'phase':job['phase'], 'elapsedMs':round((time.monotonic()-job['start'])*1000)}


def build_game(body, source, resume):
    call = body.get('callId',object())  # Legacy manual plans have no reusable receipt.
    with BUILD_LOCK:
        expire_receipts()
        cached = COMPLETED.get(call)
        if call in ACTIVE:
            return 202, status(ACTIVE[call])
        if not cached:
            if resume:
                return 410, {'error':'This build stopped. Your plan is saved. Try building it again.'}
            if ACTIVE:
                return BUSY
            ACTIVE[call] = {'phase':'opening','start':time.monotonic()}

    def progress(phase):
        with BUILD_LOCK:
            ACTIVE[call]['phase']=phase

    fd=None
    receipt={}
    try:
        if not cached and (WRITER_PATH.parent.is_dir() or Path('/config').exists()):
            try:
                fd=os.open(WRITER_PATH,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                # A signed handheld handoff releases its gate while Codex runs.
                # Inspect its selected project while still holding the same gate.
                code,library=weekend_booth.native_call('game-list',{})
                if code!=200 or not isinstance(library.get('games'),list):
                    raise ValueError('Workshop is unavailable.')
                if any(g.get('selected') and g.get('phase') in ('queued','building','checking')
                       for g in library['games']):
                    return BUSY
            except BlockingIOError:
                return BUSY
            except (OSError,HTTPException,AttributeError,ValueError):
                return 503, {'error':'Workshop could not check the game builder. Your plan is saved. Try again.'}
        if 'callId' in body:
            # Check the native plan on every result read, even after a lost response.
            try:
                code,receipt=weekend_booth.native_call('open-plan',{k:body[k] for k in ('callId','idea','twist','title') if k in body})
                if code==429:
                    return BUSY
                if code in (400,404,409,410):
                    return 409, {'error':'That game interview has ended. Talk to your helper again.'}
                if code!=200:
                    raise ValueError('Workshop is unavailable.')
                fingerprint=hashlib.sha256(json.dumps(receipt,sort_keys=True,separators=(',',':')).encode()).digest()
                if cached:
                    if cached[1]!=fingerprint:
                        return 409, {'error':'This interview belongs to a different game plan.'}
                    return 200, cached[2]
                if 'remix' in receipt:
                    source['remix']=weekend_booth.weekend_brief.checked_remix('laptop',receipt['remix'])
                source['brief']={k:v for k,v in receipt.items() if k not in ('remix','creatorFirstName')}
            except (OSError,ValueError,HTTPException):
                return 503, {'error':'Your game could not reach Workshop. Try the build again.'}

        try:
            from weekend_original import author
            result=author(body['idea'].strip(),body['twist'].strip(),target='laptop',progress=progress,**source)
        except weekend_author.RemixNeedsChange as error:
            return 422, {'error':str(error)}
        except weekend_author.AuthorUnavailable as error:
            return 503, {'error':str(error)}
        except (OSError,RuntimeError,ValueError) as error:
            print('Laptop authoring:',type(error).__name__,flush=True)
            return 503, {'error':'The game could not finish. Your ideas are ready to try again.'}

        # A creator credit stays on this laptop. Never put it in the recipe,
        # title, shared class store payload, or game generation request.
        creator=receipt.get('creatorFirstName')
        if isinstance(creator,str) and creator.strip():
            result={**result,'creatorFirstName':creator.strip()[:32]}
        if 'callId' in body:
            with BUILD_LOCK:
                COMPLETED[call]=(time.monotonic()+CACHE_SECONDS,fingerprint,result)
                if len(COMPLETED)>24:
                    COMPLETED.popitem(last=False)
        return 200, result
    finally:
        if fd is not None:
            os.close(fd)
        if not cached:
            with BUILD_LOCK:
                ACTIVE.pop(call,None)


def asset_path(relative):
    return weekend_booth.WEB/relative


class Laptop(weekend_booth.Handler):
    def do_GET(self):
        address=urlsplit(self.path)
        item=FILES.get(address.path)
        if address.path == '/':
            target = parse_qs(address.query).get('target', [''])[0]
            if target in weekend_booth.weekend_brief.CONSOLES:
                return super().do_GET()
            if target == 'laptop':
                item = ('laptop.html', 'text/html; charset=utf-8')
        if item:
            file=asset_path(item[0])
            if file.is_file():
                return self.send_data(200,item[1],file.read_bytes())
            return self.reply(404,{'error':'This game asset is unavailable.'})
        return super().do_GET()

    def do_POST(self):
        if self.path not in ('/api/laptop-game','/api/laptop-game/status','/api/share-browser'):
            return super().do_POST()
        origin=urlsplit(self.headers.get('Origin',''))
        if (not self.local_station() or origin.scheme!='http' or origin.netloc!=self.headers.get('Host')
                or self.headers.get('X-Weekend-Action')!='1'):
            return self.reply(403,{'error':'Open Weekend Arcade on this laptop.'})
        size=self.headers.get('Content-Length','')
        limit=24576 if self.path=='/api/share-browser' else 4096
        if self.headers.get_content_type()!='application/json' or not re.fullmatch(r'[0-9]{1,5}',size) or not 1<=int(size)<=limit:
            return self.reply(400,{'error':'Give your game two short ideas.'})
        try:
            body=json.loads(self.rfile.read(int(size)))
        except (ValueError,UnicodeError):
            return self.reply(400,{'error':'Give your game two short ideas.'})
        if self.path=='/api/share-browser':
            return self.share_game(body)
        if self.path=='/api/laptop-game/status':
            if (not isinstance(body,dict) or set(body)!={'callId'} or
                    not isinstance(body['callId'],str) or not CALL_ID.fullmatch(body['callId'])):
                return self.reply(400,{'error':'Choose a game first.'})
            # No interview text, source, tool outputs or credentials in this response.
            with BUILD_LOCK:
                expire_receipts()
                job=ACTIVE.get(body['callId'])
                snapshot=status(job) if job else {'phase':'ready' if body['callId'] in COMPLETED else 'unknown'}
            return self.reply(200,snapshot)
        self.note_request(body)
        self.game_target='laptop'
        if (not isinstance(body,dict) or not {'idea','twist','mode'} <= set(body) <= {'idea','twist','mode','callId','title'} or body['mode'] not in ('ai','starter','custom')
                or not all(isinstance(body[k],str) and 1<=len(body[k].strip())<=220 for k in ('idea','twist'))):
            return self.reply(400,{'error':'Add a game idea and a power or challenge.'})
        if body['mode']=='starter':
            return self.reply(409, {'error':'Refresh Weekend Arcade and choose Build It Now for a Codex game.'})
        source={}
        if body['mode']=='custom' and 'callId' not in body:
            return self.reply(409,{'error':'Finish talking to your helper about this game first.'})
        if 'title' in body:
            try:
                source['title']=weekend_booth.weekend_brief.checked_title('laptop',body['title'])
            except ValueError as error:
                return self.reply(400,{'error':str(error)})
        if 'callId' in body and (not isinstance(body['callId'],str) or not CALL_ID.fullmatch(body['callId'])):
            return self.reply(400,{'error':'Choose the game you interviewed about.'})
        self.reply(*build_game(body,source,self.headers.get('X-Weekend-Resume')=='1'))

    def share_game(self, body):
        if not isinstance(body,dict) or body.keys()!={'share','project','description','recipe'}:
            return self.reply(400,{'error':'Choose a saved game to share.'})
        # This one local route uses the Workshop's existing enrollment and store
        # checks. No browser credentials are copied or returned to the arcade.
        gateway=HTTPConnection('127.0.0.1',3001,timeout=18)
        try:
            gateway.request('POST','/flash/api/classroom-store/share-browser',json.dumps(body),{
                'Content-Type':'application/json','Origin':'http://127.0.0.1:3001','X-Codex-Action':'1'})
            response=gateway.getresponse()
            raw=response.read(16385)
            if len(raw)>16384:
                raise ValueError('Oversized store response')
            result=json.loads(raw)
            if not isinstance(result,dict):
                raise ValueError('Unexpected store response')
            if response.status in (200,201) and result.get('share')==body['share'] and result.get('platform')=='browser':
                return self.reply(response.status,{'share':body['share'],'platform':'browser'})
            if response.status in (400,401,403,404,409,429,503) and isinstance(result.get('error'),str):
                return self.reply(response.status,{'error':result['error'][:240]})
        except (OSError,ValueError,HTTPException):
            pass
        finally:
            gateway.close()
        return self.reply(503,{'error':'Connect to the class network to share your game. You can keep playing here.'})


def main():
    for asset,_ in FILES.values():
        if not asset_path(asset).is_file():
            raise FileNotFoundError(asset)
    for skill in weekend_author.SKILLS:
        weekend_author.read_skill(skill)
    if sys.argv[1:]==['--self-check']:
        print('Laptop game skills, artwork, and player are ready.')
        return
    with ThreadingHTTPServer(('127.0.0.1',int(os.environ.get('WEEKEND_PORT','3018'))),Laptop) as server:
        server.serve_forever()


if __name__=='__main__':
    main()
