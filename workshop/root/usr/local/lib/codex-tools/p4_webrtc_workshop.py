"""Paired workshop signalling and transcript receipts for direct Tab5 voice."""

from contextlib import contextmanager
import atexit
import hashlib
import json
import os
import secrets
import sqlite3
import threading
import time

import p4_live_voice as voice
import p4_maker_auth
import p4_realtime_memory as memory
import p4_voice_copy as copies
import p4_voice_storage as storage
from p4_webrtc_call import Call, Standby, validate_offer

_guard = threading.RLock()
_active = None
_legacy_requests = 0
_native_arrived = threading.Condition()
MAX_TURNS = 256
MAX_SECONDS = 600
IDLE_SECONDS = 120
MAX_WORD_BYTES = 4096
RESUME_SECONDS = 24 * 3600


def enabled():
    return os.environ.get("P4_DIRECT_WEBRTC") == "1" and voice.provider() == "codex-realtime"


STANDBY_SECONDS = 75
_standby = None


def _credential_stamp():
    # Compare file identity only. A replaced subscription invalidates the spare.
    try:
        info = p4_maker_auth.AUTH_FILE.stat()
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns
    except OSError:
        return None


class _Slot:
    def __init__(self, owner, stamp):
        self.owner = owner
        self.stamp = stamp
        self.expires = time.monotonic() + STANDBY_SECONDS
        self.requested = threading.Event()
        self.stop = threading.Event()
        self.ready = threading.Event()
        self.session = None

    def run(self):
        global _standby
        try:
            p4_maker_auth.require_authorization()
            if self.stop.is_set():
                return
            self.session = Standby(self.stop.is_set, self.requested.is_set)
            self.ready.set()
            while not self.stop.wait(max(0, self.expires - time.monotonic())):
                with _guard:
                    if time.monotonic() >= self.expires:
                        break
        except Exception:
            # Startup is speculative. Leave the normal call path available.
            pass
        finally:
            with _guard:
                if _standby is self:
                    _standby = None
                self.ready.set()
                unused = self.session
            if unused is not None:
                unused.close()


def prepare(owner):
    """On Game Maker entry, load at most one empty CLI without blocking the UI."""
    global _standby
    # A broken optional voice configuration must never block the game library.
    if (os.environ.get("P4_DIRECT_WEBRTC") != "1"
            or os.environ.get("P4_LIVE_VOICE_MODE", "").strip() != "codex-realtime"
            or os.environ.get("P4_VOICE_STANDBY") == "0"):
        return
    stamp = _credential_stamp()
    if stamp is None:
        return
    with _guard:
        if _active or _legacy_requests:
            return
        if _standby is not None:
            if _standby.stamp != stamp:
                _standby.stop.set()
            elif _standby.owner == owner and not _standby.stop.is_set():
                _standby.expires = time.monotonic() + STANDBY_SECONDS
            return
        _standby = _Slot(owner, stamp)
        try:
            threading.Thread(target=_standby.run, daemon=True, name="p4-voice-standby").start()
        except RuntimeError:
            _standby = None


def _take_standby(owner, cancelled, deadline):
    global _standby
    with _guard:
        slot = _standby
        if slot is None or slot.owner != owner:
            return None
    # A fast tap may race startup. Wait only on the worker, never under
    # _guard, so End can still cancel opening and repeated taps coalesce.
    # Do not abort a healthy but still loading CLI to pay for a second
    # process launch. The whole opening shares the original visit deadline.
    slot.requested.set()
    while not slot.ready.is_set():
        if cancelled() or time.monotonic() >= deadline or slot.stop.is_set():
            slot.stop.set()
            return None
        slot.ready.wait(min(.05, max(0, deadline - time.monotonic())))
    with _guard:
        if slot is not _standby:
            return None
        _standby = None
        usable = (not slot.stop.is_set() and not cancelled()
                  and time.monotonic() < min(deadline, slot.expires)
                  and slot.stamp == _credential_stamp())
        slot.stop.set()
        if usable:
            session, slot.session = slot.session, None
            return session
    return None


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _normal(text):
    return " ".join(text.split())


@contextmanager
def _db(api):
    db = storage.connect(api.VOICE_DB.with_name("live-voice.sqlite3"))
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            api._voice_schema(db, True)
            db.execute("""CREATE TABLE IF NOT EXISTS direct_visits (
                visit TEXT PRIMARY KEY, project TEXT NOT NULL, owner TEXT NOT NULL, offer_hash TEXT NOT NULL,
                opening_draft TEXT NOT NULL, draft TEXT NOT NULL, seq INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""CREATE TABLE IF NOT EXISTS direct_turns (
                visit TEXT NOT NULL, seq INTEGER NOT NULL, turn TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY(visit,seq), UNIQUE(visit,turn))""")
            db.execute("""CREATE TABLE IF NOT EXISTS direct_transcripts (
                visit TEXT NOT NULL, role TEXT NOT NULL, seq INTEGER NOT NULL, words TEXT NOT NULL,
                PRIMARY KEY(visit,role,seq))""")
            db.execute("""CREATE TABLE IF NOT EXISTS direct_resume (
                visit TEXT PRIMARY KEY, opened_at INTEGER NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS direct_owner_project ON direct_visits(owner,project)")
            yield db
    finally:
        db.close()


def _text(value, *, empty=False):
    if (
        not isinstance(value, str)
        or (not empty and not value.strip())
        or "\0" in value
        or len(value.encode()) > MAX_WORD_BYTES
    ):
        raise ValueError("This voice turn is too long or incomplete.")
    return value


def _native(api, visit, role, words):
    if role not in ("user", "assistant") or not isinstance(words, str) or not words.strip():
        return
    # Keep ordinals aligned if an unusually long final cannot fit a receipt.
    if len(words.encode()) > MAX_WORD_BYTES or "\0" in words:
        words = ""
    with _db(api) as db:
        n = db.execute(
            "SELECT coalesce(max(seq),0)+1 FROM direct_transcripts WHERE visit=? AND role=?",
            (visit, role),
        ).fetchone()[0]
        if n <= MAX_TURNS:
            db.execute("INSERT INTO direct_transcripts VALUES(?,?,?,?)", (visit, role, n, words.strip()))
    with _native_arrived:
        _native_arrived.notify_all()


class Visit:
    def __init__(self, key, offer_hash):
        self.key = key
        self.offer_hash = offer_hash
        self.resume = False
        self.recovered_brief = None
        self.ready = threading.Event()
        self.cancel = threading.Event()
        self.retiring = False
        self.closed = threading.Event()
        self.session = None
        self.timer = None
        self.hard = time.monotonic() + MAX_SECONDS

    def arm(self):
        if self.timer:
            self.timer.cancel()
        self.timer = threading.Timer(min(IDLE_SECONDS, max(0, self.hard - time.monotonic())), self.retire)
        self.timer.daemon = True
        self.timer.start()

    def retire(self):
        global _active
        with _guard:
            if _active is not self:
                return True
            self.cancel.set()
            if self.timer:
                self.timer.cancel()
            if not self.ready.is_set() or self.retiring:
                return self.closed.is_set()
            self.retiring = True
            session = self.session
        clean = session is None or session.close()
        with _guard:
            if clean:
                self.closed.set()
                self.session = None
                if _active is self:
                    _active = None
            else:
                self.retiring = False
                self.timer = threading.Timer(1, self.retire)
                self.timer.daemon = True
                self.timer.start()
        return clean


def close_active():
    global _standby
    with _guard:
        active = _active
        if _standby is not None:
            _standby.stop.set()
            _standby = None
    if active:
        active.retire()


atexit.register(close_active)


def enter_legacy(api):
    global _legacy_requests
    with _guard:
        if _active:
            raise api.RequestError(409, "A direct voice call is open.", code="voice_busy")
        _legacy_requests += 1


def leave_legacy():
    global _legacy_requests
    with _guard:
        _legacy_requests -= 1


def _previous_closed(api, owner):
    import p4_voice_ingress as ingress
    import p4_voice_sessions

    if not api.VOICE_LOCK.acquire(blocking=False):
        return False
    try:
        return (
            ingress.native_ready(owner, 0)
            and ingress.close_retained(owner=owner)
            and p4_voice_sessions.close_for_input()
        )
    finally:
        api.VOICE_LOCK.release()


def _resume_draft(api, db, owner, project, draft, context):
    """Carry one corroborated design detail across a lost tablet receipt. No actions are created."""
    previous = db.execute(
        """SELECT v.visit,v.opening_draft,v.draft,v.seq,r.opened_at
           FROM direct_visits v LEFT JOIN direct_resume r ON v.visit=r.visit
           WHERE v.owner=? AND v.project=? ORDER BY v.rowid DESC LIMIT 1""",
        (owner, project),
    ).fetchone()
    if not previous:
        return draft
    visit, opening, accepted, seq, opened_at = previous
    now = int(time.time())
    if opened_at is None or not now - RESUME_SECONDS <= opened_at <= now:
        return draft
    if draft == accepted or (seq == 0 and draft == opening):
        base = accepted
    else:
        # The last regular POST may have committed before its HTTP response was
        # lost. Adopt its exact receipt only if it started from the submitted draft
        # and the signed-in call independently heard the same words.
        last = db.execute(
            """SELECT t.fingerprint,t.heard,s.words,d.result FROM direct_turns d
               JOIN turns t ON t.project=? AND t.turn=d.turn
               JOIN direct_transcripts s ON s.visit=d.visit AND s.seq=d.seq AND s.role='user'
               WHERE d.visit=? AND d.seq=?""",
            (project, visit, seq),
        ).fetchone()
        if not last or last[0].split(":")[1:2] != [_sha(draft)] or _normal(last[1]) != _normal(last[2]):
            return draft
        receipt = json.loads(last[3])
        if receipt.get("action") or receipt.get("build_intent") or receipt.get("confirm_on_screen"):
            return draft
        base = accepted
    finals = db.execute(
        """SELECT seq,words FROM direct_transcripts WHERE visit=? AND role='user'
           AND seq>? ORDER BY seq LIMIT 2""", (visit, seq)
    ).fetchall()
    if len(finals) != 1 or finals[0][0] != seq + 1:
        return base
    words = finals[0][1]
    guard = copies.choose(db, owner, project, context.get('latest_job'), base, words, visit,
                          explicit_remix=voice.requested_action(words) == 'remix')
    if guard:
        if guard.mode == 'remember':
            copies.commit(db, guard, owner, project, context['latest_job'], base)
        return base
    if not words or voice.requested_action(words) or memory.recall_question(words, base, context):
        return base
    previous_turn = db.execute(
        """SELECT t.heard,t.reply,t.brief,u.words,a.words FROM direct_turns d
           JOIN turns t ON t.project=? AND t.turn=d.turn
           JOIN direct_transcripts u ON u.visit=d.visit AND u.seq=d.seq AND u.role='user'
           JOIN direct_transcripts a ON a.visit=d.visit AND a.seq=d.seq AND a.role='assistant'
           WHERE d.visit=? AND d.seq=?""",
        (project, visit, seq),
    ).fetchone()
    rows = []
    if previous_turn:
        heard, reply, brief, native_heard, native_reply = previous_turn
        if brief == base and reply and not memory.recall_question(heard, brief, context) and _normal(heard) == _normal(native_heard) and _normal(reply) == _normal(native_reply):
            rows = [(heard, reply, brief)]
    # A context-free "yes" is not a new design detail. When the prior question
    # is corroborated, preserve a design answer and discard a build confirmation.
    history = [{"reply": rows[0][1]}] if rows else [{"reply": voice.BUILD_QUESTION}]
    detail = voice.completion_detail(words)
    if detail == "" or voice.confirmed_build(words, history, "a game"):
        return base
    try:
        return api._brief_from_caption(rows, base, detail or words, live=True, welcome=None, unchanged=False)
    except api.RequestError as error:
        if error.code == "brief_full":
            return base
        raise


def _answer(active, visit, answer):
    result = {"visit": visit, "answer_sdp": answer, "voice": "cove"}
    if active.recovered_brief is not None:
        result["recovered_brief"] = active.recovered_brief
    return result


def _open(api, key, body, *, resume=False):
    global _active
    owner, project, visit = key
    if not isinstance(body, dict) or set(body) != {"offer_sdp", "draft"}:
        raise ValueError("Voice needs an offer and a draft.")
    offer = validate_offer(body["offer_sdp"])
    draft = _text(body["draft"], empty=True)
    digest = _sha(offer)
    with _guard:
        stale = _active if _active and _active.session and _active.session.upstream_closed else None
    if stale:
        stale.retire()
    with _guard:
        existing = _active
        if existing:
            if existing.key != key or existing.offer_hash != digest or existing.resume != resume or existing.cancel.is_set():
                raise api.RequestError(409, "A voice call is already open.", code="voice_busy")
        else:
            if _legacy_requests:
                raise api.RequestError(409, "A voice turn is already open.", code="voice_busy")
            _active = Visit(key, digest)
            _active.resume = resume
        active = _active
    if existing:
        active.ready.wait(24)
        with _guard:
            session = active.session if not active.cancel.is_set() else None
        if session is None:
            raise api.RequestError(503, "Reconnect voice to continue.", code="voice_retry")
        if session.upstream_closed:
            active.retire()
            raise api.RequestError(409, "This voice call ended. Start a new voice visit.")
        with _db(api) as db:
            same = db.execute(
                "SELECT opening_draft FROM direct_visits WHERE visit=?", (visit,)
            ).fetchone()
            if not same or same[0] != draft:
                raise api.RequestError(409, "This voice opening changed.")
        with _guard:
            if active.cancel.is_set() or not active.session:
                raise api.RequestError(409, "This voice visit ended.")
            return _answer(active, visit, session.answer)
    call = None
    try:
        if not _previous_closed(api, owner):
            raise api.RequestError(409, "The previous voice call is closing.", code="voice_busy")
        api._bind_voice_project(project, owner)
        history, context = api._input_context(project, draft, None, owner)
        with _db(api) as db:
            if db.execute("SELECT 1 FROM direct_visits WHERE visit=?", (visit,)).fetchone():
                raise api.RequestError(409, "This voice visit has ended. Start a new visit.")
            initial = _resume_draft(api, db, owner, project, draft, context) if resume else draft
            db.execute(
                "INSERT INTO direct_visits(visit,project,owner,offer_hash,opening_draft,draft) VALUES(?,?,?,?,?,?)",
                (visit, project, owner, digest, draft, initial),
            )
            db.execute("INSERT INTO direct_resume VALUES(?,?)", (visit, int(time.time())))
        active.recovered_brief = initial if initial != draft else None
        if initial != draft:
            history = api._input_history(project, initial, None)
        deadline = time.monotonic() + 22
        standby = _take_standby(owner, active.cancel.is_set, deadline)
        if standby is None and (active.cancel.is_set() or time.monotonic() >= deadline):
            raise api.RequestError(409, "This voice visit ended while connecting.")
        connect = standby.activate if standby is not None else Call
        call = connect(
            project,
            visit,
            history,
            context,
            initial,
            offer,
            deadline=deadline,
            cancelled=active.cancel.is_set,
            on_transcript=lambda who, line: _native(api, visit, who, line),
        )
        with _guard:
            if active.cancel.is_set():
                raise api.RequestError(409, "This voice visit ended while connecting.")
            active.session = call
            active.ready.set()
            active.arm()
        return _answer(active, visit, call.answer)
    except BaseException as error:
        with _guard:
            active.cancel.set()
            active.session = call or getattr(error, "direct_call", None)
            active.ready.set()
        active.retire()
        raise


def _action(kind, project, context, heard):
    if not kind:
        return None
    action = {"version": 1, "type": kind, "project": project}
    if kind == "remix":
        source = context.get("latest_job")
        if not isinstance(source, str) or not voice_identity(source):
            return None
        action.update(
            source_project=project,
            source_job=source,
            project=secrets.token_hex(16),
            job=secrets.token_hex(16),
            prompt=("Create an independent remix of this published game. " + heard)
            .encode()[:4096]
            .decode("utf-8", errors="ignore"),
        )
    elif kind == "download" and not context.get("latest_job"):
        action["type"] = "check"
    if action["type"] == "check" and voice_identity(context.get("current_job")):
        action["job"] = context["current_job"]
    return action


def voice_identity(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def _save_turn(api, key, turn, body):
    from p4_maker_jobs import project_voice_context

    owner, project, visit = key
    if not isinstance(body, dict) or set(body) != {"seq", "heard", "reply"}:
        raise ValueError("A complete voice turn is required.")
    n = body["seq"]
    if type(n) is not int or not 1 <= n <= MAX_TURNS:
        raise ValueError("Invalid voice sequence.")
    heard = _text(body["heard"]).strip()
    reply = _text(body["reply"], empty=True).strip()
    digest = _sha(json.dumps([n, heard, reply], ensure_ascii=False, separators=(",", ":")))
    context = project_voice_context(project)
    # Local SCTP and the signed-in app-server carry the same final transcript
    # on separate paths. Briefly allow the corroborating event to catch up on
    # a possible command. Ordinary conversation never waits for it.
    with _guard:
        live_visit = bool(_active and _active.key == key and not _active.cancel.is_set())
    if live_visit and (
        voice.requested_action(heard)
        or copies.clarification_words(heard)
        or voice.confirmed_build(heard, [{"reply": voice.BUILD_QUESTION}], "idea")
    ):
        dbpath = api.VOICE_DB.with_name("live-voice.sqlite3")
        deadline = time.monotonic() + 0.6
        with _native_arrived:
            reader = sqlite3.connect(dbpath.absolute().as_uri() + "?mode=ro", uri=True)
            try:
                while not reader.execute(
                    "SELECT 1 FROM direct_transcripts WHERE visit=? AND role='user' AND seq=?", (visit, n)
                ).fetchone():
                    left = deadline - time.monotonic()
                    if left <= 0:
                        break
                    _native_arrived.wait(left)
            finally:
                reader.close()
    with _db(api) as db:
        row = db.execute(
            "SELECT draft,seq FROM direct_visits WHERE visit=? AND project=? AND owner=?",
            (visit, project, owner),
        ).fetchone()
        if not row:
            raise api.RequestError(404, "Voice visit unavailable.")
        for seq, identity, saved, content in db.execute(
            "SELECT seq,turn,digest,result FROM direct_turns WHERE visit=? AND (seq=? OR turn=?)",
            (visit, n, turn),
        ):
            if (seq, identity, saved) != (n, turn, digest):
                raise api.RequestError(409, "This voice turn already has different words.")
            return json.loads(content)
        draft, previous_seq = row
        if n != previous_seq + 1:
            raise api.RequestError(409, "Save the preceding voice turn first.", code="voice_sequence")
        if db.execute("SELECT 1 FROM turns WHERE project=? AND turn=?", (project, turn)).fetchone():
            raise api.RequestError(409, "This voice turn is already in use.")
        stored = list(
            reversed(
                db.execute(
                    "SELECT heard,reply,brief,fingerprint FROM turns WHERE project=? ORDER BY rowid DESC LIMIT 8",
                    (project,),
                ).fetchall()
            )
        )
        rows = api._draft_history(stored, draft, owner)
        history = [{"heard": h, "reply": r} for h, r, _ in rows]
        native = db.execute(
            "SELECT words FROM direct_transcripts WHERE visit=? AND role=? AND seq=?", (visit, "user", n)
        ).fetchone()
        latest = db.execute(
            "SELECT visit FROM direct_visits WHERE owner=? AND project=? ORDER BY rowid DESC LIMIT 1",
            (owner, project),
        ).fetchone()
        verified = bool(native and _normal(native[0]) == _normal(heard) and latest and latest[0] == visit)
        previous = db.execute(
            "SELECT words FROM direct_transcripts WHERE visit=? AND role=? AND seq=?",
            (visit, "assistant", n - 1),
        ).fetchone()
        confirmed_history = (
            history
            if history and previous and _normal(previous[0]) == _normal(history[-1]["reply"])
            else []
        )
        requested = voice.requested_action(heard)
        source = context.get('latest_job')
        guard = (copies.choose(db, owner, project, source, draft, heard, turn, explicit_remix=requested == 'remix')
                 if requested not in ('check', 'download') else None)
        build = not guard and verified and voice.confirmed_build(heard, confirmed_history, draft)
        if guard:
            action = None
            if verified:
                if not copies.commit(db, guard, owner, project, source, draft):
                    raise api.RequestError(409, 'That copy question was already answered.')
                if guard.mode == 'copy':
                    action = api._independent_remix(project, source, guard.details)
            reply = guard.reply if verified else copies.QUESTION
        else:
            action = _action("build" if build else requested if verified else None, project, context, heard)
        command_words = requested or voice.confirmed_build(heard, history, draft)
        detail = voice.completion_detail(heard)
        design_rows = [row for row in rows if not memory.recall_question(row[0], row[2], context)]
        brief = api._brief_from_caption(
            design_rows,
            draft,
            detail if detail else heard,
            live=True,
            welcome=None,
            unchanged=bool(guard) or (bool(command_words) and not detail) or memory.recall_question(heard, draft, context),
        )
        if build and confirmed_history:
            brief = voice.confirmed_plan(brief, confirmed_history[-1]["reply"])
        if len(brief.encode()) > 4096:
            raise api.RequestError(
                422, "Your idea is full. Make the game or edit the draft.", code="brief_full"
            )
        fingerprint = digest + ":" + _sha(draft) + ":direct-webrtc"
        if guard:
            fingerprint = copies.private_receipt(fingerprint, owner)
        result = {"visit": visit, "turn": turn, "seq": n, "brief": brief, "build_intent": bool(build)}
        if guard:
            result['reply'] = reply
        if action:
            result["action"] = action
        elif command_words and not guard:
            result["confirm_on_screen"] = True
        db.execute(
            "INSERT INTO turns VALUES(?,?,?,?,?,?,?)",
            (project, turn, fingerprint, heard, reply, "", brief),
        )
        db.execute("INSERT INTO build_intents VALUES(?,?,?)", (project, turn, int(build)))
        db.execute(
            "INSERT INTO direct_turns VALUES(?,?,?,?,?)",
            (visit, n, turn, digest, json.dumps(result, separators=(",", ":"))),
        )
        db.execute("UPDATE direct_visits SET seq=?,draft=? WHERE visit=?", (n, brief, visit))
    with _guard:
        if _active and _active.key == key and not _active.cancel.is_set():
            _active.arm()
    return result


def dispatch(h, api, owner, route):
    if not enabled():
        raise api.RequestError(404, "Direct voice is unavailable.")
    project = api.require_id(h.headers.get("X-P4-Project"))
    visit = api.require_id(h.headers.get("X-P4-Voice-Session"))
    key = (owner, project, visit)
    if route == "open":
        body = json.loads(api.read_body(h, "application/json", 96 * 1024))
        return h.reply(200, _open(api, key, body, resume=h.headers.get("X-P4-Resume-Draft") == "1"))
    if route == "turn":
        api._bind_voice_project(project, owner)
        turn = api.require_id(h.headers.get("X-P4-Turn"))
        body = json.loads(api.read_body(h, "application/json", 24 * 1024))
        return h.reply(200, _save_turn(api, key, turn, body))
    if route == "end":
        if h.headers.get("Transfer-Encoding") or h.headers.get("Content-Length", "0") != "0":
            raise ValueError("End voice takes an empty request.")
        with _guard:
            active = _active if _active and _active.key == key else None
        ended = not active or active.retire()
        return h.reply(200 if ended else 202, {"ended": bool(ended)})
    raise api.RequestError(404, "Unknown voice operation.")
