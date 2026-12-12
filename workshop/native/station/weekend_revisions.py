"""Durable confirmed feature edits and independent native game forks."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
import uuid

from weekend_workshop import TARGETS, identities, launch, require_idle, require_station
import weekend_projects as projects


def ledger(request, data=None):
    from missions import STATE_DIR
    path = STATE_DIR/'weekend-revisions.sqlite'
    if data is None and not path.exists():
        return None
    access = projects.read_database(path,timeout=3) if data is None else closing(sqlite3.connect(path,timeout=3))
    with access as con, con:
        if data is not None:
            os.chmod(path,0o600)
            con.execute('CREATE TABLE IF NOT EXISTS jobs (request TEXT PRIMARY KEY, data TEXT NOT NULL)')
            con.execute('INSERT OR IGNORE INTO jobs VALUES (?,?)',(request,json.dumps(data)))
        try:
            row = con.execute('SELECT data FROM jobs WHERE request=?',(request,)).fetchone()
        except sqlite3.OperationalError as error:
            if data is None and 'no such table' in str(error):return None
            raise
    return json.loads(row[0]) if row else None


def remix_title(target, requested, original):
    """Choose a readable, distinct 15-character shelf label even after normalization."""
    from weekend_workshop import shelf_title
    used={shelf_title(r['state'].get('choices',{})).casefold() for r in projects.rows(target)}
    used.add(original.casefold())
    if requested and requested.casefold() not in used:
        return requested
    base=re.sub(r' Mix(?: [0-9]+)?$', '', requested or original, flags=re.I) or 'Game'
    for number in range(1,len(used)+2):
        suffix=' Mix' if number==1 else f' Mix {number}'
        title=base[:15-len(suffix)].rstrip()+suffix
        if title.casefold() not in used:
            return title


def plan(call, target, parent, approved, details, *, creator=''):
    request, intent = identities(call)
    parent = {k:parent[k] for k in ('mode','creationId','sourceHash','callId')}
    existing = ledger(request)
    if existing:
        if existing['parent'] != parent or existing['target'] != target:
            raise ValueError('That build belongs to a different game.')
        return existing
    info = projects.voice_parent(target,parent)
    row = projects.lookup(target,parent['callId'])
    p, state = projects.checked(row,parent['sourceHash'])
    projects.snapshot(p,state,parent['sourceHash'])
    change = '\n'.join(dict.fromkeys(t.strip() for t in details if isinstance(t,str) and t.strip()))
    if not change:
        change = approved['idea']+'\n'+approved['twist']
    from weekend_workshop import description, shelf_title
    if parent['mode']=='features':
        title = state['choices']['title']
        lead = ('Add these features in the existing project. Keep its ID, menu title, save compatibility and '
                'unrelated rules. The checked update must replace this game in its existing slot.')
    else:
        title = remix_title(target,shelf_title(approved),shelf_title(info))
        lead = ('Remix this separate copy. Keep its new ID and chosen menu title. Never modify the parent. '
                'Keep inherited gameplay and assets except where the child asks to change them.')
    named = approved if parent['mode']=='remix' and title==shelf_title(approved) else {**approved,'title':title}
    brief = description(target,named,[lead,'Previous game (background only): '+info['description'][:650],
                                      'Requested changes: '+change])
    job = {'parent':parent,'target':target,'callId':call,'request':request,'intent':intent,
           'baseIntent':state['intent']['id'],'baseBuild':state['build'],'learner':state['learnerId'],
           'parentSlug':p.game_dir(state).name,'title':title,'brief':brief}
    if creator:
        job['creatorFirstName']=creator
    return ledger(request,job)


def seed_fork(progress, state, job):
    """Copy a validated snapshot into an owned new path and publish atomically."""
    from workshop_launcher import launcher_id
    source_hash = job['parent']['sourceHash']
    parent = {'build':job['baseBuild'],'learnerId':job['learner']}
    original = projects.snapshot(progress,parent,source_hash)
    dest = progress.game_dir(state)
    origin = {'parentId':job['parent']['creationId'],'version':source_hash,'request':job['request']}
    if dest.exists():
        if (dest.is_symlink() or (dest/'.mission-one').read_text()!=state['learnerId']
                or json.loads((dest/'.weekend-origin.json').read_text()) != origin):
            raise ValueError('Another creation already owns the remix folder.')
        return
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(prefix='.weekend-fork-',dir=dest.parent) as tmp:
        new = Path(tmp)/'game'
        shutil.copytree(original,new)
        from build_snapshots import inventory
        if inventory(new) != inventory(original):
            raise ValueError('The saved source changed while copying it. Open the checked version again.')
        (new/'.mission-one').write_text(state['learnerId'])
        manifest = json.loads((new/'game.json').read_text())
        if job['target']=='core2':
            manifest.update(id=dest.name,title=job['title'])
        else:
            old_slug = job['parentSlug']
            old_id = manifest['id']
            new_id = 'org.p4console.'+dest.name.replace('_','-')
            old_slot = str(manifest['launcher_id'])
            new_slot = launcher_id(dest,state['learnerId'])
            for path in sorted(new.rglob('*'),key=lambda f:len(f.parts),reverse=True):
                if path.is_file() and (path.suffix.lower() in ('.c','.h','.cc','.cpp','.hpp','.json','.cmake','.txt','.md','.py') or path.name=='CMakeLists.txt'):
                    text = path.read_text().replace(old_id,new_id).replace(old_slug,dest.name).replace(old_slug.upper(),dest.name.upper())
                    slot_pattern = (r'(\bLAUNCHER_ID\s+|\.launcher_id\s*=\s*(?:UINT32_C\(\s*)?)'
                                    + r'(?:'+old_slot+'|'+hex(int(old_slot))+r')(?=[uUlL]*\b)')
                    text = re.sub(slot_pattern,lambda m:m.group(1)+str(new_slot),text,flags=re.IGNORECASE)
                    path.write_text(text)
                name = path.name.replace(old_slug,dest.name).replace(old_slug.upper(),dest.name.upper())
                if name != path.name:
                    path.rename(path.with_name(name))
            manifest = json.loads((new/'game.json').read_text())
            manifest.update(id=new_id,title=job['title'],launcher_id=new_slot)
        (new/'game.json').write_text(json.dumps(manifest,indent=2)+'\n')
        (new/'.weekend-origin.json').write_text(json.dumps(origin,sort_keys=True))
        new.rename(dest)


def open_progress(quick_build):
    # Only initialization is retried. Its schema inserts are idempotent and
    # this helper never opens a writer thread or dispatches a build.
    for pause in (0.02,0.06,None):
        try:
            return quick_build.Progress()
        except sqlite3.OperationalError as error:
            if getattr(error,'sqlite_errorcode',None) != sqlite3.SQLITE_IOERR_LOCK or pause is None:
                raise
            time.sleep(pause)


def replay(job, quick_build):
    request, intent = job['request'],job['intent']
    parent=job['parent']
    with quick_build.LOCK:
        p=open_progress(quick_build)
        require_station(job['target'],p)
        selected = p.read()
        if parent['mode']=='remix':
            found = projects.rows(job['target'],request)
            # A crash immediately after creating the project can leave its
            # inherited device at Tab5. Resolve that unique request on either target.
            if not found:
                found=projects.rows(None,request)
            if found:
                if len(found)!=1 or not found[0]['selected'] or found[0]['id']!=p.studio_creation_id:
                    raise ValueError('Open this saved remix in your library before retrying it.')
            else:
                original=projects.lookup(job['target'],parent['callId'])
                projects.checked(original,parent['sourceHash'])
                if p.studio_creation_id!=parent['creationId'] or selected['intent']['id']!=job['baseIntent']:
                    raise ValueError('The original game changed. Choose its checked version again.')
                require_idle(quick_build,selected)
                made=p.create_studio(request,selected['revision'],weekend=True)['studioRequest']
                p=open_progress(quick_build)
                if not made['selected'] or p.studio_creation_id!=made['creationId']:
                    raise ValueError('Open the saved remix before continuing.')
            state=p.read()
            prior=state.get('intent') or {}
            if prior and prior['id']!=intent:
                raise ValueError('This remix has a newer idea. Open its latest version.')
            if state.get('gameDevice')!=TARGETS[job['target']][0]:
                p.choose('device',TARGETS[job['target']][0])
            if p.read()['choices']['title']!=job['title'] and not prior:
                p.choose('title',job['title'])
            with p.build_lock():
                p.assert_current()
                seed_fork(p,p.read(),job)
        else:
            if p.tutorial_id!=5 or p.studio_creation_id!=parent['creationId']:
                raise ValueError('Open the saved game you are adding features to before retrying.')
            prior=selected.get('intent') or {}
            if prior.get('id') not in (job['baseIntent'],intent):
                raise ValueError('This game already has a newer saved idea.')
            if prior.get('id')==job['baseIntent']:
                base_row=projects.lookup(job['target'],parent['callId'])
                projects.checked(base_row,parent['sourceHash'])
                require_idle(quick_build,selected)
        state=p.read()
        projects.record_credit(p.studio_creation_id,intent,parent['mode'],job.get('creatorFirstName'))
        if request not in (state.get('weekendVersions') or {}):
            from weekend_native_game import runtime_fingerprint
            inherited = runtime_fingerprint(p.game_dir(state),state['gameDevice'])
            def remember(s):
                s.setdefault('weekendVersions',{})[request]={'intentId':intent,'mode':parent['mode'],
                        'parentId':parent['creationId'],'sourceHash':parent['sourceHash'],'baseRuntimeHash':inherited}
                if parent['mode']=='features':
                    s['weekendLastChecked']=job['baseBuild']
            p.change('weekend-revision-pinned',remember,state['revision'])
        prior=p.read().get('intent') or {}
        if prior.get('id')!=intent:
            p.save_intent(job['brief'],'custom',None,p.read()['revision'],intent)
        if not p.read()['intent']['confirmed']:
            p.confirm_intent(intent,p.read()['revision'])
    return launch(quick_build,p,request,intent,job['target'])


def resume_confirmed(job,poll):
    import weekend_workshop as workshop
    import threading
    request,target=job['request'],job['target']
    from weekend_projects import lookup, rows
    child=rows(None,request)
    if child and (not child[0]['selected'] or (child[0]['state'].get('intent') or {}).get('id') not in (None,job['intent'],job['baseIntent'])):
        return {**workshop.unavailable('Open your saved game in the Weekend library to continue.'),'openWorkshop':True}
    if not child and not lookup(target,job['parent']['callId'])['selected']:
        return {**workshop.unavailable('Open the original game in your Weekend library first.'),'openWorkshop':True}
    def worker():
        import quick_build
        try:
            with workshop.ADMISSION, workshop.writer_slot():
                result=replay(job,quick_build)
        except (OSError,ValueError,KeyError,sqlite3.Error) as exc:
            result=workshop.unavailable(str(exc) if isinstance(exc,ValueError) else 'Your game changes are saved. Open your game and retry.')
        with workshop.RECOVERY_LOCK:
            workshop.RECOVERY[request]=result
    with workshop.RECOVERY_LOCK:
        previous=workshop.RECOVERY.get(request)
        if previous and (poll or previous['phase']!='workshop-unavailable'):
            return previous.copy()
        if poll:
            return {'phase':'workshop-resumable','target':target,'message':'Your requested changes are saved. Retry this build to continue.'}
        workshop.RECOVERY[request]={'phase':'workshop-starting'}
        threading.Thread(target=worker,daemon=True).start()
        return {'phase':'workshop-starting'}
