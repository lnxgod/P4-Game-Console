"""Resume automatic delivery of newly approved Weekend builds on the native station."""
from contextlib import closing
import json
import os
import sqlite3
import threading
import time
import uuid

LOCK = threading.Lock()
WAKE = threading.Event()
THREAD = None
TERMINAL = {'complete','superseded','failed'}


def dbpath():
    from missions import STATE_DIR
    return STATE_DIR/'weekend-delivery.sqlite'


def enlist(creation, intent, target):
    path=dbpath()
    request=str(uuid.uuid5(uuid.UUID(intent),'Weekend automatic install'))
    with closing(sqlite3.connect(path,timeout=3)) as db, db:
        os.chmod(path,0o600)
        db.execute('CREATE TABLE IF NOT EXISTS jobs (request TEXT PRIMARY KEY, creation TEXT NOT NULL, intent TEXT NOT NULL UNIQUE, target TEXT NOT NULL, phase TEXT NOT NULL, result TEXT NOT NULL)')
        db.execute("INSERT OR IGNORE INTO jobs VALUES (?,?,?,?,'waiting-for-build','{}')",(request,creation,intent,target))
    WAKE.set()


def entries(creation=None,intent=None, *, monitor=False):
    path=dbpath()
    if not path.is_file():
        return []
    sql='SELECT request,creation,intent,target,phase,result FROM jobs'
    params=[]
    if monitor:
        sql+=" WHERE phase='installing' OR (creation=? AND phase NOT IN ('complete','failed','superseded','choose-device'))"
        params=[creation]
    elif creation:
        sql+=' WHERE creation=? AND intent=?'
        params=[creation,intent]
    else:
        sql+=" WHERE phase NOT IN ('complete','failed','superseded') ORDER BY rowid DESC"
    from weekend_projects import read_database
    with read_database(path) as db:
        try: raw=db.execute(sql,params).fetchall()
        except sqlite3.OperationalError as e:
            if 'no such table' in str(e):return []
            raise
    return [dict(requestId=r,creationId=c,intentId=i,target=t,phase=p,**json.loads(s)) for r,c,i,t,p,s in raw]


def summary(creation,intent):
    if not intent:return None
    jobs=entries(creation,intent)
    if not jobs:return None
    job=jobs[0]
    return {k:job[k] for k in ('requestId','phase','sourceHash','message','percent','operationId','checksumVerified','sha256','probing') if k in job}


def writer_idle(state):
    """Check the selected thread on the native app server, including outstanding turn/start."""
    from voice_handoff import exchange, relay_paths
    thread = state.get('threadId')
    if not thread:
        return False
    observed = False
    for path in relay_paths():
        try:
            owner = exchange(path, {'action':'observe', 'threadId':thread}, timeout=1)
        except (OSError, ValueError):
            continue
        activity = owner.get('activity') or {}
        if owner.get('ready') is not False or activity.get('busy') is not False:
            return False
        if activity.get('blockingAttention') or (activity.get('available') and activity.get('requiresAttention')):
            return False
        if 'writerPending' in owner:
            if owner['writerPending'] is not False:
                return False
            observed |= bool(activity.get('available') or activity.get('savedThreadIdle'))
        else:
            # On a live point upgrade the loaded desktop can still be a 1.1.32
            # relay. Only a loaded, idle copy of this exact thread can attest
            # to a previously acknowledged writer. An empty desktop cannot.
            intent = state.get('intent') or {}
            acknowledged = (intent.get('delivery') or {}).get('status') == 'delivered'
            observed |= bool(activity.get('available') and acknowledged)
    return observed


def retarget(job, source):
    """A pending intent follows its newest checked source, with a fresh USB idempotency key."""
    request=str(uuid.uuid5(uuid.UUID(job['requestId']),source))
    saved={key:job[key] for key in ('port','portIdentity') if key in job}
    saved['sourceHash']=source
    with closing(sqlite3.connect(dbpath(),timeout=2)) as db,db:
        changed=db.execute("""UPDATE jobs SET request=?, phase='waiting-for-device', result=?
                              WHERE request=? AND phase=? AND json_extract(result,'$.sourceHash')=?""",
                           (request,json.dumps(saved),job['requestId'],job['phase'],job['sourceHash'])).rowcount
    if changed:
        return {**{k:job[k] for k in ('creationId','intentId','target')},
                'requestId':request,'phase':'waiting-for-device',**saved}
    return None


def update(job, phase, **values):
    saved={k:job[k] for k in ('sourceHash','port','portIdentity','message','percent','operationId','checksumVerified','sha256') if k in job}
    saved.update(values)
    if phase==job['phase'] and job.get('probing')==saved.get('probing') and all(job.get(k)==v for k,v in saved.items()):return True
    with closing(sqlite3.connect(dbpath(),timeout=2)) as db,db:
        return bool(db.execute('UPDATE jobs SET phase=?,result=? WHERE request=? AND phase=?',
                               (phase,json.dumps(saved),job['requestId'],job['phase'])).rowcount)


def reflect(job, receipt):
    phase=receipt.get('phase')
    if phase=='complete' and receipt.get('checksumVerified') is not True:
        phase='failed'
        receipt={**receipt,'message':'Installation could not be verified. Reconnect your console and try again.'}
    if phase not in TERMINAL:
        phase='installing'
    update(job,phase,**{k:receipt[k] for k in ('operationId','message','percent','checksumVerified','sha256') if k in receipt})


def manual(row,progress,state,body):
    import weekend_install
    if not writer_idle(state):
        raise ValueError('The writer is finishing this game. Check again in a moment.')
    jobs=entries(row['id'],(state.get('intent') or {}).get('id'))
    job=jobs[0] if jobs else None
    if job and job['phase'] not in TERMINAL and body['requestId']!=job['requestId']:
        raise ValueError('Use the current install for this game instead of starting a second transfer.')
    receipt=weekend_install.install(progress,state,body)
    if job and (job['phase']=='failed' or (job['phase'] not in TERMINAL and job['requestId']==body['requestId'])):
        # An explicit retry after a failed transfer has a new request ID. The
        # USB worker has validated it against this exact intent and device.
        # Discard any previous error/percent and watch the new receipt instead.
        values={key:body[key] for key in ('sourceHash','portIdentity','port')}
        with closing(sqlite3.connect(dbpath(),timeout=2)) as db,db:
            changed=db.execute("""UPDATE jobs SET request=?,phase='installing',result=?
                                  WHERE request=? AND phase=? AND intent=?""",
                               (body['requestId'],json.dumps(values),job['requestId'],job['phase'],job['intentId'])).rowcount
        if changed:
            reflect({**values,'phase':'installing','requestId':body['requestId']},receipt)
        WAKE.set()
    return receipt


def tick():
    import weekend_projects as projects
    if not dbpath().is_file():return
    selected=projects.rows(selected_only=True)
    current=selected[0] if selected else None
    for job in entries(current['id'] if current else None,monitor=True):
        try:
            if current and job['creationId']==current['id']:
                row=current
            else:
                archived=projects.rows(creation=job['creationId'])
                if not archived:continue
                row=archived[0]
            step(job,row)
        except (ValueError,OSError,sqlite3.Error):
            continue
        except Exception as error:
            # Keep other games and subsequent ticks available. Retain no game
            # titles, USB identifiers, transcript or private exception payload.
            print('weekend_delivery observation_error '+type(error).__name__,flush=True)


def step(job,row):
    import weekend_projects as projects
    import weekend_install
    body={'callId':row['handle'],'target':job['target'],'creationId':row['id'],'sourceHash':job.get('sourceHash'),'requestId':job['requestId']}
    if job['phase']=='installing':
        receipt=weekend_install.status(row,body)
        if receipt.get('phase') not in (None,'idle','not-started','unknown'):
            reflect(job,receipt)
            return
        # A process restart between journalling and asking USB must use
        # that same request ID and same enumerated port below.
    state=row['state']
    if (state.get('intent') or {}).get('id')!=job['intentId']:
        update(job,'superseded',message='A newer version was requested.')
        return
    if not row['selected']:return
    current=projects.result(row,include_delivery=False)
    # Writers may check, fix, and check again in the same turn. A failed
    # intermediate check must not permanently cancel its pending USB order.
    if current['phase'] not in ('ready','failed'):
        return
    rejected=current['phase']=='failed' and (state['intent'].get('delivery') or {}).get('status')=='failed'
    if not rejected and not writer_idle(state):
        return
    if current['phase']=='failed':
        update(job,'failed',message='The game needs a fix before it can be installed.')
        return
    source=current['sourceHash']
    if job.get('sourceHash') and source!=job['sourceHash']:
        job=retarget(job,source)
        if not job:return
        body['requestId']=job['requestId']
    body['sourceHash']=source
    p,state=projects.checked(row,source)
    inventory=weekend_install.ports(p,state,body)
    choices=inventory.get('ports',[])
    if inventory.get('probing') or any(c.get('probing') for c in choices):
        update(job,'waiting-for-device',sourceHash=source,probing=True,message='Checking which console is connected.')
        return
    eligible=[c for c in choices if c.get('autoEligible') is True]
    if len(eligible)!=1:
        phase='choose-device' if len(eligible)>1 else 'waiting-for-device'
        message='Choose a console for this game.' if len(eligible)>1 else 'Your game is ready. Connect the console by USB and open its Games menu.'
        update(job,phase,sourceHash=source,message=message)
        return
    device=eligible[0]
    if job.get('portIdentity') and device['identity']!=job['portIdentity']:
        update(job,'choose-device',message='The connected console changed. Choose the one for this game.')
        return
    body.update(port=device['port'],portIdentity=device['identity'])
    if not update(job,'installing',sourceHash=source,port=device['port'],portIdentity=device['identity'],message='Installing your checked game.'):
        return
    staged={**job,'phase':'installing','sourceHash':source,'port':device['port'],'portIdentity':device['identity']}
    try:
        receipt=weekend_install.install(p,state,body)
    except ValueError as err:
        message=str(err)[:280]
        transient=any(word in message.lower() for word in ('unplug','connect','already running','wait','busy','retry','in use'))
        update(staged,'waiting-for-device' if transient else 'failed',message=message)
    except OSError:
        update(staged,'waiting-for-device',message='Reconnect your console to continue.')
    else:
        reflect(staged,receipt)


def start_monitor():
    global THREAD
    def monitor():
        while True:
            try:tick()
            except (OSError,ValueError,sqlite3.Error):
                pass
            except Exception as error:
                print('weekend_delivery monitor_error '+type(error).__name__,flush=True)
            WAKE.wait(7)
            WAKE.clear()
    with LOCK:
        if THREAD is None or not THREAD.is_alive():
            THREAD=threading.Thread(target=monitor,name='weekend-game-delivery',daemon=True)
            THREAD.start()
