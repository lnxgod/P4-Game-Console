"""Station-local Weekend game handles and version-bound actions for the result screen."""
from contextlib import closing, contextmanager
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid

from weekend_workshop import TARGETS, identities

HASH = re.compile(r'[0-9a-f]{64}')
ACTIONS = {'list', 'status', 'open', 'ports', 'install', 'install-status'}
STATES = {'queued':'Your game is waiting for the writer.', 'building':'Cody is making your game. Next, Workshop will test it.',
          'checking':'Workshop is checking your game.', 'ready':'Your game is ready.',
          'failed':'The new version needs a fix.', 'unavailable':'Your idea is saved. Start its build to play.'}


def checked_uuid(value):
    if not isinstance(value, str) or not re.fullmatch('[a-f0-9-]{36}', value) or str(uuid.UUID(value)) != value:
        raise ValueError('Choose a saved Weekend game.')
    return value


@contextmanager
def read_database(path, timeout=2):
    """Query an existing live SQLite file without creating it or permitting writes."""
    # Use the writer's access mode for SQLite's process-wide POSIX locks.
    # Mixing mode=ro and a simultaneous write on macOS can yield IOERR_LOCK on
    # the writer rather than a retriable BUSY. Both URI modes refuse creation.
    mode = 'rw' if os.access(path,os.W_OK) else 'ro'
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode='+mode,uri=True,timeout=timeout)) as con:
        con.execute('PRAGMA query_only=ON')
        yield con


def credits_file():
    from missions import STATE_DIR
    return STATE_DIR/'weekend-credits.sqlite'


def record_credit(creation, intent, mode, first):
    """Local attribution, separate from the model, game files and transferable metadata."""
    if not first:
        return
    if (not isinstance(first,str) or len(first)>32 or not re.fullmatch(r"[^\W\d_]+(?:[-'][^\W\d_]+)*",first)
            or mode not in ('new','remix','features')):
        raise ValueError('Use only a first name or skip the game credit.')
    path=credits_file()
    if path.is_symlink():
        raise ValueError('Ask your instructor to check the game credits folder.')
    with closing(sqlite3.connect(path,timeout=2)) as db, db:
        os.chmod(path,0o600)
        db.execute("""CREATE TABLE IF NOT EXISTS credits (
                    intent TEXT PRIMARY KEY, creation TEXT NOT NULL, mode TEXT NOT NULL,
                    first_name TEXT NOT NULL, recorded_at REAL NOT NULL)""")
        db.execute('CREATE INDEX IF NOT EXISTS credit_game ON credits(creation)')
        db.execute('INSERT OR IGNORE INTO credits VALUES (?,?,?,?,?)',
                   (checked_uuid(intent),checked_uuid(creation),mode,first,time.time()))


def creator(creation):
    path=credits_file()
    if not path.is_file() or path.is_symlink():
        return {}
    try:
        with read_database(path,timeout=.1) as db:
            row=db.execute("SELECT first_name FROM credits WHERE creation=? AND mode IN ('new','remix') LIMIT 1",
                           (creation,)).fetchone()
            return {'creatorFirstName':row[0]} if row else {}
    except (OSError,sqlite3.Error):
        # Credits cannot hold up the USB monitor or cause a build to be retried.
        return {}


def rows(target=None, handle=None, *, creation=None, selected_only=False):
    """A pure read, including on stations which have never started a game."""
    from missions import STATE_DIR
    if target is not None and (not isinstance(target,str) or target not in TARGETS):
        raise ValueError('Choose a supported handheld.')
    request = identities(checked_uuid(handle))[0] if handle is not None else None
    db = STATE_DIR/'missions.sqlite'
    if not db.is_file():
        return []
    with read_database(db) as con:
        try:
            args = []
            sql = """SELECT s.id,s.request_id,s.data,c.active=5 AND s.id=x.active,c.revision
                     FROM studio_creations s JOIN course c ON c.id=1
                     LEFT JOIN studio_selection x ON x.id=1 WHERE json_extract(s.data,'$.weekendEvent')=1"""
            if creation is not None:
                sql += ' AND s.id=?'
                args.append(checked_uuid(creation))
            if selected_only:
                sql += ' AND c.active=5 AND s.id=x.active'
            if target is not None:
                sql += " AND json_extract(s.data,'$.gameDevice')=?"
                args.append(TARGETS[target][0])
            if handle is not None:
                sql += """ AND (s.request_id IN (?,?) OR EXISTS
                          (SELECT 1 FROM json_each(s.data,'$.weekendVersions') v WHERE v.key IN (?,?)))"""
                args.extend((handle, request, handle, request))
            sql += " ORDER BY 4 DESC, coalesce(json_extract(s.data,'$.updatedAt'),0) DESC,s.id"
            raw = con.execute(sql, args).fetchall()
        except sqlite3.OperationalError as error:
            if 'no such table' in str(error):
                return []
            raise
    return [{'id':i,'handle':h,'state':json.loads(s),'selected':bool(a),'revision':r} for i,h,s,a,r in raw]


def lookup(target, handle=None):
    matches = rows(target, handle)
    if handle is None:
        matches = [r for r in matches if r['selected']]
    if len(matches) != 1:
        raise ValueError('Open your saved game in the Weekend library.')
    return matches[0]


def writing_current_idea(row):
    """begin-build marks the workflow, but execution stays queued until check."""
    from workshop_flow import current
    state = row['state']
    intent = state.get('intent') or {}
    if (not state.get('threadId') or not intent.get('id') or not intent.get('confirmed')
            or (intent.get('execution') or {}).get('status') != 'queued'):
        return False
    # CourseState.read adds these fields to the raw studio_creations row.
    flow = current({**state, 'tutorialId': 5, 'studioCreationId': row['id']})
    return flow.get('id') == intent['id']


def elapsed(intent, phase, build):
    """Use the current idea's clock across checks, retries and browser reloads."""
    execution = intent.get('execution') or {}
    delivery = intent.get('delivery') or {}
    def stamp(*values):
        return next((v for v in values if type(v) in (int,float) and 0 < v < 1e11 and math.isfinite(v)), None)
    start = stamp(intent.get('confirmedAt'), execution.get('queuedAt'), execution.get('startedAt'),
                  delivery.get('updatedAt'), build.get('startedAt'))
    if not start or phase == 'unavailable':
        return {}
    if phase == 'ready':
        end = stamp(execution.get('checkedAt'), build.get('checkedAt'))
    elif phase == 'failed':
        end = stamp(execution.get('failedAt'), build.get('failedAt'),
                    delivery.get('updatedAt') if delivery.get('status') == 'failed' else None)
    else:
        end = time.time()
    return {'elapsedSeconds':int(max(0, end - start))} if end else {}


def result(row, *, include_delivery=True):
    s = row['state']
    intent = s.get('intent') or {}
    build = s.get('build') or {}
    execution = intent.get('execution') or {}
    delivery = intent.get('delivery') or {}
    own_build = build.get('intentId') == intent.get('id') and bool(intent.get('id'))
    source = build.get('sourceHash')
    # The signed .30 final checked record drops intentId. Its matching passed
    # execution receipt on the current confirmed intent still binds the bytes.
    compatible = own_build or (build.get('intentId') is None and bool(intent.get('id')))
    if (intent.get('confirmed') and compatible and build.get('status') == 'passed'
            and execution.get('status') == 'passed' and execution.get('sourceHash') == source
            and isinstance(source,str) and HASH.fullmatch(source)):
        phase = 'ready'
    elif own_build and build.get('status') in ('failed','interrupted') or execution.get('status') == 'failed' or delivery.get('status') == 'failed':
        phase = 'failed'
    elif own_build and build.get('status') == 'building':
        phase = 'checking'
    elif execution.get('status') == 'building' or writing_current_idea(row):
        phase = 'building'
    elif delivery.get('id') and delivery.get('status') in ('pending','delivered') or execution.get('status') == 'queued':
        phase = 'queued'
    else:
        phase = 'unavailable'
    target = next((t for t,(device,_) in TARGETS.items() if s.get('gameDevice') == device),None)
    previous = s.get('weekendLastChecked') or s.get('lastWorkingBuild') or {}
    checked_phase = phase
    auto=None
    if include_delivery:
        from weekend_delivery import summary, writer_idle
        try:
            auto=summary(row['id'],intent.get('id'))
            rejected = phase == 'failed' and delivery.get('status') == 'failed'
            if auto and row['selected'] and phase in ('ready','failed') and not rejected and not writer_idle(s):
                phase='building'
            if auto and auto.get('sourceHash') and (phase!='ready' or auto['sourceHash']!=source):
                # This receipt certifies only its own bytes, even between monitor ticks.
                auto=None
        except sqlite3.OperationalError:
            # A transfer receipt may be committing; never turn an acknowledged
            # game build into a launch error because of optional progress text.
            pass
    message = STATES[phase]
    if phase == 'building':
        message = {'failed':'Cody is working on a fix after a check.',
                   'ready':'Checks passed. Cody is finishing the review.'}.get(
                       checked_phase, 'Cody is writing your game. Workshop will test it next.')
    elif phase == 'queued' and delivery.get('status') == 'delivered':
        message = 'Cody has your plan and is getting ready to write.'
    elif phase == 'checking':
        message = 'Workshop is building and checking your game.'
    return {**(creator(row['id']) if include_delivery else {}),
            **elapsed(intent,phase,build if own_build or checked_phase=='ready' else {}),
            'phase':phase,'autoInstall':auto,'target':target,'creationId':row['id'],'callId':row['handle'],
            'intentId':intent.get('id'),'sourceHash':source if phase == 'ready' else None,
            'previousSourceHash':previous.get('sourceHash'),'title':s.get('choices',{}).get('title') or 'My game',
            'selected':row['selected'],'revision':row['revision'],'message':message}


def current(row):
    import quick_build
    if not row['selected']:
        raise ValueError('Open this game from your Weekend library first.')
    p = quick_build.Progress()
    if p.tutorial_id != 5 or p.studio_creation_id != row['id']:
        raise ValueError('The open game changed. Choose your game again.')
    p.assert_current()
    return p


def checked(row, source_hash):
    p = current(row)
    s = p.read()
    record = result({**row,'state':s},include_delivery=False)
    if (not isinstance(source_hash,str) or not HASH.fullmatch(source_hash) or record['phase'] != 'ready'
            or record['sourceHash'] != source_hash or p.source_hash(s) != source_hash):
        raise ValueError('This game changed or is still being checked. Open its latest version.')
    p._require_requested_version(s)
    return p, s


def current_result(row):
    record=result(row)
    if row['selected'] and record['phase']=='ready':
        try:
            checked(row,record['sourceHash'])
        except (ValueError,OSError):
            return {**record,'phase':'unavailable','autoInstall':None,'previousSourceHash':record['sourceHash'],'sourceHash':None,
                    'message':'The saved game files changed. Check the current version before installing it.'}
    return record


def snapshot(p, state, source_hash):
    from core2_mission import snapshot_root
    from build_snapshots import validate
    build = state['build']
    root = snapshot_root(p.directory/'mission-builds', build)/source_hash
    package = Path(build.get('firmware') or build.get('cartridge') or '').name
    if not package or str(root) != build.get('snapshot') or not (root/'snapshot.json').is_file():
        raise ValueError('The checked game copy is unavailable. Check your game before continuing.')
    return validate(root, state['learnerId'], source_hash, package)


def voice_parent(target, parent):
    if (not isinstance(parent,dict) or set(parent) != {'mode','callId','creationId','sourceHash'}
            or parent['mode'] not in ('features','remix')):
        raise ValueError('Choose Add features or Remix on your saved game.')
    row = lookup(target,parent['callId'])
    if row['id'] != checked_uuid(parent['creationId']):
        raise ValueError('The saved game changed. Open it again.')
    _, state = checked(row, parent['sourceHash'])
    return {**parent, 'title':state['choices']['title'],'description':state['intent']['description']}


def handle(op, body):
    if op not in ACTIONS or not isinstance(body,dict):
        raise ValueError('Use your saved game controls.')
    fields = set(body)
    target = body.get('target')
    if op == 'list':
        if not fields <= {'target'}:
            raise ValueError('Choose a handheld from your Weekend library.')
        games = [result(r) for r in rows(target)]
        return {'games':games,'selectedCreationId':next((r['creationId'] for r in games if r['selected']),None)}
    if not isinstance(target,str) or target not in TARGETS:
        raise ValueError('Choose a supported handheld.')
    if op == 'status':
        if fields not in ({'target'},{'callId','target'}):
            raise ValueError('Choose a saved game to check its status.')
        if 'callId' not in body:
            selected = rows(target,selected_only=True)
            return current_result(selected[0]) if selected else {'phase':'unavailable','target':target,'selected':False,'message':'Choose a saved game from your library.'}
        return current_result(lookup(target,body['callId']))
    exact={'target','callId','creationId','sourceHash'}
    if op in ('install','install-status'):
        exact.add('requestId')
    if op == 'install':
        exact.update(('port','portIdentity'))
    if fields != exact:
        raise ValueError('Choose a game and its current checked version.')
    row = lookup(target,body['callId'])
    if row['id'] != checked_uuid(body['creationId']):
        raise ValueError('This game does not match that saved project.')
    if op == 'open':
        import quick_build
        from weekend_workshop import require_idle
        wanted = body['sourceHash']
        if wanted is not None and result(row)['sourceHash'] != wanted:
            raise ValueError('The saved version changed. Refresh the library and open it again.')
        if not row['selected']:
            with quick_build.LOCK:
                live = quick_build.Progress()
                state = live.read()
                if state['revision'] != row['revision']:
                    raise ValueError('Another game changed. Choose your game again.')
                require_idle(quick_build,state)
                live.select_studio(row['id'], state['revision'])
        return current_result(lookup(target,body['callId']))
    import weekend_install
    if op == 'install-status':
        # The worker may complete after a child navigates to another game.
        # Use its recorded identifying fields. No new send or selection can run.
        return weekend_install.status(row,body)
    p,s = checked(row,body['sourceHash'])
    if op=='ports':
        return weekend_install.ports(p,s,body)
    from weekend_delivery import manual
    return manual(row,p,s,body)
