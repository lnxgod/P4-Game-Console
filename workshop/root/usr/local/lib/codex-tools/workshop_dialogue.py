"""Spoken Workshop turns on the selected game's signed-in desktop app-server."""
import hashlib
import json
import re
import time
import uuid


def _uuid(value):
    try:
        if isinstance(value, str) and str(uuid.UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise ValueError('Open your current game to talk to its helper.')


def _selected(progress, thread):
    progress.assert_current()
    saved = progress.read()
    if saved.get('threadId') != _uuid(thread):
        raise ValueError('Your game changed. Open the game you want to talk about.')
    return saved


def open_thread(progress):
    from voice_handoff import create_on_desktop
    progress.assert_current()
    saved = progress.read()
    # The first dialogue turn validates project membership on its actual writer.
    # Reopening a bound game does not need a second round of native reads here.
    thread = _uuid(saved['threadId']) if saved.get('threadId') else create_on_desktop(saved, 'dialogue')
    _selected(progress, thread)
    return thread


def _message(text):
    if text is None:
        return None
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError('Tell the helper your idea in one or two sentences.')
    return text.strip()


def _device_answer(text):
    """Recognize a simple affirmative answer to the first handheld question."""
    if not text:
        return None
    words = ' '.join(text.casefold().replace('’', "'").strip(' .!,').split())
    prefix = r"(?:(?:i(?:'m| am) (?:using|holding)|i (?:have|use|choose|pick)|mine is|it(?:'s| is)) )?(?:(?:the|a|my) )?"
    sizes = r'(?: (?:one|handheld|device|screen|gamepad))?'
    little = r'(?:(?:little|small)' + sizes + r'(?: with (?:the )?(?:game |controller )?buttons)?|(?:m5stack )?core ?(?:2|two)(?: with (?:the )?faces gamepad)?)'
    big = r'(?:big|large)' + sizes + r'|(?:m5stack )?tab ?(?:5|five)'
    for device, choice in (('core2-faces',little), ('tab5',big)):
        if re.fullmatch(prefix + '(?:' + choice + r')(?: please)?', words):
            return device
    return None


def _receipt(progress, request, thread, digest, turn=None, *, claim=False):
    # Store identifiers and a digest only. Dialogue stays in its normal Codex chat.
    with progress.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS spoken_turns (request TEXT PRIMARY KEY, thread TEXT NOT NULL, digest TEXT NOT NULL, turn TEXT)')
        if claim:
            result = db.execute('INSERT OR IGNORE INTO spoken_turns VALUES (?,?,?,NULL)', (request, thread, digest))
            return result.rowcount == 1
        row = db.execute('SELECT thread,digest,turn FROM spoken_turns WHERE request=?', (request,)).fetchone()
        if row is None:
            return None
        if row[:2] != (thread, digest):
            raise ValueError('That reply belongs to a different question or game.')
        if turn is not None:
            if row[2] not in (None, turn):
                raise ValueError('Your helper needs an instructor to check this conversation.')
            db.execute('UPDATE spoken_turns SET turn=? WHERE request=?', (turn, request))
        return {'turn': turn or row[2]}


def _check_idle(relay, thread):
    with relay.lock:
        activity = relay.activity.snapshot(thread)
        if relay.active or activity.get('desktopBusy') or activity.get('blockingAttention'):
            raise ValueError('Your helper is working or waiting for an answer. Check your game and try again.')


def _check_owner(relay, thread, saved):
    from quick_build import ROOT
    from studio_prompts import model_settings, workshop_agent_config
    from voice_handoff import read_on_owner
    from workshop_policy import rpc_settings
    _check_idle(relay, thread)
    record = read_on_owner(relay, 'thread/read', {'threadId': thread, 'includeTurns': False})['thread']
    if record.get('id') != thread or record.get('cwd') != ROOT or not record.get('projectId'):
        raise ValueError('Open the game saved in Game Workshop to continue.')
    cursor = None
    while True:
        page = read_on_owner(relay, 'project/list', {'limit': 100, 'cursor': cursor})
        if any(p.get('id') == record['projectId'] and any(r.get('path') == ROOT for r in p.get('roots', [])) for p in page['data']):
            break
        cursor = page.get('nextCursor')
        if not cursor:
            raise ValueError('Open the game saved in Game Workshop to continue.')
    settings = model_settings(saved)
    # Relay serializes workshop actions. Keep an uncertain resume on its single
    # live writer until that same owner reports a loaded thread.
    if not hasattr(relay, 'uncertain_dialogue_resumes'):
        relay.uncertain_dialogue_resumes = set()
    uncertain = relay.uncertain_dialogue_resumes
    if record['status']['type'] == 'notLoaded':
        from voice_handoff import NativeRpcTimeout
        resumed = None
        if thread not in uncertain:
            try:
                resumed = relay.private_rpc('thread/resume', {'threadId': thread, 'cwd': ROOT,
                    'model': settings['model'], 'config': workshop_agent_config(settings), 'runtimeWorkspaceRoots': [ROOT], **rpc_settings(ROOT)},
                    timeout=60)['thread']
            except (NativeRpcTimeout, OSError):
                uncertain.add(thread)
        if resumed is None:
            resumed = read_on_owner(relay, 'thread/read', {'threadId':thread, 'includeTurns':False})['thread']
        if any(resumed.get(k) != record.get(k) for k in ('id', 'cwd', 'projectId')):
            raise ValueError('The saved game changed while opening its helper.')
        record = resumed
    if record['status']['type'] != 'notLoaded':
        uncertain.discard(thread)
    if record['status'].get('type') != 'idle':
        raise ValueError('Your helper is still working on this game. Give it a moment.')
    return settings


def _result(relay, progress, request, thread, digest, turn_id):
    from voice_handoff import read_on_owner
    # A lost start ACK is uncertain. Reconcile its client message ID from real
    # history and never submit that request again. Pages avoid loading a class log.
    cursor = None
    for _ in range(64):
        page = read_on_owner(relay, 'thread/turns/list', {'threadId': thread, 'cursor': cursor,
            'limit': 8, 'sortDirection': 'desc', 'itemsView': 'full'})
        for turn in page['data']:
            items = turn.get('items') or []
            if turn_id:
                if turn.get('id') != turn_id:
                    continue
            elif any(item.get('type') == 'userMessage' and request in (item.get('clientId'), item.get('id'), item.get('clientUserMessageId')) for item in items):
                turn_id = _uuid(turn['id'])
                _receipt(progress, request, thread, digest, turn_id)
            else:
                continue
            status = turn.get('status')
            if status in ('failed', 'interrupted'):
                raise ValueError('The helper stopped before answering. You can try asking again.')
            if status != 'completed':
                return {'status':'working'}
            for item in reversed(items):
                text = item.get('text')
                if item.get('type') == 'agentMessage' and item.get('phase') != 'commentary' and isinstance(text, str) and text.strip():
                    return {'status':'answered', 'threadId':thread, 'requestId':request, 'turnId':turn_id, 'text':text.strip()[:4000]}
            raise ValueError('The helper finished without a spoken reply. Check your game for the result.')
        cursor = page.get('nextCursor')
        if not cursor or not turn_id:
            break
    return {'status':'working'}


def handle(relay, value, progress=None):
    from missions import Progress
    from quick_build import ROOT
    from voice_handoff import conversation_messages
    from workshop_policy import rpc_settings
    if set(value) != {'action', 'threadId', 'requestId', 'text'} or value.get('action') != 'workshop-dialogue' or relay.activity is None:
        raise ValueError('Open your game to talk to its helper.')
    progress = Progress() if progress is None else progress
    thread, request, text = _uuid(value['threadId']), _uuid(value['requestId']), _message(value['text'])
    digest = hashlib.sha256(json.dumps(text, ensure_ascii=False).encode()).hexdigest()
    saved = _selected(progress, thread)
    prior = _receipt(progress, request, thread, digest)
    if prior is not None:
        return _result(relay, progress, request, thread, digest, prior['turn'])
    settings = _check_owner(relay, thread, saved)
    device = _device_answer(text)
    if device and 'gameDevice' in saved and saved['gameDevice'] is None:
        progress.choose('device', device, only_if_unset_for=thread)
    with progress.build_lock():
        saved = _selected(progress, thread)
        guide, facts = conversation_messages(progress, thread, 'spoken')
        if not facts:
            raise ValueError('The game changed. Open its helper again.')
        if device and saved.get('gameDevice') == device:
            guide = ('The learner’s device choice is already saved. Acknowledge it briefly and ask the next '
                     'unanswered question. Do not save the same choice again.\n\n' + guide)
        # Give the agent its workshop instructions as developer context; the next
        # visible message contains the child's actual words, or a Workshop opener.
        relay.private_rpc('thread/inject_items', {'threadId': thread, 'items': [{'type':'message', 'role':'developer',
            'content':[{'type':'input_text','text':guide + json.dumps(facts, ensure_ascii=False)}]}]})
        _selected(progress, thread)
        _check_idle(relay, thread)
        if not _receipt(progress, request, thread, digest, claim=True):
            return {'status':'working'}
        user_text = text or 'Game Workshop is ready. Please ask the next question for this game.'
        result = relay.private_rpc('turn/start', {'threadId':thread, 'clientUserMessageId':request,
            'input':[{'type':'text','text':user_text}], 'model':settings['model'], 'effort':settings['effort'],
            'runtimeWorkspaceRoots':[ROOT], **rpc_settings(ROOT)}, timeout=15)
        turn = _uuid(result['turn']['id'])
        _receipt(progress, request, thread, digest, turn)
    return {'status':'working'}


def answer(progress, thread_id, request_id, text=None, *, timeout=100):
    from voice_handoff import exchange, relay_paths
    thread, request, text = _uuid(thread_id), _uuid(request_id), _message(text)
    _selected(progress, thread)
    owners = []
    for path in relay_paths():
        try:
            if exchange(path, {'action':'desktop-status'}, timeout=1).get('nativeReady') is True:
                owners.append(path)
        except (ValueError, OSError):
            continue
    if len(owners) != 1:
        raise ValueError('Your game helper is connecting. Give it a moment and try again.')
    value = {'action':'workshop-dialogue', 'threadId':thread, 'requestId':request, 'text':text}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _selected(progress, thread)
        try:
            reply = exchange(owners[0], value, timeout=max(.1, deadline-time.monotonic()))
        except OSError:
            # The owner may already have submitted this turn. Retry only this ID.
            reply = {}
        if reply.get('status') == 'answered' and (reply.get('requestId'),reply.get('threadId')) == (request,thread):
            _selected(progress, thread)
            return reply
        time.sleep(.6)
    raise ValueError('Your helper is still thinking. Try again to check this same reply.')
