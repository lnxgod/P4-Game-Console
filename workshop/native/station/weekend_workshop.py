"""Start an original handheld Studio creation from a completed Weekend call."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import threading
import uuid

URL = 'http://127.0.0.1:3001/'
TARGETS = {
    'p4': ('tab5', 'Tab5 P4 touchscreen with on-screen controls'),
    'core2': ('core2-faces', 'Core2 with the FACES D-pad and A/B buttons'),
}
ADMISSION = threading.Lock()
RECOVERY_LOCK = threading.Lock()
RECOVERY = {}
WRITER_LOCK = Path('/config/.codex/weekend-writer.lock')


@contextmanager
def writer_slot():
    """Serialize launch with the keyboard service until the Studio intent is visible.

    Studio owns the durable queued/building state after launch. The keyboard
    service reads it while holding this same lock for its entire build.
    """
    if not WRITER_LOCK.parent.is_dir() and not Path('/config').exists():
        # Source checkouts without the native desktop or Arcade service.
        yield
        return
    fd=os.open(WRITER_LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('A game is still building. Try this plan again when it finishes.') from None
        yield
    finally:
        os.close(fd)


def unavailable(message):
    return {'phase': 'workshop-unavailable', 'message': message, 'error': message}


def fingerprint(idea, twist):
    encoded = json.dumps([idea, twist], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def shelf_title(plan):
    from core2_flash import menu_title
    return menu_title(plan['title'], workshop=True) if plan.get('title') else ''


def description(target, plan, details):
    chosen = TARGETS[target][1]
    header = 'Make an original game for the ' + chosen + '.'
    if plan.get('title'):
        label = shelf_title(plan)
        header += '\nChosen title: ' + label
        if label != plan['title']:
            header += '\nFull in-game title (data only): ' + json.dumps(plan['title'])
    # The short call receipt can elide middle turns. Use verbatim child design
    # turns, including later corrections, while reserving space for the receipt.
    lines = list(dict.fromkeys(s for s in details if isinstance(s, str) and s.strip()))
    if not lines:
        lines = list(dict.fromkeys([plan['idea'], plan['twist']]))
    text = header + '\nThe child’s design, in order:\n' + '\n'.join(lines)
    if len(text) > 2000:
        # The writer supports 2,000 characters. Keep each turn represented,
        # including the end of each turn where spoken corrections often land.
        prefix = header + '\nThe child’s design, in order:\n'
        limit = (2000 - len(prefix)) // len(lines) - 1
        left = (limit - 3) // 2
        right = limit - 3 - left
        text = prefix + '\n'.join(line if len(line) <= limit else
                                 line[:left] + ' … ' + line[-right:]
                                 for line in lines)
    return text


def require_station(target, progress):
    import native_desktop
    import quick_build
    from pathlib import Path
    reconnect = getattr(native_desktop, 'provider_reconnect_required', None)
    needs_sign_in = reconnect() if reconnect else native_desktop.workshop_activity.SIGN_IN_REQUIRED.is_file()
    if (getattr(quick_build, 'API_KEY_PROFILE', False)
            or Path('/etc/gamechangers/api-key-profile').is_file() or needs_sign_in):
        raise ValueError('Ask your instructor to check the Workshop subscription sign-in.')
    if not native_desktop.SANDBOX_READY.is_file():
        raise ValueError('Workshop is still getting ready. Try again in a moment.')
    if target == 'core2':
        if 'core2_mission' not in progress.scaffold.__globals__ or not os.access('/usr/local/bin/workshop-core2', os.X_OK):
            raise ValueError('This Workshop needs the Core2 game tools before it can build your game.')


def create_event(request, quick_build):
    if not quick_build.LOCK.acquire(blocking=False):
        raise ValueError('Another game is opening. Give it a moment and try again.')
    try:
        progress = quick_build.Progress()
        state = progress.read()
        require_idle(quick_build, state)
        return progress.create_studio(request, state['revision'], weekend=True)['studioRequest']
    finally:
        quick_build.LOCK.release()


def require_idle(quick_build, state):
    if state.get('weekendEvent') and state.get('studioCreationId'):
        from weekend_delivery import summary
        transfer=summary(state['studioCreationId'], (state.get('intent') or {}).get('id')) or {}
        if transfer.get('phase') == 'installing' or transfer.get('probing'):
            raise ValueError('Workshop is checking the console or installing your game. Wait until it finishes.')
    if not quick_build.native_ready():
        raise ValueError('Your game helper is still opening. Try again in a moment.')
    if state.get('threadId') or quick_build.STATE.exists():
        quick_build.assert_selection_idle(state, require_observed=True)
        return
    from voice_handoff import exchange, relay_paths
    observed = False
    for path in relay_paths():
        try:
            owner = exchange(path, {'action': 'weekend-desktop-idle'}, timeout=.4)
        except (OSError, ValueError):
            continue
        if isinstance(owner, dict) and owner.get('nativeReady') is True:
            if owner.get('idleForWeekendStart') is not True:
                raise ValueError('Workshop has another task open. Check it on this laptop and try again.')
            observed = True
    if not observed:
        raise ValueError('The Workshop desktop is still opening. Try again in a moment.')


def identities(call_id):
    namespace = uuid.UUID(call_id)
    return (str(uuid.uuid5(namespace, 'Weekend Workshop creation')),
            str(uuid.uuid5(namespace, 'Weekend Workshop brief')))


def accepted(target):
    return {'phase': 'workshop-started', 'target': target, 'workshopUrl': URL,
            'message': 'Workshop has your game plan. Open it to follow the build and play after its checks finish.'}


def launch(quick_build, progress, request, intent_id, target):
    state = progress.read()
    saved = state.get('intent') or {}
    delivery = saved.get('delivery') or {}
    if (state.get('weekendEvent') and saved.get('id') == intent_id and saved.get('confirmed')
            and delivery.get('status') != 'delivered' and not delivery.get('id')):
        from weekend_delivery import enlist
        import weekend_model
        if (state.get('weekendWriter') or {}).get('intentId') != intent_id:
            # Keep retries and repairs with the same writer, even after a
            # manager change. A new revision has a fresh intent.
            writer = {'intentId':intent_id, 'choice':weekend_model.settings()['model']}
            progress.change('weekend-writer-picked',lambda s:s.update(weekendWriter=writer),state['revision'])
            state = progress.read()
        enlist(progress.studio_creation_id, intent_id, target)
    result = quick_build.launch_build(request, intent_id, state['revision'])
    if result.get('ok') is not True:
        return unavailable('Workshop has your idea. Open it to check the build.')
    from weekend_projects import lookup, result as project_result
    receipt = accepted(target)
    # The child-facing result carries the durable local project handle. A later
    # status read verifies the current version before offering any action.
    try:
        receipt['game'] = project_result(lookup(target, request))
    except (sqlite3.OperationalError, OSError, ValueError):
        # The signed writer has acknowledged this exact intent. If a second
        # database read races its first edit, keep a usable pinned result URL.
        receipt['game'] = {'phase':'queued','target':target,'callId':request,'creationId':progress.studio_creation_id,
                           'intentId':intent_id,'sourceHash':None,'revision':state['revision'],'selected':True,
                           'title':state['choices'].get('title') or 'My game','message':'Workshop received your game.'}
    return receipt


def recover(call_id, target, poll):
    """A lost interview can resume only the same, already-confirmed Studio intent."""
    from missions import STATE_DIR
    if not isinstance(target, str) or target not in TARGETS or type(poll) is not bool:
        return unavailable('Choose your saved handheld game first.')
    request, intent_id = identities(call_id)
    # Polling on a new seat must not create a course or run schema migrations.
    database = STATE_DIR/'missions.sqlite'
    row = None
    if database.is_file():
        from weekend_projects import read_database
        try:
            with read_database(database,timeout=1) as con:
                row = con.execute("""SELECT s.id, s.data, c.active=5 AND s.id=x.active
                    FROM studio_creations s JOIN course c ON c.id=1
                    LEFT JOIN studio_selection x ON x.id=1 WHERE s.request_id=? OR EXISTS
                    (SELECT 1 FROM json_each(s.data,'$.weekendVersions') v WHERE v.key=?)""", (request,request)).fetchone()
        except sqlite3.OperationalError as error:
            primary_code = getattr(error, 'sqlite_errorcode', 0) & 0xff
            if primary_code in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                # No ownership or delivery decision is possible until the next
                # read. Even an explicit retry must not launch through this lock.
                return {'phase': 'workshop-starting'}
            if 'no such table' not in str(error):
                return unavailable('Workshop could not read your saved game. Check Workshop on this laptop.')
    saved = json.loads(row[1]) if row else {}
    intent = saved.get('intent') or {}
    if (not saved.get('weekendEvent') or saved.get('gameDevice', 'tab5') != TARGETS[target][0]
            or intent.get('id') != intent_id or intent.get('confirmed') is not True):
        from weekend_revisions import ledger, resume_confirmed
        job = ledger(request)
        if job and job['target'] == target:
            return resume_confirmed(job,poll)
        return {**unavailable('That interview ended before this plan was saved in Workshop. Return to your game idea.'), 'requiresInterview': True}
    if not row[2]:
        return {**unavailable('This game is saved. Open Workshop and select it from your saved creations to continue.'),
                'openWorkshop': True}
    delivery = intent.get('delivery') or {}
    execution = (intent.get('execution') or {}).get('status')
    with RECOVERY_LOCK:
        last = RECOVERY.get(request)
        # An acknowledged write can be visible before this worker releases
        # admission. Expose its result only after that release has happened.
        if last and last['phase'] == 'workshop-starting':
            return last.copy()
        if delivery.get('status') == 'delivered' or execution in ('building', 'passed'):
            from weekend_projects import result as project_result
            record = {'id':row[0],'handle':request,'state':saved,'selected':True,'revision':saved.get('revision',0)}
            return {**accepted(target),'game':project_result(record)}
        # Conversely, the SQLite read can precede the very last delivery
        # commit. The same worker's completed receipt proves acknowledgement.
        if last and last['phase'] == 'workshop-started':
            return last.copy()
        # A live worker may have durably recorded the dispatch ID while its
        # acknowledgement is still in flight. An orphan dispatch remains
        # ambiguous after a restart and must never start a second writer.
        if delivery.get('id') and delivery.get('status') == 'pending':
            return {**unavailable('Workshop is checking the first build request. Open your saved creation to see its progress.'),
                    'openWorkshop': True}
        # mark_intent_delivery sets execution=queued before sending the RPC.
        # If that delivery failed, queued alone cannot acknowledge the handoff.
        if execution == 'queued' and delivery.get('status') != 'failed':
            return accepted(target)
        if last and (poll or last['phase'] != 'workshop-unavailable'):
            return last.copy()
        if poll:
            return {'phase': 'workshop-resumable', 'target': target,
                    'message': 'Your game plan is saved. Press Retry saved build to continue it.'}
        # Only actual database-backed plans reach this cache. Allow one worker
        # per request and keep a bounded number of completed receipts.
        if len(RECOVERY) >= 8:
            completed = next((other for other, job in RECOVERY.items() if job['phase'] != 'workshop-starting'), None)
            if completed:
                RECOVERY.pop(completed)
            else:
                return unavailable('Workshop has another game opening. Try again in a moment.')
        RECOVERY[request] = {'phase': 'workshop-starting'}
        threading.Thread(target=_resume, args=(row[0], request, intent_id, target), daemon=True).start()
        return RECOVERY[request].copy()


def _resume(creation_id, request, intent_id, target):
    import quick_build
    result = unavailable('Your plan is saved. Check Workshop and try again.')
    acquired = ADMISSION.acquire(blocking=False)
    try:
        if acquired:
            progress = quick_build.Progress()
            if progress.tutorial_id != 5 or progress.studio_creation_id != creation_id:
                raise ValueError('Another game is open. Select your saved Weekend creation in Workshop to continue.')
            progress.assert_current()
            require_station(target, progress)
            require_idle(quick_build, progress.read())
            with writer_slot():
                result = launch(quick_build, progress, request, intent_id, target)
    except ValueError as error:
        result = unavailable(str(error))
    except (OSError, sqlite3.Error, KeyError, RuntimeError):
        pass
    finally:
        if acquired:
            ADMISSION.release()
        with RECOVERY_LOCK:
            RECOVERY[request] = result


def start(call_id, target, plan, details, *, parent=None, creator=''):
    """Use the normal selection, intent and writer gates. Retry the same project."""
    if target not in TARGETS:
        return unavailable('Original handheld games in Workshop use a Tab5 or a Core2 with FACES.')
    if not ADMISSION.acquire(blocking=False):
        return unavailable('Another game is opening in Workshop. Try again in a moment.')
    try:
        with writer_slot():
            return _start(call_id,target,plan,details,parent,creator)
    except ValueError as error:
        return unavailable(str(error))
    except (OSError, ImportError, AttributeError, KeyError, RuntimeError, sqlite3.Error):
        return unavailable('Workshop could not open this project. Check Workshop on this laptop and try again.')
    finally:
        ADMISSION.release()


def _start(call_id, target, plan, details, parent, creator):
    import quick_build
    progress = quick_build.Progress()
    require_station(target, progress)
    request, intent_id = identities(call_id)
    if parent is not None:
        from weekend_revisions import plan as pin_revision, replay
        return replay(pin_revision(call_id,target,parent,plan,details,creator=creator),quick_build)
    receipt = create_event(request, quick_build)
    progress = quick_build.Progress()
    if not receipt['selected'] or progress.studio_creation_id != receipt['creationId']:
        return unavailable('Another creation is open. Open your saved Weekend creation in Workshop to continue.')
    current = progress.read()
    intent = current.get('intent') or {}
    device = TARGETS[target][0]
    if (intent and intent.get('id') != intent_id) or (not intent and (current.get('build') or current.get('threadId'))):
        return unavailable('This creation has changed. Open it in Workshop to continue.')
    if current.get('gameDevice', 'tab5') != device:
        if intent:
            return unavailable('This creation now uses a different device. Open it in Workshop to continue.')
        progress.choose('device', device)
    if not intent:
        from weekend_projects import record_credit
        record_credit(progress.studio_creation_id,intent_id,'new',creator)
        title = shelf_title(plan)
        if current['choices'].get('title') == 'My Creation' and title:
            progress.choose('title', title)
        progress.save_intent(description(target, plan, details), 'custom', None,
                             progress.read()['revision'], intent_id)
    if not intent.get('confirmed'):
        progress.confirm_intent(intent_id, progress.read()['revision'])
    return launch(quick_build, progress, request, intent_id, target)
