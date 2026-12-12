"""Durable per-project USB installs for the Weekend game library."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid

import device_send
import device_setup

WORKER = Path(__file__).resolve()
HEX = re.compile('[a-f0-9]{64}')
POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix='handheld-identify')
CACHE = {}
CACHE_LOCK = threading.Lock()
# The same port can become ready as soon as a child opens the Games menu.
# Rate-limit repeated requests, but recheck by the second 7-second monitor tick.
PROBE_TTL = 12
require = device_send.require


def request_uuid(value):
    try:
        parsed = str(uuid.UUID(value))
    except (TypeError, ValueError, AttributeError):
        parsed = None
    require(parsed and parsed == value, 'Choose Install again for this game.')
    return parsed


def directory():
    device_send.STATE.mkdir(parents=True, mode=0o700, exist_ok=True)
    require(not device_send.STATE.is_symlink() and device_send.STATE.stat().st_uid == os.getuid()
            and not device_send.STATE.stat().st_mode & 0o077,'The private USB folder needs instructor attention.')
    folder = device_send.STATE / 'weekend'
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    require(not folder.is_symlink() and folder.stat().st_uid == os.getuid()
            and not folder.stat().st_mode & 0o077,'The private install folder needs instructor attention.')
    return folder


def store(path, data):
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as f:
        try:
            json.dump(data,f)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            Path(f.name).unlink(missing_ok=True)
            raise
    os.replace(f.name,path)


def stored(path):
    try:
        return json.loads(device_send.read_bounded(path,32768))
    except FileNotFoundError:
        return None


@contextmanager
def serialized(folder):
    with (folder/'install.lock').open('a+b') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        yield


def run_probe(target, port, identity):
    try:
        result=subprocess.run([str(device_setup.PYTHON),str(WORKER),'--probe',target,port,identity],
            capture_output=True,timeout=4,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        reply=json.loads(result.stdout) if result.returncode==0 and len(result.stdout)<1024 else {}
        if reply.get('autoEligible') is True:
            return reply
    except (OSError,ValueError,subprocess.TimeoutExpired):
        pass
    return {'autoEligible':False,'message':'Open the Games menu on your handheld, then check its USB connection.'}


def ports(progress, state, body):
    from core2_mission import target_device
    target=target_device(state)
    options,identify,_,_=device_send.transfer_tools(target)
    linked=[]
    for item in options():
        try:
            linked.append((item,(target,item['port'],identify(item['port']))))
        except (OSError,ValueError):
            continue
    pending=[]
    with CACHE_LOCK:
        now=time.monotonic()
        keys={k for _,k in linked}
        for k in list(CACHE):
            if k[0]==target and k not in keys: del CACHE[k]
        busy=device_send.active_work() or device_setup.active_work()
        for item,key in linked:
            old=CACHE.get(key)
            if old and old[0].done() and now-old[1]>=PROBE_TTL:
                old=None
            if not old and not busy:
                old=(POOL.submit(run_probe,*key),now);CACHE[key]=old
            pending.append((item,key,old[0] if old else None))
    futures=[f for _,_,f in pending if f is not None]
    if futures:wait(futures,timeout=.85)
    choices=[]
    for item,(_,port,identity),future in pending:
        result=future.result() if future is not None and future.done() else {'autoEligible':False,'probing':not busy}
        choices.append({'port':port,'label':item.get('label',port),'identity':identity,'portIdentity':identity,**result})
    return {'targetDevice':target,'ports':choices,'busy':busy,'probing':any(p.get('probing') for p in choices)}


def bound(progress, state, body):
    from core2_mission import target_device
    creation=request_uuid(body['creationId'])
    intent=state.get('intent') or {}
    digest=(state.get('build') or {}).get('sourceHash')
    require(state.get('weekendEvent') is True and progress.studio_creation_id==creation and
            state.get('studioCreationId',creation)==creation and intent.get('confirmed') is True and
            digest==body['sourceHash'] and isinstance(digest,str) and HEX.fullmatch(digest),
            'This game changed. Open its checked version before installing.')
    return {'creationId':creation,'intentId':request_uuid(intent['id']),'sourceHash':digest,
            'targetDevice':target_device(state),'requestId':request_uuid(body['requestId']),
            'port':body['port'],'portIdentity':body['portIdentity']}


def state_for(meta):
    path=directory()/meta['requestId']
    report=stored(path/'result.json')
    if report is None:
        report={'phase':'preparing','percent':0,'message':'Preparing your checked game…'}
    phase=report['phase']
    if phase not in ('failed','complete'):
        if time.time()-meta['authorizedAt']>4 and not running(meta):
            phase='failed'
            report={'phase':phase,'message':'The install was interrupted. Reconnect the handheld and choose Install again.'}
    return {**report,'busy':phase not in ('complete','failed'),'requestId':meta['requestId'],
            'operationId':meta['operationId'],'sourceHash':meta['sourceHash'],'targetDevice':meta['targetDevice']}


def running(meta):
    request=directory()/meta['requestId']/(meta['operationId']+'.request.json')
    for path in Path('/proc').glob('[0-9]*/cmdline'):
        try:
            argv=path.read_bytes().split(b'\0')
            if os.fsencode(WORKER) in argv and os.fsencode(request) in argv:return True
        except OSError: pass
    return False


def status(row, body):
    creation=row['id']
    rid=body.get('requestId')
    root=directory()
    meta=None
    if rid:
        meta=stored(root/request_uuid(rid)/'job.json')
    else:
        matches=(stored(p) for p in root.glob('[0-9a-f]*/job.json'))
        meta=max((m for m in matches if m and m['creationId']==creation and m['sourceHash']==body['sourceHash']),
                 key=lambda m:m['authorizedAt'],default=None)
    if meta:
        require(meta['creationId']==creation and meta['sourceHash']==body['sourceHash'],'This install belongs to a different saved game.')
        return state_for(meta)
    return {'phase':'idle','busy':False,'message':'Your game is ready to install.','requestId':rid}


def enqueue(meta, records, project):
    root=directory()
    job=root/meta['requestId']
    staging=Path(tempfile.mkdtemp(prefix='.preparing-',dir=root))
    try:
        files=[]
        for r in records:
            require(Path(r['name']).name==r['name'],'The game has an invalid file name.')
            (staging/r['name']).write_bytes(r['data'])
            files.append({k:v for k,v in r.items() if k!='data'})
        meta={**meta,'expectedGame':project.name,'files':files,'operationId':secrets.token_hex(12),'authorizedAt':time.time()}
        store(staging/'job.json',meta)
        request=job/(meta['operationId']+'.request.json')
        store(staging/request.name,{**meta,'requestToken':secrets.token_hex(24),'expiresAt':meta['authorizedAt']+600})
        staging.rename(job)
        subprocess.Popen([str(device_setup.INHIBITOR),'--what=sleep:idle:shutdown:handle-lid-switch','--mode=block',
            '--who=Game Workshop','--why=Installing a checked game',str(device_setup.PYTHON),str(WORKER),str(request)],
            stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
    except BaseException:
        if (job/'job.json').exists():
            store(job/'result.json',{'phase':'failed','message':'The USB install could not start. Choose Install again.'})
        raise
    finally:
        if staging.exists():shutil.rmtree(staging)
    return state_for(meta)


def install(progress,state,body):
    meta=bound(progress,state,body)
    root=directory()
    with serialized(root), device_send.LOCK:
        old=stored(root/meta['requestId']/'job.json')
        if old:
            require(all(old.get(k)==v for k,v in meta.items()),'This request already belongs to a different game or device.')
            return state_for(old)
        require(not device_send.active_work() and not device_setup.active_work(),'A USB operation is already running.')
        recent=(stored(p) for p in root.glob('[0-9a-f]*/job.json'))
        for active in recent:
            if active and state_for(active)['busy']:raise ValueError('Another game is being installed. Keep its cable connected.')
        options,identify,artifacts,_=device_send.transfer_tools(meta['targetDevice'])
        require(any(v['port']==meta['port'] for v in options()) and identify(meta['port'])==meta['portIdentity'],
                'The handheld changed. Choose its current USB connection.')
        with progress.build_lock():
            actual,records=artifacts(progress)
            require(bound(progress,actual,body)==meta,'The selected game changed before its install.')
            project=progress.game_dir(actual)
            if meta['targetDevice']=='core2-faces':
                require(len(records)==1 and (records[0].get('switcherGame') or {}).get('id')==project.name,
                        'Rebuild this game for the Core2 Games library.')
            return enqueue(meta,records,project)


def historical(progress, meta, name, sha, title=None):
    # Trust previous checks for this project, including pre-Weekend-Store installations.
    import core2_flash
    from core2_switcher_usb import manifest_for
    root=directory()
    for entry in root.glob('[0-9a-f]*/job.json'):
        old=stored(entry)
        if not old or old['creationId']!=meta['creationId']:continue
        proof=stored(entry.parent/'result.json') or {}
        if proof.get('checksumVerified') and proof.get('digests',{}).get(name)==sha:
            if title is None:return True
            for f in old['files']:
                game=f.get('switcherGame') or {}
                raw=game.get('title')
                if game.get('id')==name and isinstance(raw,str) and raw.strip() and core2_flash.menu_title(raw)==title:
                    return True
    base=progress.directory/'mission-builds'
    candidates=(base.glob('firmware/*/*/game/game.json') if meta['targetDevice']=='core2-faces' else base.glob('*/game/game.json'))
    from itertools import chain
    for info in chain(candidates,base.glob('*/game/game.json') if meta['targetDevice']=='core2-faces' else ()):
        try:
            snapshot=info.parent.parent
            if not HEX.fullmatch(snapshot.name) or not snapshot.resolve().is_relative_to(base.resolve()):continue
            if device_send.read_bounded(info.parent/'.mission-one',100).decode()!=progress.read()['learnerId']:continue
            if meta['targetDevice']=='core2-faces':
                desc=json.loads(device_send.read_bounded(info,4096))
                if desc.get('id')!=name or core2_flash.menu_title(desc.get('title'))!=title:continue
                fw=device_send.read_bounded(snapshot/core2_flash.NAME,core2_flash.LIMIT)
                if snapshot.parent.parent == base/'firmware' and hashlib.sha256(fw).hexdigest()!=snapshot.parent.name:continue
                if manifest_for(core2_flash.regions(fw)[-1][1],name,title)['sha256']==sha:return True
            else:
                record=next((r for r in meta['files'] if r['name']==name),None)
                if record:
                    for suffix in snapshot.glob('*.'+record['kind'].upper()):
                        if hashlib.sha256(device_send.read_bounded(suffix,8*1024*1024)).hexdigest()==sha:return True
        except (OSError,ValueError,KeyError):continue
    return False


def worker(path):
    import device_setup_worker
    import weekend_install_transfer as transfer
    from missions import Progress
    meta=device_setup_worker.take_request(path)
    job=directory()/meta['requestId']
    require(path.parent==job and all(meta[k]==v for k,v in stored(job/'job.json').items()),'The install request changed.')
    result=job/'result.json'
    def emit(phase,percent,message): store(result,dict(phase=phase,percent=percent,message=message))
    def timeout(*_):raise TimeoutError('The USB install timed out. Open the Games menu and try again.')
    signal.signal(signal.SIGALRM,timeout);signal.alarm(560)
    try:
        p=Progress()
        from weekend_delivery import writer_idle
        options,identity,_,_=device_send.transfer_tools(meta['targetDevice'])
        def guard():
            device_setup_worker.fresh_request(meta)
            p.assert_current()
            state=p.read()
            require(p.studio_creation_id==meta['creationId'] and (state.get('intent') or {}).get('id')==meta['intentId'] and
                    (state.get('build') or {}).get('sourceHash')==meta['sourceHash'] and p.source_hash(state)==meta['sourceHash'],
                    'The saved game changed before its transfer. Install the new checked version.')
            require(writer_idle(state),'The writer is finishing this game. Check again before installing.')
            require(identity(meta['port'])==meta['portIdentity'],'The handheld was unplugged or changed.')
        guard()
        records=[]
        for item in meta['files']:
            data=device_send.read_bounded(job/item['name'],8*1024*1024)
            require(len(data)==item['bytes'] and hashlib.sha256(data).hexdigest()==item['sha256'],'Your staged game changed. Check and install again.')
            records.append({**item,'data':data})
        def known(name,sha,title=None):return historical(p,meta,name,sha,title)
        emit('checking',8,'Checking the USB handheld and its game library…')
        with transfer.connection(meta['port']) as board:
            guard()
            if meta['targetDevice']=='core2-faces':
                sha,wrote=transfer.install_core2(board,records[0],known,emit,guard)
                hashes={meta['expectedGame']:sha}
            else:
                sha,wrote=transfer.install_p4(board,records,known,emit,guard)
                hashes={r['name']:r['sha256'] for r in records}
            require(identity(meta['port'])==meta['portIdentity'],'The handheld changed before the final check.')
        store(result,{'phase':'complete','percent':100,'checksumVerified':True,'sha256':sha,'digests':hashes,
                      'game':meta['expectedGame'],'alreadyInstalled':not wrote,
                      'message':'Your game is installed and ready to play.' if wrote else 'This version is already on your handheld.'})
    except Exception as exc:
        store(result,{'phase':'failed','message':str(exc)[:240] if isinstance(exc,(ValueError,TimeoutError)) else
                     'The handheld did not confirm the install. Check its cable and open its Games menu.'})
        return 1
    finally:
        signal.alarm(0)
        # The checked snapshot remains the source of truth. Keep receipts, release USB staging bytes.
        for item in meta['files']:
            if Path(item['name']).name == item['name']:
                (job/item['name']).unlink(missing_ok=True)
    return 0


if __name__=='__main__':
    if len(sys.argv)==5 and sys.argv[1]=='--probe':
        import weekend_install_transfer as transfer
        target,port,identity=sys.argv[2:]
        try:
            identify=device_send.transfer_tools(target)[1]
            require(identify(port)==identity,'The handheld changed.')
            result=transfer.probe(target,port)
            require(identify(port)==identity,'The handheld changed.')
            print(json.dumps(result))
        except Exception:sys.exit(1)
    elif len(sys.argv)==2:sys.exit(worker(Path(sys.argv[1])))
    else:sys.exit(2)
