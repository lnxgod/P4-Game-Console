"""Device-only HTTPS routes for a console paired to one workshop container."""
from contextlib import closing, nullcontext
from concurrent.futures import Future, wait
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import sys
import stat
import threading

import p4_coach
import p4_native_course
import p4_voice_timing as timing
import p4_voice_stream
import p4_voice_storage
import unicodedata

PREFIX = '/p4/v1/'
IDENTITY = re.compile(r'[0-9a-f]{32}')
JOB_PATH = re.compile(r'/p4/v1/jobs/([0-9a-f]{32})(/cart)?')
REMOVE_PATH = re.compile(r'/p4/v1/projects/([0-9a-f]{32})/remove')
RENAME_PATH = re.compile(r'/p4/v1/projects/([0-9a-f]{32})/rename')
REMIX_PATH = re.compile(r'/p4/v1/projects/([0-9a-f]{32})/remix')
PROJECT_PATH = re.compile(r'/p4/v1/projects/([0-9a-f]{32})/(latest|versions)')
SHARE_PATH = re.compile(r'/p4/v1/projects/([0-9a-f]{32})/(share|shares)')
STORE_PATH = re.compile(r'/p4/v1/store/([0-9a-f]{32})(?:/(cart|remix|remove|like|comments|comments/([0-9a-f]{32})/remove))?')
MAX_VOICE = 16000 * 2 * 15
VOICE_DB = Path('/config/.p4-maker/voice.sqlite3')
VOICE_LOCK = threading.Lock()
TURN_GUARD = threading.Lock()
IN_FLIGHT = {}
JOIN_SECONDS = 45
# The handheld caption font accepts one-byte ASCII glyphs.
CAPTION_PUNCTUATION = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                                    "–": "-", "—": "-", "…": "..."})


class RequestError(Exception):
    def __init__(self, status, message, *, code=None):
        self.status = status
        self.code = code
        super().__init__(message)


def token_digest():
    return os.environ.get('P4_MAKER_TOKEN_SHA256', '')


def additional_token_digests():
    """Read operator-managed additions; the original pairing remains independent."""
    name = os.environ.get('P4_MAKER_ADDITIONAL_TOKENS_FILE', '')
    if not name or not Path(name).is_absolute():
        return ()
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
                return ()
            raw = source.read(4097)
        if len(raw) > 4096:
            return ()
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {'sha256'}:
            return ()
        values = data['sha256']
        if (not isinstance(values, list) or len(values) > 16
                or any(not isinstance(value, str) or not re.fullmatch(r'[a-f0-9]{64}', value)
                       for value in values)):
            return ()
        return tuple(values)
    except (OSError, ValueError, TypeError, RecursionError):
        return ()


def require_device(headers):
    digest = token_digest()
    if not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise RequestError(404, 'Device workshop is disabled.')
    scheme, _, token = headers.get('Authorization', '').partition(' ')
    if scheme != 'Bearer' or not 32 <= len(token) <= 128 or not token.isascii():
        raise RequestError(401, 'Check the pairing token on the console.')
    supplied = hashlib.sha256(token.encode()).hexdigest()
    if hmac.compare_digest(supplied, digest):
        return supplied
    accepted = False
    for allowed in additional_token_digests():
        accepted |= hmac.compare_digest(supplied, allowed)
    if not accepted:
        raise RequestError(401, 'Check the pairing token on the console.')
    return supplied


def read_body(h, media_type, limit):
    if h.headers.get('Content-Type', '').lower() != media_type:
        raise RequestError(415, 'Unsupported request format.')
    length = h.headers.get('Content-Length', '')
    if not re.fullmatch(r'[0-9]{1,9}', length) or not 0 < int(length) <= limit:
        raise RequestError(400, 'Invalid request size.')
    body = h.rfile.read(int(length))
    if len(body) != int(length):
        raise RequestError(400, 'Request was interrupted. Please retry.')
    return body


def require_id(value):
    if not isinstance(value, str) or not IDENTITY.fullmatch(value):
        raise RequestError(400, 'Invalid console project or request ID.')
    return value


def console_caption(text):
    text = unicodedata.normalize('NFKD', text.translate(CAPTION_PUNCTUATION))
    return ''.join(char for char in text if not unicodedata.combining(char)).encode('ascii', 'replace').decode('ascii')


def voice_payload(h):
    if h.headers.get('Content-Type', '').lower() == 'application/vnd.gamechangers.p4-voice':
        body = read_body(h, 'application/vnd.gamechangers.p4-voice', MAX_VOICE + 4100)
        size = int.from_bytes(body[:4], 'big')
        if size > 4096 or len(body) < 4 + size + 2:
            raise RequestError(400, 'Invalid draft or voice recording.')
        draft = body[4:4 + size].decode('utf-8')
        pcm = body[4 + size:]
        if len(pcm) > MAX_VOICE or '\0' in draft:
            raise RequestError(400, 'Invalid draft or voice recording.')
        return pcm, draft
    return read_body(h, 'application/octet-stream', MAX_VOICE), None


def _bind_voice_project(project, owner):
    import p4_maker_jobs as maker
    with maker._db() as ownership:
        ownership.execute('BEGIN')
        maker._require_visible(ownership, project)
        if p4_native_course.bind_project(ownership, project, owner) or not p4_coach.lesson_enabled() or owner is None:
            return
        if ownership.execute('SELECT 1 FROM projects WHERE project=?', (project,)).fetchone():
            return  # An existing unclaimed library game keeps its original access.
        # Only a first workshop claim needs a writer. Recheck both facts after
        # releasing the read snapshot, since a removal or another claim can win.
        ownership.rollback()
        ownership.execute('BEGIN IMMEDIATE')
        maker._require_visible(ownership, project)
        p4_native_course.bind_project(ownership, project, owner, create=True)


def conversation(project, turn, pcm, draft=None, *, live=False, retry=False, welcome=None, actions=False, owner=None, session_id=None, _input=None):
    if _input is not None:
        import p4_voice_ingress
        if p4_voice_ingress.CURRENT.get() is not _input or not _input.lock_owned or not _input.committed:
            raise RequestError(409, "The progressive turn is not finalized.")
    if len(pcm) % 2:
        raise RequestError(400, 'The recording must contain complete 16-bit samples.')
    # Keep legacy raw PCM retries valid; bind the edited draft on framed turns.
    fingerprint = hashlib.sha256(pcm).hexdigest()
    if draft is not None:
        fingerprint += ':' + hashlib.sha256(draft.encode()).hexdigest()
    if welcome is not None:
        if not live or welcome not in p4_coach.WELCOME:
            raise RequestError(400, 'Unknown voice opening.')
        fingerprint += ':welcome-' + welcome
    if actions:
        fingerprint += ':actions-1'
    if owner is not None:
        _bind_voice_project(project, owner)
    key = (live, project, turn, owner if live else None)
    # The first socket can disappear while its model call is still running.
    # A second socket with the same input shares that result. A changed draft,
    # another active turn, or a workshop removal must never start a second call.
    joined_recovery = False
    while True:
        with TURN_GUARD:
            active = IN_FLIGHT.get(key)
            if active is None:
                if _input is None and not VOICE_LOCK.acquire(blocking=False):
                    raise RequestError(409, 'The workshop is busy. Your recording is saved. Tap Retry voice shortly.',
                                       code='voice_busy')
                response = Future()
                IN_FLIGHT[key] = (fingerprint, response)
                break
            previous_fingerprint, previous_response = active
            if previous_fingerprint != fingerprint:
                raise RequestError(409, 'This turn ID already belongs to another recording.')
        if not wait([previous_response], timeout=JOIN_SECONDS).done:
            raise RequestError(409, 'Still finishing this reply. Your recording is saved. Tap Retry voice shortly.',
                               code='voice_busy')
        try:
            return dict(previous_response.result())
        except RequestError as error:
            if error.code != 'voice_retry' or not retry or joined_recovery:
                raise
            joined_recovery = True
            # This explicit retry arrived while the native call was ending.
            # Claim or join its transcript-only recovery after the owner releases
            # the microphone. The persisted receipt selects the recovery path.
    failure = None
    try:
        result = _process_turn(project, turn, fingerprint, pcm, draft, live=live, retry=retry, welcome=welcome, actions=actions, owner=owner, session_id=session_id, _input=_input)
        return dict(result)
    except BaseException as error:
        failure = error
        raise
    finally:
        with TURN_GUARD:
            del IN_FLIGHT[key]
            if _input is None:
                VOICE_LOCK.release()
            if failure is None:
                response.set_result(result)
            else:
                response.set_exception(failure)


def _draft_history(stored, draft, owner=None):
    """Return only the uninterrupted branch behind this exact working draft."""
    import p4_voice_copy
    stored = [row for row in stored if p4_voice_copy.visible(row[3], owner)]
    if not stored or (draft is not None and stored[-1][2] != draft):
        return []
    start = len(stored) - 1
    while start:
        previous_brief = stored[start-1][2]
        parts = stored[start][3].split(':')
        # A framed turn's second fingerprint field binds its starting draft.
        # Raw-PCM clients continue the previous server draft.
        if len(parts) > 1 and re.fullmatch(r'[0-9a-f]{64}', parts[1]):
            if parts[1] != hashlib.sha256(previous_brief.encode()).hexdigest():
                break
        start -= 1
    return [row[:3] for row in stored[start:]]


def _context_free_reply(reply):
    # Only these generic continuations can be omitted without losing an option,
    # subject, control or other detail that gives the player's answer its meaning.
    return ' '.join(reply.casefold().split()).rstrip('.!?') in {
        'what next', 'what else', 'anything else', 'good, then what',
        'what else would you like to add', 'what would you like to add next',
    }


def _brief_from_caption(rows, draft, heard, *, live, welcome, unchanged):
    """Preserve the player's draft and only compact verified, server-added speech."""
    if unchanged:
        return draft if draft is not None else (rows[-1][2] if rows else '')
    player = 'Player: ' + heard
    if welcome == 'new' and not rows and not draft:
        choice = p4_coach.opening_choice(heard)
        if choice:
            player += f' (I chose to {choice}.)'
    if draft is None and rows:
        draft = rows[-1][2]
    if not draft:
        brief = player
    else:
        tail = '\n' + player
        brief = draft + tail
        if rows and draft == rows[-1][2] and rows[-1][0] in draft:
            with_question = draft + '\nCoach: ' + rows[-1][1] + '\n' + player
            if len(with_question.encode()) <= 4096:
                return with_question
            if not _context_free_reply(rows[-1][1]):
                tail = '\nCoach: ' + rows[-1][1] + tail
                brief = draft + tail
        # A player-edited draft is opaque, including any literal "Coach:" lines.
        # Follow only exact server-known append operations, in reverse order.
        old_draft = draft
        for earlier, newer in reversed(list(zip(rows, rows[1:]))):
            if len(brief.encode()) <= 4096 or old_draft != newer[2]:
                break
            appended = '\nPlayer: ' + newer[0]
            if old_draft not in (earlier[2] + appended,
                                 earlier[2] + '\nCoach: ' + earlier[1] + appended):
                break
            if old_draft != earlier[2] + appended and not _context_free_reply(earlier[1]):
                appended = '\nCoach: ' + earlier[1] + appended
            old_draft = earlier[2]
            tail = appended + tail
            brief = old_draft + tail
    if len(brief.encode()) > 4096:
        raise RequestError(422, 'Your idea is full. Build it or edit the draft, then try again.', code='brief_full')
    return brief


def _approved_plan(db, project, prompt):
    """Resolve the offer a child accepted, including a repeated 'I'm done' prompt."""
    import p4_live_voice as live
    row = db.execute('SELECT brief,reply,heard,turn FROM turns WHERE project=? ORDER BY rowid DESC LIMIT 1',
                     (project,)).fetchone()
    if not row or row[0].strip() != prompt.strip():
        return prompt
    brief, reply, heard, turn = row
    if reply != live.BUILD_QUESTION or live.completion_detail(heard) != '':
        return live.confirmed_plan(prompt, reply)
    # Repeating the fixed, spoken invitation leaves the draft unchanged. Follow
    # only those repeats, in one recorded visit and on the exact same draft.
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='voice_controls'").fetchone():
        return prompt
    binding = db.execute('SELECT visit FROM voice_controls WHERE project=? AND turn=?', (project, turn)).fetchone()
    if not binding or not binding[0]:
        return prompt
    older = db.execute('SELECT t.brief,t.reply,t.heard,c.visit,t.fingerprint FROM turns t LEFT JOIN voice_controls c '
                       'ON c.project=t.project AND c.turn=t.turn WHERE t.project=? ORDER BY t.rowid DESC',
                       (project,))
    for prior_brief, prior_reply, prior_heard, visit, fingerprint in older:
        if visit != binding[0] or prior_brief != brief:
            break
        if prior_reply != live.BUILD_QUESTION or live.completion_detail(prior_heard) != '':
            return live.confirmed_plan(prompt, prior_reply)
        if ':welcome-' in fingerprint:
            break
    return prompt


def _submitted_build_prompt(project, prompt):
    """An explicit Make Game accepts only the current branch's offered recap.

    The caller holds VOICE_LOCK and maker.submit's transaction. Never open the
    maker DB here. An edited/cleared draft and unrelated project remain opaque.
    """
    path = VOICE_DB.with_name('live-voice.sqlite3')
    if not path.is_file():
        return prompt
    with closing(sqlite3.connect('file:' + str(path) + '?mode=ro', uri=True, timeout=10)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='turns'").fetchone():
            return prompt
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='live_delivery'").fetchone():
            pending = db.execute('SELECT 1 FROM live_delivery WHERE project=? AND heard IS NOT NULL LIMIT 1',
                                 (project,)).fetchone()
            if pending:
                raise RequestError(409, 'Retry the saved voice reply before making the game.', code='voice_retry')
        approved = _approved_plan(db, project, prompt)
    if len(approved.encode()) > 4096:
        raise RequestError(422, 'The approved plan is too long. Shorten the draft and try Make Game again.', code='brief_full')
    return approved


def _voice_schema(db, live):
    db.execute('CREATE TABLE IF NOT EXISTS turns (project TEXT, turn TEXT, '
               'fingerprint TEXT, heard TEXT, reply TEXT, audio TEXT, brief TEXT, '
               'PRIMARY KEY(project, turn))')
    # The implicit rowid suffix lets SQLite read a game's latest turns in
    # order. Its unique (project, turn) index orders by random turn IDs.
    db.execute('CREATE INDEX IF NOT EXISTS voice_turns_project ON turns(project)')
    if live:
        db.execute('CREATE TABLE IF NOT EXISTS device_remix_questions (owner TEXT NOT NULL, project TEXT NOT NULL, '
                   'source TEXT NOT NULL, draft_hash TEXT NOT NULL, origin TEXT NOT NULL, details TEXT NOT NULL, '
                   'PRIMARY KEY(owner, project, source, draft_hash))')
        db.execute('CREATE TABLE IF NOT EXISTS voice_controls '
                   '(project TEXT, turn TEXT, fingerprint TEXT NOT NULL, payload TEXT NOT NULL, '
                   'visit TEXT, pending INTEGER NOT NULL, PRIMARY KEY(project,turn))')
        db.execute('CREATE TABLE IF NOT EXISTS voice_actions '
                   '(project TEXT, turn TEXT, payload TEXT NOT NULL, PRIMARY KEY(project,turn))')
        db.execute('CREATE TABLE IF NOT EXISTS build_intents '
                   '(project TEXT, turn TEXT, confirmed INTEGER, PRIMARY KEY(project,turn))')
        # An in-flight row reserves original microphone delivery across
        # a server restart. On success only its fingerprint/provider remain.
        db.execute('CREATE TABLE IF NOT EXISTS live_delivery '
                   '(project TEXT, turn TEXT, fingerprint TEXT NOT NULL, heard TEXT, provider TEXT, pending_reply TEXT, '
                   'PRIMARY KEY(project,turn))')


def _course_receipt_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS native_course_pending (
        project TEXT, turn TEXT, owner TEXT NOT NULL, mode TEXT, event TEXT NOT NULL,
        PRIMARY KEY(project,turn))''')


def _save_course_receipts(db, maker_db, receipt_lock):
    """Apply committed voice turns before returning a cached or newly spoken answer."""
    pending = db.execute('SELECT project,turn,owner,mode,event FROM native_course_pending ORDER BY rowid').fetchall()
    if not pending:
        return
    with maker_db() as course:
        course.execute('BEGIN IMMEDIATE')
        for project, turn, owner, mode, event in pending:
            p4_native_course.course_turn(course, owner, project, turn, mode, json.loads(event), save=True)
    with receipt_lock, db:
        db.executemany('DELETE FROM native_course_pending WHERE project=? AND turn=?',
                       ((row[0],row[1]) for row in pending))


def _input_history(project, draft, welcome, owner=None):
    path = VOICE_DB.with_name('live-voice.sqlite3')
    if not path.exists():
        return []
    # The opener and microphone can overlap. Reading an existing snapshot
    # must not wait for the finalizer that is itself waiting for this call.
    with closing(sqlite3.connect(path.absolute().as_uri() + '?mode=ro', uri=True)) as db:
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='turns'").fetchone():
            return []
        stored = list(reversed(db.execute('SELECT heard,reply,brief,fingerprint FROM turns WHERE project=? '
                                         'ORDER BY rowid DESC LIMIT 8',(project,)).fetchall()))
        rows = _draft_history(stored,draft,owner)
        history = [dict(heard=heard,reply=reply) for heard,reply,brief in rows]
        if history and not welcome:
            import p4_voice_copy
            previous = db.execute('SELECT turn,fingerprint FROM turns WHERE rowid=(SELECT max(rowid) FROM turns) '
                                  'AND project=? AND brief=?',(project,draft)).fetchone()
            if previous and p4_voice_copy.visible(previous[1], owner):history[-1]['resume_turn']=previous[0]
        return history


def _input_context(project, draft, welcome, owner):
    from p4_maker_jobs import project_voice_context
    history = _input_history(project, draft, welcome, owner)
    context = project_voice_context(project)
    context['native_course'] = bool(p4_coach.lesson_enabled() and owner)
    if welcome:context['opening_question']=p4_coach.WELCOME[welcome]
    return history,context


def _independent_remix(project, source, changes):
    prompt = 'Create an independent remix of this published game. ' + changes
    if len(prompt.encode()) > 4096:
        raise RequestError(422, 'Your remix idea is full. Please shorten the changes.', code='brief_full')
    return dict(version=1, type='remix', source_project=project, source_job=source,
                project=secrets.token_hex(16), job=secrets.token_hex(16), prompt=prompt)


def _process_turn(project, turn, fingerprint, pcm, draft, *, live, retry, welcome, actions, owner=None, session_id=None, _input=None):
    import p4_voice
    if live:
        import p4_live_voice
        import p4_voice_copy
    from p4_maker_jobs import _db, project_voice_context, project_player_help, require_visible_project
    require_visible_project(project)
    VOICE_DB.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = VOICE_DB.with_name('live-voice.sqlite3') if live else VOICE_DB
    db = _input.writer.connect() if _input is not None else p4_voice_storage.connect(path)
    receipt_lock = _input.receipt_lock if _input is not None else nullcontext()
    try:
        if _input is None:
            _voice_schema(db, live)
            if owner:
                _course_receipt_schema(db)
        if owner:
            _save_course_receipts(db, _db, receipt_lock)
        recover_input = False
        if live:
            import p4_voice_ingress
            provisional = p4_voice_ingress.previous(db,project,turn,owner,draft,welcome,actions,pcm,retry=retry)
            delivery = db.execute('SELECT fingerprint,heard,provider,pending_reply FROM live_delivery '
                                  'WHERE project=? AND turn=?', (project, turn)).fetchone()
            private_fingerprint = p4_voice_copy.private_receipt(fingerprint, owner) if owner else None
            if delivery and delivery[0] == private_fingerprint:
                fingerprint = private_fingerprint
            # This turn's own admitted sender may have just committed its
            # first delivery between the two reads. Retries still require the
            # matching persistent receipt for the supplied body.
            if delivery and delivery[0] == p4_voice_ingress.PENDING_FINGERPRINT and (provisional or _input is not None):
                # Keep the durable sentinel until final ASR. Older software fails
                # closed on its mismatched fingerprint instead of replaying audio.
                delivery = None
            elif delivery and delivery[0] != fingerprint:
                raise RequestError(409, 'This turn ID already belongs to another recording.')
            recover_input = provisional and _input is None and not delivery

        cached = db.execute('SELECT fingerprint,heard,reply,audio,brief FROM turns '
                            'WHERE project=? AND turn=?', (project, turn)).fetchone()
        if cached:
            if cached[0] != fingerprint:
                raise RequestError(409, 'This turn ID already belongs to another recording.')
            result = dict(zip(('heard', 'reply', 'audio', 'brief'), cached[1:]))
            if live:
                if not result['audio']:
                    raise RequestError(409, 'This live turn was already followed by another turn.')
                saved = db.execute('SELECT confirmed FROM build_intents WHERE project=? AND turn=?',
                                   (project, turn)).fetchone()
                result['build_intent'] = bool(saved and saved[0])
                result['check_intent'] = p4_live_voice.requested_check(result['heard'])
                action = db.execute('SELECT payload FROM voice_actions WHERE project=? AND turn=?',
                                    (project, turn)).fetchone()
                if action:
                    outcome = json.loads(action[0])
                    result['check_intent'] = outcome['check']
                    if outcome['action'] is not None:
                        result['action'] = outcome['action']
                if delivery and delivery[2]:
                    result['provider'] = delivery[2]
                if p4_live_voice.provider() == 'codex-realtime':
                    # Old provider labels did not prove speaker identity. Never
                    # replay an unproven narrator inside the current Cove visit.
                    provenance = db.execute('SELECT payload FROM voice_controls WHERE project=? AND turn=? '
                                            'AND fingerprint=? AND pending=0',(project,turn,fingerprint)).fetchone()
                    marker = json.loads(provenance[0]) if provenance else {}
                    audio_sha = hashlib.sha256(result['audio'].encode('ascii')).hexdigest()
                    if marker.get('audio_policy') != 'cove-or-cue-v1' or marker.get('audio_sha256') != audio_sha:
                        import p4_cove_speech
                        result['audio'] = p4_cove_speech.render(result['reply'])
                        result['provider'] = 'local'
            return result
        # A cached lost-response retry is read-only and must preserve the
        # successful retained input call for this visit's next microphone turn.
        if live and _input is None:
            p4_voice_ingress.admit_local(owner)
            import p4_voice_call_open
            if not p4_voice_call_open.close_for_legacy(owner, asynchronous=p4_voice_call_open.enabled()):
                raise RequestError(503,'The prepared live call could not be closed.',code='voice_retry')
        if live and _input is None and not p4_voice_ingress.close_retained(asynchronous=p4_voice_call_open.enabled(), owner=owner):
            raise RequestError(503,'The previous live call could not be closed.')
        if recover_input and not retry:
            raise RequestError(503,p4_live_voice.RETRY_MESSAGE,code='voice_retry')
        if live and delivery:
            if not delivery[1]:
                raise RequestError(409, 'A newer turn replaced this recording. Start a fresh turn.')
            if not retry:
                message = p4_live_voice.COACH_RETRY if delivery[2] == 'coach-pending' else p4_live_voice.RETRY_MESSAGE
                raise RequestError(503, message, code='voice_retry')
        pending_control = None
        if live and delivery and delivery[3]:
            saved_control = db.execute('SELECT payload FROM voice_controls WHERE project=? AND turn=? '
                                       'AND fingerprint=? AND pending=1', (project,turn,fingerprint)).fetchone()
            if saved_control:
                candidate = json.loads(saved_control[0])
                if candidate.get('heard') == delivery[1]:
                    newer_caption = db.execute('SELECT 1 FROM live_delivery WHERE project=? AND '
                        "heard IS NOT NULL AND length(trim(heard))>0 AND rowid>(SELECT rowid FROM live_delivery WHERE project=? AND turn=?) LIMIT 1",
                        (project,project,turn)).fetchone()
                    if newer_caption:
                        raise RequestError(409,'A newer spoken turn replaced this confirmation. Retry the latest saved turn.')
                    pending_control = candidate
        stored = list(reversed(db.execute('SELECT heard,reply,brief,fingerprint FROM turns WHERE project=? '
                                        'ORDER BY rowid DESC LIMIT 8', (project,)).fetchall()))
        # Raw-PCM clients omit their draft. Recover the committed full brief, including
        # typed choices that never appeared in a transcript. Framed clients explicitly
        # return their working copy; a cleared or rewritten copy starts a new dialogue.
        supplied_draft = draft
        rows = _draft_history(stored, draft, owner)
        if rows and draft is None:
            draft = rows[-1][2]
        history = [dict(heard=heard, reply=reply) for heard, reply, brief in rows]
        prepared = {}
        classroom = p4_coach.lesson_enabled()
        context = project_voice_context(project)
        context['native_course'] = bool(classroom and owner)
        confirmation_history = history
        if live and session_id and rows:
            previous_visit = db.execute('SELECT visit FROM voice_controls WHERE project=? AND turn= '
                '(SELECT turn FROM turns WHERE project=? ORDER BY rowid DESC LIMIT 1)',(project,project)).fetchone()
            if not previous_visit or previous_visit[0] != session_id:
                confirmation_history = []
                context['build_confirmation_current'] = False
        lesson_state = {}
        if classroom:
            db.execute('CREATE TABLE IF NOT EXISTS lesson_sessions (project TEXT PRIMARY KEY, state TEXT NOT NULL)')
            if draft:
                from arcade_lesson_turn import identify_starter
                # Suggestions in past coach replies are not the learner's starter choice.
                for line in reversed(draft.splitlines()):
                    if not line.startswith(('Coach:', 'Chosen lesson prompt:', 'Agreed game plan:')):
                        candidate = identify_starter(line)
                        if candidate:
                            context['draft_starter'] = candidate
                            break
            if rows:
                row = db.execute('SELECT state FROM lesson_sessions WHERE project=?', (project,)).fetchone()
                if row:
                    lesson_state = json.loads(row[0])

        def prepare(heard):
            nonlocal fingerprint
            if pending_control is not None and heard == pending_control['heard']:
                prepared.update(pending_control)
                return dict(kind='saved-control',accepted=False,reply=delivery[3])
            import p4_voice_controls
            import p4_voice_recall
            control_help = live and p4_voice_controls.query(heard)
            factual_lookup = live and p4_voice_recall.query(heard) is not None
            if factual_lookup:
                context['literal_recall_requested'] = True
            else:
                context.pop('literal_recall_requested', None)
            # This marker is created only after the authenticated final caption.
            if control_help:
                context['player_help_requested'] = True
            else:
                context.pop('player_help_requested', None)
            if control_help and prepared.get('player_help_query') != heard and not (delivery and delivery[3]):
                with timing.stage('playerHelpSource'):
                    context['player_help'] = project_player_help(project)
                prepared['player_help_query'] = heard
            if context.get('history_omitted') and prepared.get('recall_query') != heard:
                context.update(project_voice_context(project, query=heard))
                prepared['recall_query'] = heard
            kind = p4_live_voice.requested_action(heard) if live and not delivery and not recover_input else None
            if live and kind not in ('download', 'check'):
                source = context.get('latest_job')
                guard = p4_voice_copy.choose(db, owner, project, source, draft, heard, turn, explicit_remix=kind=='remix')
                if guard:
                    fingerprint = private_fingerprint
                    action = None
                    if guard.mode == 'copy' and actions and not delivery and not recover_input:
                        action = _independent_remix(project, source, guard.details)
                    elif guard.mode == 'copy':
                        guard = p4_voice_copy.Decision('ask', guard.origin, guard.details, p4_voice_copy.QUESTION)
                    prepared.update(heard=heard, brief=draft or '', check=False, build=False, completion=False,
                                    action=action, copy_guard=guard)
                    return dict(kind='clarify-copy', accepted=False, reply=guard.reply)
            check = kind == 'check'
            build = live and not delivery and not recover_input and p4_live_voice.confirmed_build(heard, confirmation_history, draft, after_welcome=bool(welcome))
            if build and context.get('state') in ('queued', 'building'):
                build, kind, check = False, 'check', True
            completion = p4_live_voice.completion_reply(heard, history, draft) if live and not delivery and not recover_input else None
            lesson = dict(kind='completion',accepted=False,reply=completion) if completion else None
            if classroom and not live:
                import p4_live_voice as voice_controls
                legacy_command = voice_controls.requested_action(heard) or voice_controls.confirmed_build(heard, history, draft)
            else:
                legacy_command = False
            mode = p4_native_course.command(heard) if classroom and owner and not recover_input else None
            event = None
            if mode:
                kind, build, check = None, False, False
            elif classroom and not kind and not build and not legacy_command and not control_help and not completion:
                from arcade_lesson_turn import lesson_turn
                if welcome == 'new' and not history and p4_coach.opening_choice(heard) == 'race':
                    context.update(draft_starter='track-racer', opening_starter=True)
                decision = lesson_turn(lesson_state, context, heard)
                if decision:
                    prepared['lesson_state'], lesson = decision
                    if owner:
                        event = p4_native_course.observe(lesson_state, decision[0], lesson, heard,
                                                        context.get('latest_job') if context.get('state') == 'ready' else None)
                    context['workshop_lesson'] = {
                        'starter':prepared['lesson_state']['starter'], 'stage':prepared['lesson_state']['stage'],
                        'question':lesson['question'], 'test':lesson['test'], 'facts':lesson['facts']}
            if mode or event:
                with _db() as course:
                    message = p4_native_course.course_turn(course, owner, project, turn, mode, event)
                if message:
                    if mode:
                        lesson = dict(kind='helper', accepted=False, prompt='', reply=message)
                    else:
                        lesson['reply'] = message
            prepared['helper_mode'], prepared['course_event'] = mode, event
            preserve = bool(kind) or build or factual_lookup or control_help or bool(lesson and not lesson['accepted'] and lesson['kind'] != 'starter')
            detail = p4_live_voice.completion_detail(heard) if completion else None
            brief = _brief_from_caption(rows, draft, detail if detail else heard, live=live, welcome=welcome,
                                        unchanged=False if detail else preserve)
            if lesson and lesson['kind'] in ('choice','use-example'):
                # The example may include optional art/rules the child never chose.
                if lesson['kind'] == 'choice':
                    plan = '\nLesson choice: ' + lesson['question'] + ' ' + lesson['label']
                else:
                    plan = '\nChosen lesson prompt: ' + lesson['prompt']
                if plan not in brief:
                    if len((brief + plan).encode()) > 4096:
                        raise RequestError(422, 'Your idea is full. Edit your draft and try again.', code='brief_full')
                    brief += plan
            if build and not welcome and confirmation_history and draft == rows[-1][2]:
                brief = _approved_plan(db, project, brief)
                if len(brief.encode()) > 4096:
                    raise RequestError(422, 'The approved plan is too long. Shorten the draft and confirm again.', code='brief_full')
            action = None
            if actions and live and (kind or build):
                action = {'version': 1, 'type': 'build' if build else kind, 'project': project}
                if kind == 'remix':
                    source_job = context.get('latest_job')
                    if isinstance(source_job, str) and IDENTITY.fullmatch(source_job):
                        action = _independent_remix(project, source_job, heard.strip())
                    else:
                        action = None
                elif kind == 'download' and not context.get('latest_job'):
                    action['type'] = 'check'
                if action is not None and action['type'] == 'check':
                    current_job = context.get('current_job')
                    if isinstance(current_job, str) and IDENTITY.fullmatch(current_job):
                        action['job'] = current_job
            prepared.update(heard=heard, brief=brief, check=check, build=build, action=action, completion=bool(completion))
            return lesson

        if live and not welcome and history and draft and p4_live_voice.provider() in ('chatgpt-native', 'codex-realtime'):
            # Only the most recently committed device turn can resume an open
            # chat, and only when this client returned its exact server brief.
            previous = db.execute('SELECT turn,fingerprint FROM turns WHERE rowid=(SELECT max(rowid) FROM turns)'
                                  ' AND project=? AND brief=?', (project, draft)).fetchone()
            if previous and p4_voice_copy.visible(previous[1], owner):
                history[-1]['resume_turn'] = previous[0]
        try:
            if live:
                def before_audio(heard):
                    with receipt_lock, db:
                        db.execute('INSERT INTO live_delivery (project,turn,fingerprint,heard) '
                                   'VALUES (?,?,?,?) ON CONFLICT(project,turn) DO UPDATE SET '
                                   'fingerprint=excluded.fingerprint,heard=excluded.heard',
                                   (project, turn, fingerprint, heard))

                def save_coach(heard, reply=None):
                    with receipt_lock, db:
                        db.execute("INSERT INTO live_delivery (project,turn,fingerprint,heard,provider,pending_reply) "
                                   "VALUES (?,?,?,?,'coach-pending',?) ON CONFLICT(project,turn) DO UPDATE SET "
                                   "fingerprint=excluded.fingerprint,heard=excluded.heard,provider='coach-pending',"
                                   "pending_reply=coalesce(excluded.pending_reply,pending_reply)",
                                   (project, turn, fingerprint, heard, reply))
                        if reply and prepared.get('heard') == heard and (prepared.get('build') or prepared.get('completion')):
                            outcome = {key: prepared[key] for key in ('heard','brief','check','build','action','completion')}
                            db.execute('INSERT INTO voice_controls VALUES (?,?,?,?,?,1) ON CONFLICT(project,turn) '
                                       'DO UPDATE SET fingerprint=excluded.fingerprint,payload=excluded.payload,visit=excluded.visit,pending=1',
                                       (project,turn,fingerprint,json.dumps(outcome,separators=(',',':')),session_id))

                options = {}
                if _input is not None or os.environ.get('P4_LIVE_CALL_OPEN')=='1':
                    options['native_admission']=lambda:p4_voice_ingress.native_ready(owner)
                if provisional and os.environ.get('P4_LIVE_CALL_OPEN')=='1':
                    finalized=db.execute('SELECT 1 FROM live_input WHERE project=? AND turn=? '
                                         'AND delivered=1 AND committed=1 AND cancelled=0',(project,turn)).fetchone()
                    if finalized:options['phone_recovery']=True
                if _input is not None:
                    options['input_session'] = _input
                    if os.environ.get('P4_LIVE_CALL_OPEN')=='1':options['phone_recovery']=True
                if recover_input:
                    options['recover_input'] = True
                mode = p4_live_voice.provider()
                if mode in ('chatgpt-native','codex-realtime','codex-local') or delivery:
                    options.update(on_caption=prepare, save_coach=save_coach)
                elif classroom or p4_voice_stream.negotiated():
                    options['on_caption'] = prepare
                if delivery:
                    options.update(recover_heard=delivery[1], recover_reply=delivery[3])
                elif mode in ('chatgpt-native','codex-realtime'):
                    options.update(before_audio=before_audio, owner=owner, session_id=session_id)
                if actions:
                    context['device_actions'] = True
                if welcome:
                    context['opening_question'] = p4_coach.WELCOME[welcome]
                answer = p4_live_voice.converse(pcm, history, context, draft or '',
                                                project=project, turn=turn, **options)
                if _input is not None:
                    timing.mark('inputProviderReturnedAt')
            else:
                coach_context = [*history, {'heard': supplied_draft[-650:], 'reply': ''}] if supplied_draft else history
                context['pending_idea'] = draft or ''
                options = {'game_context': context}
                if classroom or context.get('history_omitted'):
                    options['on_caption'] = prepare
                answer = p4_voice.converse(pcm, coach_context, **options)
        except p4_voice.NoSpeech as error:
            raise RequestError(422, 'I did not catch that. Please speak again.', code='no_speech') from error
        except p4_voice.VoiceUnavailable as error:
            if live and isinstance(error, (p4_live_voice.RetryWithCoach, p4_live_voice.RetryLiveConnection)):
                raise RequestError(503, str(error), code='voice_retry') from error
            if live and db.execute("SELECT 1 FROM live_delivery WHERE project=? AND turn=? AND provider='coach-pending'",
                                   (project,turn)).fetchone():
                raise RequestError(503, p4_live_voice.COACH_RETRY, code='voice_retry') from error
            raise RequestError(503, str(error)) from error
        if _input is not None and _input.cancelled.is_set():
            raise RequestError(409,'Voice was cancelled.',code='voice_cancelled')
        if prepared.get('heard') != answer['heard']:
            prepare(answer['heard'])
        result = {key: answer[key] for key in ('heard', 'reply')}
        brief = prepared['brief']
        result.update(audio=answer.get('audio') or '', brief=brief)
        course_change = prepared.get('helper_mode') or prepared.get('course_event')
        if _input is not None:
            timing.mark('inputReceiptWriteStartedAt')
        with receipt_lock, db:
            if course_change:
                # A build milestone or player observation can count only after its spoken turn is durable.
                db.execute('INSERT INTO native_course_pending VALUES (?,?,?,?,?)',
                           (project, turn, owner, prepared['helper_mode'], json.dumps(prepared['course_event'])))
            # Only the newest audio needs to survive a lost HTTP reply.
            db.execute("UPDATE turns SET audio='' WHERE project=? AND audio!=''", (project,))
            if _input is not None:
                timing.mark('inputReceiptWriterAcquiredAt')
            if live:
                guard = prepared.get('copy_guard')
                if guard and not p4_voice_copy.commit(db, guard, owner, project, context.get('latest_job'), draft):
                    raise RequestError(409, 'That copy question was already answered.')
                result['provider'] = answer.get('provider') or p4_live_voice.provider()
                provenance = {}
                if p4_live_voice.provider() == 'codex-realtime':
                    # This release pins native Cove and routes every fixed or
                    # recovered line through verified Cove/cue rendering. Bind
                    # that policy to these exact newly accepted bytes only.
                    provenance = dict(audio_policy='cove-or-cue-v1',
                        audio_sha256=hashlib.sha256(result['audio'].encode('ascii')).hexdigest())
                db.execute('DELETE FROM voice_controls WHERE project=? AND pending=1',(project,))
                db.execute('INSERT INTO voice_controls VALUES (?,?,?,?,?,0) ON CONFLICT(project,turn) '
                           'DO UPDATE SET payload=excluded.payload,visit=excluded.visit,pending=0',
                           (project,turn,fingerprint,json.dumps(provenance,separators=(',',':')),session_id))
                db.execute('UPDATE live_delivery SET heard=NULL,pending_reply=NULL WHERE project=? AND heard IS NOT NULL', (project,))
                db.execute('INSERT INTO live_delivery (project,turn,fingerprint,provider) VALUES (?,?,?,?) '
                           'ON CONFLICT(project,turn) DO UPDATE SET fingerprint=excluded.fingerprint,heard=NULL,provider=excluded.provider',
                           (project, turn, fingerprint, result['provider']))
                result['check_intent'] = prepared['check']
                result['build_intent'] = prepared['build']
                db.execute('INSERT INTO build_intents VALUES (?,?,?)', (project, turn, result['build_intent']))
                if prepared['action'] is not None:
                    result['action'] = prepared['action']
                outcome = {'check': prepared['check'], 'action': prepared['action']}
                db.execute('INSERT INTO voice_actions VALUES (?,?,?)',
                           (project, turn, json.dumps(outcome, separators=(',', ':'))))
            if classroom and ('lesson_state' in prepared or not rows):
                db.execute('INSERT INTO lesson_sessions(project,state) VALUES (?,?) ON CONFLICT(project) DO UPDATE SET state=excluded.state',
                           (project, json.dumps(prepared.get('lesson_state', {}))))
            db.execute('INSERT INTO turns VALUES (?,?,?,?,?,?,?)',
                       (project, turn, fingerprint, result['heard'], result['reply'],
                        result['audio'], brief))
            if _input is not None:
                timing.mark('inputReceiptRowsWrittenAt')
        if _input is not None:
            timing.mark('turnReceiptDurableAt')
        if course_change:
            _save_course_receipts(db, _db, receipt_lock)
        return result
    finally:
        db.close()


def author_access():
    import p4_maker_auth
    try:
        p4_maker_auth.require_authorization()
    except p4_maker_auth.SignInRequired as error:
        raise RequestError(503, str(error), code='sign_in_required') from error


def readiness():
    author_access()
    """Report local device-service readiness without submitting a model turn."""
    import p4_maker_jobs as jobs
    import p4_voice as voice
    if not jobs.worker_running() or not os.access(jobs.STORE, os.W_OK):
        raise RequestError(503, 'The workshop build worker is not ready.')
    compilers = list(jobs.COMPILERS.glob('*/riscv32-esp-elf/bin/riscv32-esp-elf-gcc'))
    if (len(compilers) != 1 or not os.access(compilers[0], os.X_OK)
            or not (jobs.SDK/'scripts/new-game.py').is_file() or not shutil.which(jobs.CODEX)):
        raise RequestError(503, 'The workshop game tools are not ready.')
    if (not shutil.which(voice.ASR) or not shutil.which(voice.TTS) or not shutil.which(voice.CODEX)
            or not Path(voice.MODEL).is_file()):
        raise RequestError(503, 'The workshop speech tools are not ready.')
    return {'service': 'p4-game-maker', 'paired': True}


def _before(query, pattern):
    if not query:
        return None
    match = re.fullmatch('before=(' + pattern + ')', query)
    if not match:
        raise RequestError(400, 'Invalid workshop page cursor.')
    return match[1]


def _error_reply(h, status, message, code=None):
    payload = {'error': message}
    if code:
        payload['code'] = code
    try:
        output = getattr(h, 'p4_voice_output', None)
        return output.fail(status, payload) if output is not None else h.reply(status, payload)
    except (BrokenPipeError, ConnectionResetError):
        # The retry socket can still consume the turn's persisted result.
        return


def dispatch(h, method):
    from p4_maker_jobs import (Conflict, RemovedProject, artifact, list_projects, project_icons, project_releases,
                               remove_project, rename_project, remix, remix_shared, status, submit)
    import p4_shared_games as shared
    import p4_maker_auth
    h.p4_voice_output = None
    legacy_admission = None
    try:
        owner = require_device(h.headers)
        if (method == 'POST' and os.environ.get('P4_DIRECT_WEBRTC') == '1'
                and h.path in (PREFIX+'live/open', PREFIX+'live/input', PREFIX+'live/turn')):
            import p4_webrtc_workshop
            if p4_webrtc_workshop.enabled():
                import p4_legacy_voice_ready
                p4_legacy_voice_ready.require(sys.modules[__name__])
                p4_webrtc_workshop.enter_legacy(sys.modules[__name__])
                legacy_admission = p4_webrtc_workshop
        if method == 'GET' and h.path == PREFIX + 'course':
            from workshop_store import serve_course
            return serve_course(h, remote=True)
        if method == 'GET' and h.path.startswith(PREFIX + 'os/tab5/'):
            import p4_os_releases
            return p4_os_releases.serve(h, h.path[len(PREFIX):], owner=owner)
        if method == 'GET' and h.path == PREFIX + 'ready':
            return h.reply(200, readiness())
        if method == 'GET' and h.path == PREFIX + 'capabilities':
            return h.reply(200, {'remix': True, 'store': shared.enabled()})
        path, _, query = h.path.partition('?')
        share_route = SHARE_PATH.fullmatch(path)
        store_route = STORE_PATH.fullmatch(path)
        if path == PREFIX + 'store' or share_route or store_route:
            if not shared.enabled():
                raise RequestError(404, 'Shared games are not enabled for this workshop.')
            if share_route:
                from p4_maker_jobs import _db
                with _db() as course:
                    p4_native_course.bind_project(course, share_route[1], owner)
            # Derive an opaque per-console social identity only after pairing succeeds.
            bearer = h.headers.get('Authorization', '').partition(' ')[2]
            actor = hashlib.sha256(b'p4-store-feedback-v1\0' + bearer.encode('ascii')).hexdigest()[:32]
            if method == 'GET' and path == PREFIX+'store' and (query=='view=games' or query.startswith('view=games&')):
                return h.reply(200, shared.browse(actor, _before(query[11:], '[0-9a-f]{32}')))
            if method == 'GET' and store_route and store_route[2]=='comments':
                return h.reply(200, shared.comments(store_route[1], actor, _before(query, '[0-9a-f]{32}')))
            if method == 'GET' and path == PREFIX + 'store':
                return h.reply(200, shared.catalog(_before(query, '[0-9a-f]{32}')))
            if method == 'GET' and share_route and share_route[2] == 'shares':
                return h.reply(200, shared.own_shares(share_route[1], _before(query, '[0-9a-f]{32}')))
            if query:
                raise RequestError(400, 'This shared game action has no page cursor.')
            if method == 'POST' and share_route and share_route[2] == 'share':
                body = json.loads(read_body(h, 'application/json', 2048))
                if (not isinstance(body, dict) or set(body) != {'share','job','description','confirm'}
                        or body['confirm'] is not True):
                    raise RequestError(400, 'Confirm sharing this verified game and its editable source.')
                return h.reply(201, shared.publish(share_route[1], require_id(body['job']),
                                                   require_id(body['share']), body['description'], actor=actor))
            if store_route:
                share, action, comment_id = store_route.groups()
                if method == 'POST' and (action in ('like','comments') or comment_id):
                    body = json.loads(read_body(h, 'application/json', 1024))
                    if not isinstance(body, dict):
                        raise RequestError(400, 'Invalid Store action.')
                    if action == 'like' and set(body)=={'liked'} and type(body['liked']) is bool:
                        return h.reply(200, shared.like(share, actor, body['liked']))
                    if action=='comments' and set(body)=={'id','text'}:
                        return h.reply(201, shared.add_comment(share, actor, require_id(body['id']), body['text']))
                    if comment_id and body=={'confirm':True} and body['confirm'] is True:
                        return h.reply(200, shared.remove_comment(share, actor, comment_id))
                    raise RequestError(400, 'Invalid Store feedback.')
                if method == 'GET' and action is None:
                    return h.reply(200, shared.listing(share, actor))
                if method == 'GET' and action == 'cart':
                    data = shared.download(share, actor)
                    h.send_response(200)
                    h.send_header('Content-Type', 'application/octet-stream')
                    h.send_header('Cache-Control', 'no-store')
                    h.send_header('Content-Length', str(len(data)))
                    h.end_headers()
                    h.wfile.write(data)
                    return
                if method == 'POST' and action == 'remix':
                    body = json.loads(read_body(h, 'application/json', 32768))
                    if not isinstance(body, dict) or set(body) != {'project','job','prompt'}:
                        raise RequestError(400, 'Choose new private project and job IDs and a remix request.')
                    return h.reply(202, remix_shared(require_id(body['job']), require_id(body['project']),
                                                     share, body['prompt'], owner=owner))
                if method == 'POST' and action == 'remove':
                    body = json.loads(read_body(h, 'application/json', 64))
                    if not isinstance(body, dict) or set(body) != {'confirm'} or body['confirm'] is not True:
                        raise RequestError(400, 'Confirm removing this game from shared games.')
                    return h.reply(200, shared.unpublish(share))
            raise RequestError(404, 'Unknown shared game action.')
        if method == 'GET' and h.path.startswith(PREFIX + 'live/action/'):
            kind = h.path[len(PREFIX + 'live/action/'):]
            if kind not in p4_coach.FEEDBACK:
                raise RequestError(404, 'Unknown game action.')
            return h.reply(200, p4_voice_stream.response_for(h, p4_coach.feedback(kind)))
        if method in ('GET', 'POST') and h.path in (PREFIX + 'live/welcome/new', PREFIX + 'live/welcome/returning'):
            project = None
            if method == 'POST':
                project = require_id(h.headers.get('X-P4-Project'))
                require_id(h.headers.get('X-P4-Voice-Session'))
                if h.headers.get('Transfer-Encoding') or h.headers.get('Content-Length', '0') != '0':
                    raise RequestError(400, 'Start voice takes an empty request.')
            h.reply(200, p4_voice_stream.response_for(h, p4_coach.welcome(h.path.rsplit('/', 1)[-1])))
            # This public-to-the-paired-device clip contains no project data.
            # Finish its response before the durable first-project commit so
            # the child can hear it while storage is working. Every real turn
            # still verifies ownership and removal before accessing any draft.
            if project and p4_coach.lesson_enabled():
                try:
                    _bind_voice_project(project, owner)
                except (Conflict, RemovedProject):
                    pass
                except (sqlite3.Error, OSError):
                    logging.warning('Voice project preparation unavailable; will retry on the real turn.')
            return
        if method == 'POST' and h.path.startswith(PREFIX+'live/webrtc/'):
            import p4_webrtc_workshop
            return p4_webrtc_workshop.dispatch(h,sys.modules[__name__],owner,h.path[len(PREFIX+'live/webrtc/'):])
        if method == 'POST' and h.path == PREFIX + 'live/open':
            import p4_voice_call_open
            if not p4_voice_call_open.enabled():raise RequestError(404,'Live call opening is disabled.')
            project=require_id(h.headers.get('X-P4-Project'))
            visit=require_id(h.headers.get('X-P4-Voice-Session'))
            body=json.loads(read_body(h,'application/json',32768))
            if not isinstance(body,dict) or set(body)!={'draft','welcome'}:
                raise RequestError(400,'Live call opening requires draft and welcome.')
            status,result=p4_voice_call_open.start(sys.modules[__name__],owner,project,visit,body['draft'],body['welcome'])
            return h.reply(status,result)
        if method == 'GET' and h.path == PREFIX + 'live/ready':
            import p4_live_voice
            import p4_voice
            direct = None
            if os.environ.get('P4_DIRECT_WEBRTC') == '1' and p4_live_voice.provider() == 'codex-realtime':
                import p4_legacy_voice_ready
                if h.headers.get('X-P4-Voice-Peer') == '1':
                    import p4_webrtc_call
                    p4_maker_auth.require_authorization()
                    if not p4_webrtc_call.available():
                        raise RequestError(503, 'Live voice needs the workshop sign-in.', code='voice_retry')
                    import p4_webrtc_workshop
                    p4_webrtc_workshop.prepare(owner)
                    state = p4_legacy_voice_ready.status()
                    direct = {'available':True, 'provider':'codex-realtime', 'webrtc_peer':1,
                              'legacy_voice':state or 'unverified'}
                    if state != 'ready':
                        return h.reply(200,direct)
                else:
                    p4_legacy_voice_ready.require(sys.modules[__name__])
            if direct is not None:
                selected_provider = direct['provider']
            else:
                try:
                    selected_provider = p4_live_voice.ready()
                except p4_voice.VoiceUnavailable as error:
                    if os.environ.get('P4_DIRECT_WEBRTC') == '1' and p4_live_voice.provider() == 'codex-realtime':
                        p4_legacy_voice_ready.unavailable()
                    raise RequestError(503, str(error)) from error
            features = direct or {'available': True, 'provider': selected_provider}
            features['audio_stream'] = True
            if selected_provider == 'codex-realtime':
                features['native_sessions'] = True
                import p4_webrtc_workshop
                if p4_webrtc_workshop.enabled(): features['webrtc_peer'] = 1
                import p4_voice_ingress
                if p4_voice_ingress.enabled(): features['input_stream'] = 1
                import p4_voice_call_open
                if p4_voice_call_open.enabled():features['call_open']=1
            return h.reply(200, features)
        if method == 'POST' and h.path == PREFIX + 'live/end':
            project = require_id(h.headers.get('X-P4-Project'))
            session_id = require_id(h.headers.get('X-P4-Voice-Session'))
            if h.headers.get('Transfer-Encoding') or h.headers.get('Content-Length', '0') != '0':
                raise RequestError(400, 'End voice takes an empty request.')
            import p4_live_voice
            import p4_voice_ingress
            if not p4_voice_ingress.end(owner,project,session_id):
                return h.reply(202, {'ended':False})
            if p4_live_voice.provider() == 'codex-realtime':
                import p4_voice_sessions
                if not p4_voice_sessions.end(owner, project, session_id):
                    return h.reply(202, {'ended': False})
            return h.reply(200, {'ended': True})
        if method == 'POST' and h.path == PREFIX + 'live/input':
            import p4_voice_ingress
            selected = h.headers.get('Accept') == p4_voice_stream.MEDIA_TYPE
            with p4_voice_stream.output_for(h, selected) as output, timing.capture(VOICE_DB.parent, output=output,
                    request=(h.headers.get('X-P4-Project'),h.headers.get('X-P4-Turn'),'input')
                    if os.environ.get('P4_LIVE_CALL_OPEN')=='1' else None):
                result = p4_voice_ingress.receive(h, __import__(__name__), owner)
                if result.get('aborted'):
                    return h.reply(200,result)
                for field in ('heard','reply'):
                    result[field] = console_caption(result[field])
                result = p4_voice_stream.response_for(h,result)
                return output.finish(result) if output is not None else h.reply(200,result)
        if method == 'POST' and h.path in (PREFIX + 'voice', PREFIX + 'live/turn'):
            live = h.path == PREFIX + 'live/turn'
            if live and h.headers.get('Content-Type', '').lower() != 'application/vnd.gamechangers.p4-voice':
                raise RequestError(415, 'Use a framed live voice recording.')
            project = require_id(h.headers.get('X-P4-Project'))
            turn = require_id(h.headers.get('X-P4-Turn'))
            session_id = h.headers.get('X-P4-Voice-Session') if live else None
            if session_id is not None:
                require_id(session_id)
            stream = live and h.headers.get('Accept') == p4_voice_stream.MEDIA_TYPE
            with p4_voice_stream.output_for(h, stream) as output, timing.capture(VOICE_DB.parent, output=output,
                    request=(project,turn,'retry' if h.headers.get('X-P4-Retry')=='1' else 'turn')
                    if live and os.environ.get('P4_LIVE_CALL_OPEN')=='1' else None):
                with timing.stage('readBody'):
                    pcm, draft = voice_payload(h)
                result = conversation(project, turn, pcm, draft, live=live,
                                      retry=h.headers.get('X-P4-Retry') == '1', welcome=h.headers.get('X-P4-Welcome'),
                                      actions=live and h.headers.get('X-P4-Actions') == '1', owner=owner,
                                      session_id=session_id)
                audio = result.get('audio') or ''
                timing.audio_sizes(len(pcm), len(audio) // 4 * 3 - audio[-2:].count('='))
                for field in ('heard', 'reply'):
                    result[field] = console_caption(result[field])
                result = p4_voice_stream.response_for(h,result)
                with timing.stage('writeReply'):
                    return output.finish(result) if output is not None else h.reply(200, result)
        if method == 'POST' and h.path == PREFIX + 'jobs':
            body = json.loads(read_body(h, 'application/json', 32768))
            if (not isinstance(body, dict) or set(body) != {'job', 'project', 'prompt'}
                    or not isinstance(body['prompt'], str) or not 1 <= len(body['prompt'].strip()) <= 4096):
                raise RequestError(400, 'Submit a project, job ID and a game idea of up to 4096 characters.')
            project = require_id(body['project'])
            request = require_id(body['job'])
            if not VOICE_LOCK.acquire(blocking=False):
                raise RequestError(409, 'Finish or retry the saved voice turn before making the game.', code='voice_busy')
            try:
                import p4_voice_ingress
                # A canceled microphone can acknowledge its receipt just before
                # the native sender retires. Let that handoff finish on this tap.
                if not p4_voice_ingress.native_ready(owner, seconds=0.25):
                    raise RequestError(409, 'The voice call is closing. Retry the saved game request.', code='voice_busy')
                job = submit(request, project, body['prompt'], owner=owner,
                             prepare_prompt=lambda prompt: _submitted_build_prompt(project, prompt))
            finally:
                VOICE_LOCK.release()
            return h.reply(202, job)
        fork = REMIX_PATH.fullmatch(h.path)
        if method == 'POST' and fork:
            body = json.loads(read_body(h, 'application/json', 32768))
            if not isinstance(body, dict) or set(body) != {'job', 'project', 'source_job', 'prompt'}:
                raise RequestError(400, 'Choose a source release, new project and job IDs, and a remix request.')
            result = remix(require_id(body['job']), require_id(body['project']), fork[1],
                           require_id(body['source_job']), body['prompt'], owner=owner)
            return h.reply(202, result)
        rename = RENAME_PATH.fullmatch(h.path)
        if method == 'POST' and rename:
            body = json.loads(read_body(h, 'application/json', 512))
            if not isinstance(body, dict) or set(body) != {'title'}:
                raise RequestError(400, 'Choose a private game display name.')
            return h.reply(200, rename_project(rename[1], body['title'], owner=owner))
        removal = REMOVE_PATH.fullmatch(h.path)
        if method == 'POST' and removal:
            body = json.loads(read_body(h, 'application/json', 64))
            if not isinstance(body, dict) or set(body) != {'confirm'} or body['confirm'] is not True:
                raise RequestError(400, 'Confirm removal from the workshop library.')
            if not VOICE_LOCK.acquire(blocking=False):
                raise RequestError(409, 'A voice turn is in progress. Finish it and try again.')
            try:
                result = remove_project(removal[1], owner=owner)
            finally:
                VOICE_LOCK.release()
            return h.reply(200, result)
        path, _, query = h.path.partition('?')
        if method == 'POST' and h.path == PREFIX + 'project-icons':
            body = json.loads(read_body(h, 'application/json', 256))
            if not isinstance(body, dict) or set(body) != {'jobs'}:
                raise RequestError(400, 'Choose game releases to preview.')
            return h.reply(200, project_icons(body['jobs'], owner=owner))
        if method == 'GET' and path == PREFIX + 'projects':
            background_scan = h.headers.get('X-P4-Projects-Page') == '16'
            result = list_projects(_before(query, '[0-9a-f]{32}'), owner=owner, background_scan=background_scan)
            if background_scan and not query and os.environ.get('P4_DIRECT_WEBRTC') == '1':
                import p4_webrtc_workshop
                p4_webrtc_workshop.prepare(owner)
            return h.reply(200, result)
        project = PROJECT_PATH.fullmatch(path)
        if method == 'GET' and project:
            if project[2] == 'latest':
                if query:
                    raise RequestError(400, 'A latest release has no page cursor.')
                return h.reply(200, project_releases(project[1], latest=True, owner=owner))
            cursor = _before(query, '[1-9][0-9]{0,17}')
            return h.reply(200, project_releases(project[1], before=int(cursor) if cursor else None, owner=owner))
        match = JOB_PATH.fullmatch(h.path)
        if method == 'GET' and match:
            if not match[2]:
                return h.reply(200, status(match[1], owner=owner))
            data = artifact(match[1], owner=owner)
            h.send_response(200)
            h.send_header('Content-Type', 'application/octet-stream')
            h.send_header('Cache-Control', 'no-store')
            h.send_header('Content-Length', str(len(data)))
            h.end_headers()
            h.wfile.write(data)
            return
        raise RequestError(404, 'Unknown device workshop route.')
    except RequestError as error:
        return _error_reply(h, error.status, str(error), error.code)
    except p4_maker_auth.SignInRequired as error:
        return _error_reply(h, 503, str(error), 'sign_in_required')
    except shared.NotOwner as error:
        return _error_reply(h, 403, str(error))
    except Conflict as error:
        return _error_reply(h, 409, str(error))
    except RemovedProject:
        return _error_reply(h, 410, 'This game was removed from the workshop library.')
    except KeyError:
        if h.path.startswith(PREFIX + 'store') or SHARE_PATH.fullmatch(h.path.partition('?')[0]):
            return _error_reply(h, 404, 'This shared release is not available.')
        if h.path.startswith(PREFIX + 'projects'):
            return _error_reply(h, 404, 'This workshop has no matching project or release.')
        return _error_reply(h, 404, 'Unknown job. Check your workshop address.')
    except (ValueError, RecursionError):
        return _error_reply(h, 400, 'Invalid game request or recording.')
    except (BrokenPipeError, ConnectionResetError):
        return
    except Exception:
        return _error_reply(h, 503, 'The workshop is unavailable. Try again.')
    finally:
        if legacy_admission is not None:
            legacy_admission.leave_legacy()


def recover():
    if re.fullmatch(r'[a-f0-9]{64}', token_digest()):
        import p4_maker_jobs
        try:
            for live in (False, True):
                db = p4_voice_storage.connect(VOICE_DB.with_name('live-voice.sqlite3') if live else VOICE_DB)
                try:
                    _voice_schema(db, live)
                    if live:
                        import p4_voice_ingress
                        if p4_voice_ingress.enabled():
                            # Group only opt-in startup schema preparation. The
                            # ordinary request path keeps its idempotent fallback.
                            db.execute('BEGIN IMMEDIATE')
                            p4_voice_ingress.schema(db)
                            _course_receipt_schema(db)
                            if p4_coach.lesson_enabled():
                                db.execute('CREATE TABLE IF NOT EXISTS lesson_sessions '
                                           '(project TEXT PRIMARY KEY,state TEXT NOT NULL)')
                    db.commit()
                finally:
                    db.close()
        except (OSError, sqlite3.Error):
            # Existing downloads/library stay available if voice disk setup fails.
            logging.warning('Voice storage warm-up unavailable; will retry on request.')
        # Optional local-only worker handshake; failure never blocks the API.
        try:
            import p4_local_speech
            p4_local_speech.warmup()
        except Exception:
            logging.warning('Local speech worker warm-up unavailable; direct speech remains available.')
        p4_maker_jobs.start()
        if os.environ.get('P4_LIVE_VOICE_MODE', '').strip() == 'codex-realtime':
            # Prime the optional local filter before the HTTP listener opens.
            import p4_voice_input
            p4_voice_input.warmup()


def start_service():
    """Prepare durable workshop state, then start optional voice checks in the background."""
    recover()
    if (not re.fullmatch(r'[a-f0-9]{64}',token_digest()) or os.environ.get('P4_DIRECT_WEBRTC') != '1'
            or os.environ.get('P4_LIVE_VOICE_MODE','').strip() != 'codex-realtime'):
        return
    import p4_cli_prime
    import p4_legacy_voice_ready
    try:
        p4_cli_prime.start()
    except (OSError, RuntimeError):
        p4_cli_prime.finished.set()
        logging.warning('Workshop CLI startup probe unavailable. Voice can initialize on demand.')
    p4_legacy_voice_ready.start(p4_cli_prime.finished)
