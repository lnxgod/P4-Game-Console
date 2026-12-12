"""Opt-in paired progressive microphone ingress; durable commit precedes all output."""
from contextvars import ContextVar
from contextlib import contextmanager
import hashlib
import copy
import socket
import os
import struct
import threading
import time
import p4_voice_timing as timing

MEDIA_TYPE = 'application/vnd.gamechangers.p4-voice-input'
PENDING_FINGERPRINT = 'input-stream-v1-pending'
MAX_PCM = 480000
MAX_PACKET = 8192
MAX_HTTP_BODY = 512 * 1024
BODY_SECONDS = 45
CURRENT = ContextVar('p4_voice_ingress', default=None)
_GUARD = threading.RLock()
_active = None
_retained = None
_cleanup_failed = False
_draining = set()
NATIVE_GRACE_SECONDS = 3.0
CONNECTING_GRACE_SECONDS = 10.0


def _abort(call):
    global _cleanup_failed
    try:clean=call.abort() is True
    except BaseException:clean=False
    if not clean:_cleanup_failed=True
    return clean


def enabled():
    return os.environ.get('P4_LIVE_INPUT_STREAM') == '1'


def schema(db):
    db.execute('CREATE TABLE IF NOT EXISTS live_input '
               '(project TEXT,turn TEXT,owner TEXT NOT NULL,visit TEXT NOT NULL,metadata TEXT NOT NULL,'
               'delivered INTEGER NOT NULL DEFAULT 0,committed INTEGER NOT NULL DEFAULT 0,'
               'bytes INTEGER,sha256 TEXT,cancelled INTEGER NOT NULL DEFAULT 0,prefix_bytes INTEGER,prefix_sha256 TEXT,'
               'PRIMARY KEY(project,turn))')
    columns={r[1] for r in db.execute('PRAGMA table_info(live_input)')}
    for name,kind in (('prefix_bytes','INTEGER'),('prefix_sha256','TEXT')):
        if name not in columns:db.execute('ALTER TABLE live_input ADD COLUMN '+name+' '+kind)


def metadata(draft, welcome, actions):
    import json
    return hashlib.sha256(json.dumps([draft,welcome,bool(actions)],ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


def previous(db, project, turn, owner, draft, welcome, actions, pcm, *, retry=False):
    """Check saved-body retries against any durable provisional delivery."""
    schema(db)
    row=db.execute('SELECT owner,metadata,delivered,committed,bytes,sha256,cancelled,prefix_bytes,prefix_sha256 '
                   'FROM live_input WHERE project=? AND turn=?',(project,turn)).fetchone()
    if not row:
        return False
    from p4_device_api import RequestError
    if row[0] != owner or row[1] != metadata(draft,welcome,actions):
        raise RequestError(409,'This turn ID belongs to another input.')
    if row[6]:
        raise RequestError(409,'This microphone turn was cancelled.',code='voice_cancelled')
    if row[7] is not None and (row[7]>len(pcm) or hashlib.sha256(pcm[:row[7]]).hexdigest()!=row[8]):
        raise RequestError(409,'The saved recording changed after microphone delivery.')
    if row[3] and (row[4] != len(pcm) or row[5] != hashlib.sha256(pcm).hexdigest()):
        raise RequestError(409,'This turn ID belongs to another recording.')
    if not row[3] and retry:
        # A complete ordinary saved-body retry is also an explicit finalization.
        # It can recover speech only after delivery; it can never resend the mic.
        with db:
            db.execute('UPDATE live_input SET committed=1,bytes=?,sha256=? WHERE project=? AND turn=?',
                       (len(pcm),hashlib.sha256(pcm).hexdigest(),project,turn))
    return bool(row[2])


class Body:
    """Strict HTTP/1.1 chunk decoder; protocol frames may cross HTTP chunks."""
    def __init__(self,h,cancelled=lambda:False):
        from p4_device_api import RequestError
        if (h.headers.get('Content-Type','').lower()!=MEDIA_TYPE or
                h.headers.get('X-P4-Input-Version')!='1' or
                h.headers.get('Transfer-Encoding','').lower()!='chunked' or
                h.headers.get('Content-Length') is not None):
            raise RequestError(400,'Use progressive microphone protocol version 1.')
        self.h=h;self.remaining=0;self.ended=False;self.total=0
        self.deadline=time.monotonic()+BODY_SECONDS;self.cancelled=cancelled

    def check(self):
        from p4_device_api import RequestError
        if self.cancelled():
            raise RequestError(409,'This microphone turn was cancelled.',code='voice_cancelled')
        if time.monotonic()>=self.deadline:
            raise RequestError(408,'The microphone upload timed out.',code='voice_retry')
        if hasattr(self.h,'connection'):
            self.h.connection.settimeout(max(.01,self.deadline-time.monotonic()))

    def raw(self,n):
        data=bytearray()
        while len(data)<n:
            self.check()
            # Buffered read(n) may perform many recv calls without returning;
            # read1 returns after one raw read so the absolute budget is checked.
            read=getattr(self.h.rfile,'read1',self.h.rfile.read)
            part=read(n-len(data))
            self.check()
            if not part:break
            data.extend(part)
        if len(data)!=n:
            self.check()
            from p4_device_api import RequestError
            raise RequestError(503,'The microphone upload was interrupted.',code='voice_retry')
        return bytes(data)

    def read(self,n):
        from p4_device_api import RequestError
        out=bytearray()
        while len(out)<n and not self.ended:
            if not self.remaining:
                line=bytearray()
                while len(line)<19 and not line.endswith(b'\r\n'):
                    line.extend(self.raw(1))
                line=bytes(line)
                if not line.endswith(b'\r\n') or len(line)>18:
                    raise RequestError(400,'Invalid microphone HTTP chunk.')
                digits=line[:-2]
                if not digits or any(c not in b'0123456789abcdefABCDEF' for c in digits):
                    raise RequestError(400,'Invalid microphone HTTP chunk.')
                self.remaining=int(digits,16)
                if self.remaining>MAX_HTTP_BODY-self.total:
                    raise RequestError(413,'The microphone HTTP chunk is too large.')
                if not self.remaining:
                    if self.raw(2)!=b'\r\n':
                        raise RequestError(400,'Microphone request trailers are not accepted.')
                    self.ended=True;break
            take=min(n-len(out),self.remaining)
            out.extend(self.raw(take));self.remaining-=take;self.total+=take
            if self.total>MAX_HTTP_BODY:
                raise RequestError(413,'The microphone request is too large.')
            if not self.remaining and self.raw(2)!=b'\r\n':
                raise RequestError(400,'Invalid microphone HTTP chunk boundary.')
        return bytes(out)

    def frame(self):
        from p4_device_api import RequestError
        header=self.read(5)
        if len(header)!=5:
            raise RequestError(503,'A finalized microphone frame is required.',code='voice_retry')
        kind=header[:1];size=int.from_bytes(header[1:],'big')
        limits={b'D':4096,b'P':MAX_PACKET+4,b'C':36,b'X':0}
        if kind not in limits or size>limits[kind]:
            raise RequestError(400,'Invalid microphone frame.')
        payload=self.read(size)
        if len(payload)!=size:
            raise RequestError(503,'The microphone frame was interrupted.',code='voice_retry')
        return kind,payload


class Lease:
    def __init__(self,api,project,turn,owner,visit,welcome,actions):
        import p4_voice_storage
        self.api=api;self.project=project;self.turn=turn;self.owner=owner;self.visit=visit
        # The admitted HTTP finalizer and its microphone sender must be able
        # to commit the first delivery marker while final recognition runs.
        self.writer=p4_voice_storage.Writer(api.VOICE_DB.with_name('live-voice.sqlite3'))
        self.welcome=welcome;self.actions=actions;self.draft=None
        self.cancelled=threading.Event();self.closed=threading.Event()
        self.call=None;self.delivered=False;self.committed=False;self.pcm=bytearray()
        # The microphone sender and HTTP owner share this database writer.
        # Serialize only durable state updates, never network or model work.
        self.receipt_lock = threading.Lock()
        self._receipts_closed = False
        self._verified_recording = None
        self.sender=None;self._chunks=0;self._state_lock=threading.RLock();self._pcm_lock=threading.Lock();self._discarded=False;self._watched=False;self._released=threading.Event()
        self.lock_owned=False;self.complete=False;self.hard_deadline=0;self.context={};self.seed_context={};self.result=None;self.connection=None

    @property
    def key(self):return self.owner,self.project,self.visit

    @contextmanager
    def db(self, *, immediate=False):
        db=self.writer.connect()
        try:
            with db:
                if immediate:
                    db.execute('BEGIN IMMEDIATE')
                schema(db)
                yield db
        finally:
            db.close()

    def reserve(self,draft):
        self.draft=draft
        # On a fresh or older store, commit all schema changes together with
        # the reservation before this turn can send its first microphone byte.
        with self.db(immediate=True) as db:
            self.api._voice_schema(db,True)
            if self.owner:
                self.api._course_receipt_schema(db)
            if db.execute('SELECT 1 FROM live_delivery WHERE project=? AND turn=?',(self.project,self.turn)).fetchone():
                raise self.api.RequestError(503,'Retry the saved finalized recording.',code='voice_retry')
            if db.execute('SELECT 1 FROM live_input WHERE project=? AND turn=?',(self.project,self.turn)).fetchone():
                raise self.api.RequestError(503,'Retry the saved finalized recording.',code='voice_retry')
            db.execute('INSERT INTO live_input(project,turn,owner,visit,metadata) VALUES(?,?,?,?,?)',
                       (self.project,self.turn,self.owner,self.visit,metadata(draft,self.welcome,self.actions)))

    def mark_delivery(self):
        if self.cancelled.is_set():
            raise self.api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
        with timing.stage('inputFirstDeliveryReceipt'), self.receipt_lock:
            if self.cancelled.is_set() or self._receipts_closed:
                raise self.api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
            if self.delivered:
                return
            with self._pcm_lock:
                prefix = bytes(self.pcm)
            with self.db() as db:
                db.execute('UPDATE live_input SET delivered=1,prefix_bytes=?,prefix_sha256=? WHERE project=? AND turn=?',
                           (len(prefix),hashlib.sha256(prefix).hexdigest(),self.project,self.turn))
                db.execute('INSERT INTO live_delivery(project,turn,fingerprint,provider) VALUES(?,?,?,?) ON CONFLICT(project,turn) DO NOTHING',
                           (self.project,self.turn,PENDING_FINGERPRINT,'codex-realtime'))
                # If the final frame arrived while the sender was saving its
                # prefix, flush both facts together before any original audio.
                with self._pcm_lock:
                    recording = self._verified_recording
                if recording and not self.committed:
                    self._write_commit(db, recording)
            self.delivered = True
            if recording:
                self.committed = True
        timing.mark('inputDeliveredAt')

    def _write_commit(self, db, recording):
        db.execute('UPDATE live_input SET committed=1,bytes=?,sha256=? WHERE project=? AND turn=?',
                   (*recording,self.project,self.turn))

    def open(self, cancelled=None):
        global _retained,_cleanup_failed
        cancelled=cancelled or self.cancelled.is_set
        import p4_codex_realtime_input
        import p4_voice_sessions as sessions
        if _cleanup_failed:
            raise self.api.RequestError(503,'The previous live call could not be closed.')
        history,context=self.api._input_context(self.project,self.draft,self.welcome,self.owner)
        self.context=context;self.seed_context=copy.deepcopy(context)
        import p4_voice_call_open
        prepared=p4_voice_call_open.adopt(self.key,history,context,self.draft,self.welcome,self.api)
        if prepared:
            self.call,self.hard_deadline=prepared
            timing.mark('callOpenAdoptedAt')
        with _GUARD:
            saved,_retained=_retained,None
            if saved:saved['timer'].cancel()
        if saved:
            previous=history[-1] if history else {}
            reusable=(saved['key']==self.key and saved['hard']-time.monotonic()>81 and
                      saved['context']==sessions._context(context) and previous.get('resume_turn')==saved['turn'] and
                      sessions._previous(previous.get('heard',''),previous.get('reply',''))==saved['text'])
            if reusable:
                self.call=saved['call'];self.hard_deadline=saved['hard']
                timing.mark('inputRetainedAdoptedAt')
            elif not _abort(saved['call']):
                _cleanup_failed=True
                raise self.api.RequestError(503,'The previous live call could not be closed.')
        if not sessions.close_for_input():
            raise self.api.RequestError(409,'Another live voice turn is active.',code='voice_busy')
        if self.call is None:
            timing.mark('inputFreshCallAt')
            self.hard_deadline=time.monotonic()+180
            try:
                self.call=p4_codex_realtime_input.Session(self.project,self.turn,history,context,self.draft,
                              deadline=time.monotonic()+25,cancelled=cancelled)
            except BaseException as error:
                if getattr(error,'cleanup_verified',False) is not True:_cleanup_failed=True
                raise
        timing.mark('inputCallReadyAt')
        self.call.begin(self.turn,deadline=min(self.hard_deadline,time.monotonic()+45),cancelled=cancelled)

    def start_sender(self):
        """Only the resource worker may wait on native setup or microphone RPCs."""
        from p4_voice_sender import Sender
        def open_call(cancelled):
            import p4_voice_call_open
            try:
                if not native_ready(self.owner, 29, cancelled, opening=False):
                    raise self.api.RequestError(503,'The previous live call is closing.',code='voice_retry')
                with timing.stage('callOpenWait'):
                    p4_voice_call_open.wait(self.key,self.api,cancelled)
                if cancelled():raise self.api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
                self.open(cancelled)
                return self.call
            except BaseException as error:
                call,self.call=self.call,None
                clean=_abort(call) if call is not None else not _cleanup_failed
                try:error.cleanup_verified=clean
                except Exception:pass
                raise
        def feed_call(call,offset,pcm,cancelled):
            with timing.accumulated('inputPeerFeed'):
                call.feed(pcm,offset=offset,deadline=time.monotonic()+20,
                          cancelled=cancelled,before_audio=self.mark_delivery)
        def seal_call(call,count,sha,cancelled):
            with timing.stage('inputPeerSeal'):
                call.seal(audio_bytes=count,audio_sha256=sha,deadline=time.monotonic()+20,cancelled=cancelled)
        self.sender=Sender(open_call,feed_call,seal_call,_abort,self.cancelled.is_set).start()

    def feed(self,offset,pcm):
        with self._pcm_lock:
            if offset!=len(self.pcm) or not pcm or len(pcm)>MAX_PACKET or len(pcm)%2 or len(self.pcm)+len(pcm)>MAX_PCM or self._chunks>=1024:
                raise self.api.RequestError(400,'Invalid microphone PCM offset or size.')
            self.pcm.extend(pcm);self._chunks+=1
            if offset == 0:
                timing.mark('inputFirstFrameAt')
        if self.sender is not None:
            # A failed provider must not prevent the authenticated recording
            # reaching its durable commit and local ASR. Never reopen/replay.
            try:self.sender.feed(offset,pcm)
            except RuntimeError:pass
            return
        if self.call is None:self.open()
        self.call.feed(pcm,offset=offset,deadline=time.monotonic()+20,
                       cancelled=self.cancelled.is_set,before_audio=self.mark_delivery)

    def wait_native_ready(self,seconds=None):
        if self.sender is None:return True
        if seconds is None:
            import p4_voice_call_open
            # Short first answers can finish while Talk is still connecting.
            # Only the explicit opener for this visit gets the extra time.
            seconds = (CONNECTING_GRACE_SECONDS if p4_voice_call_open.connecting(self.key)
                       else NATIVE_GRACE_SECONDS)
        with timing.stage('inputNativeGrace'):
            deadline=time.monotonic()+seconds
            while not self.sender.ready.is_set():
                if self.cancelled.is_set() or self.sender.done.is_set() or time.monotonic()>=deadline:return False
                self.sender.ready.wait(min(.02,max(0,deadline-time.monotonic())))
            try:self.call=self.sender.get_call()
            except RuntimeError:return False
        return True

    def commit(self,count,digest):
        if count!=len(self.pcm) or count<2 or hashlib.sha256(self.pcm).digest()!=digest:
            raise self.api.RequestError(400,'The saved microphone recording does not match its commit.')
        timing.mark('inputFinalFrameReceivedAt')
        recording = (count, digest.hex())
        with self._pcm_lock:
            self._verified_recording = recording
        if self.sender is not None:
            # The peer can finish playing these already verified microphone
            # bytes while SQLite flushes. Only finish() can release an answer,
            # and it requires a successful commit.
            try:
                self.sender.seal(count, digest.hex())
            except RuntimeError:
                pass  # Preserve the saved turn when the native peer is gone.
        with timing.stage('inputCommitReceipt'), self.receipt_lock:
            if not self.committed:
                with self.db() as db:
                    self._write_commit(db, recording)
                self.committed = True
        timing.mark('inputCommittedAt')
        timing.input_size(count)
        if self.sender is None:
            self.call.seal(audio_bytes=count,audio_sha256=digest.hex(),deadline=time.monotonic()+20,
                           cancelled=self.cancelled.is_set)

    def finish(self,heard,deadline,emit_audio):
        if not self.committed or self.cancelled.is_set():
            raise self.api.RequestError(409,'Voice was not finalized.',code='voice_cancelled')
        return self.call.finish(audio_bytes=len(self.pcm),audio_sha256=hashlib.sha256(self.pcm).hexdigest(),
                    heard=heard,deadline=min(deadline,self.hard_deadline-8),cancelled=self.cancelled.is_set,emit_audio=emit_audio)

    def context_changed(self,context):
        import p4_voice_sessions as sessions
        return (bool(self.seed_context.get('history_omitted')) or
                sessions._context(context)!=sessions._context(self.seed_context) or
                context.get('workshop_lesson')!=self.seed_context.get('workshop_lesson'))

    def discard(self):
        global _cleanup_failed
        with self._state_lock:
            sender=self.sender
            if sender is not None:
                import p4_voice_call_open
                self._discarded=True
                sender.discard()
                p4_voice_call_open.discard(self.key)
                self._watch_sender(sender)
                return
            if self.call is not None:
                call,self.call=self.call,None
                if not _abort(call):
                    _cleanup_failed=True
                    raise self.api.RequestError(503,'The provisional live call could not be closed.')

    def _watch_sender(self,sender):
        # Caller holds _state_lock; publish ownership before the closer can run.
        if self._watched:return
        self._watched=True
        with _GUARD:_draining.add(self)
        def watch():
            global _cleanup_failed
            sender.done.wait()
            if sender.cleanup_verified is not True:_cleanup_failed=True
            with self._state_lock:self.call=None
            with _GUARD:_draining.discard(self)
            self._released.wait()
            self.closed.set()
        try:threading.Thread(target=watch,name='p4-mic-retire',daemon=True).start()
        except BaseException:
            # The sender still owns teardown, but admission cannot be verified.
            _cleanup_failed=True
            raise

    def cancel(self):
        # The processing connection owns the durable writer lock; cancellation
        # must signal immediately rather than wait for that same writer.
        self.cancelled.set()
        if self.sender is not None:self.discard()
        if self.connection is not None:
            try:self.connection.shutdown(socket.SHUT_RD)
            except OSError:pass

    def close(self):
        global _retained,_cleanup_failed
        import p4_voice_sessions as sessions
        bookkeeping_ok=False
        try:
            with self.receipt_lock:
                self._receipts_closed = True
                save_prefix = self.delivered and not self.committed
                cancelled = self.cancelled.is_set() and self.draft is not None
                if save_prefix or cancelled:
                    with self.db() as db:
                        if save_prefix:
                            db.execute('UPDATE live_input SET prefix_bytes=?,prefix_sha256=? WHERE project=? AND turn=?',
                                       (len(self.pcm),hashlib.sha256(self.pcm).hexdigest(),self.project,self.turn))
                        if cancelled:
                            db.execute('UPDATE live_input SET cancelled=1 WHERE project=? AND turn=? AND NOT EXISTS '
                                       '(SELECT 1 FROM turns WHERE project=? AND turn=?)',
                                       (self.project,self.turn,self.project,self.turn))
            bookkeeping_ok=True
        finally:
            with self._state_lock:
                retain=(bookkeeping_ok and self.complete and not self.cancelled.is_set() and
                        not self._discarded and self.hard_deadline-time.monotonic()>81)
                if self.sender is not None:
                    if retain:
                        try:
                            self.call=self.sender.take()
                            self.sender=None  # The existing retained slot now owns it.
                        except RuntimeError:self.discard()
                    else:
                        # Once the reply is durable the sender can retire an
                        # expiring peer behind the usual admission barrier.
                        # Waiting for browser shutdown here holds the console
                        # in Speaking even after all the audio has played.
                        self.discard()
            # Durable bookkeeping may fail (disk full, I/O, writer failure).
            # An owned call must still be closed before admission is released.
            try:
                if self.sender is None and self.call is not None and retain and not self.cancelled.is_set():
                    saved={'call':self.call,'key':self.key,'hard':self.hard_deadline,
                           'context':sessions._context(self.context),'turn':self.turn,
                           'text':sessions._previous(self.result['heard'],self.result['reply'])}
                    timer=threading.Timer(min(40,self.hard_deadline-time.monotonic()),lambda:close_retained(saved))
                    timer.daemon=True;saved['timer']=timer
                    with _GUARD:
                        _retained=saved
                        try:timer.start()
                        except BaseException:
                            _retained=None
                            raise
                        self.call=None
            finally:
                try:
                    if self.sender is None and self.call is not None:
                        call,self.call=self.call,None
                        if not _abort(call):
                            raise self.api.RequestError(503,'The live call could not be closed.')
                finally:
                    self._released.set()
                    if self.sender is None:self.closed.set()


def close_retained(expected=None, *, asynchronous=False, owner=None):
    global _retained,_cleanup_failed
    record=None
    with _GUARD:
        saved=_retained
        if saved and owner is not None and saved['key'][0]!=owner:return False
        if expected is not None and saved is not expected:return True
        if saved:
            record=type('RetiringCall',(),{})()
            record.key=saved['key'];record.closed=threading.Event()
            _draining.add(record)
        _retained=None
        if saved:saved['timer'].cancel()
    if record is not None:
        def retire():
            try:_abort(saved['call'])
            finally:
                with _GUARD:_draining.discard(record)
                record.closed.set()
        if asynchronous:
            try:threading.Thread(target=retire,name='p4-call-retire',daemon=True).start()
            except BaseException:retire()  # Exceptional startup still has one owner.
        else:retire()
        return not _cleanup_failed
    if saved and not _abort(saved['call']):
        _cleanup_failed=True
    return not _cleanup_failed


def admit_local(owner,api=None):
    if api is None:
        import p4_device_api as api
    with _GUARD:
        if _cleanup_failed:raise api.RequestError(503,'The previous live call could not be closed.')
        if len(_draining)>=4 or any(item.key[0]!=owner for item in _draining):
            raise api.RequestError(409,'Another voice visit is closing.',code='voice_busy')


def native_ready(owner,seconds=NATIVE_GRACE_SECONDS,cancelled=lambda:False,*,opening=True):
    import p4_voice_call_open
    deadline=time.monotonic()+seconds
    while True:
        with _GUARD:ready=not _draining and not _cleanup_failed
        if ready and (not opening or p4_voice_call_open.idle(owner)):return True
        if _cleanup_failed or cancelled() or time.monotonic()>=deadline:return False
        time.sleep(.01)


def end(owner,project,visit):
    import p4_voice_call_open
    key=(owner,project,visit)
    opening_closed=p4_voice_call_open.end(owner,project,visit)
    with _GUARD:lease=_active
    active_closed=True
    if lease is not None and lease.key==key:
        # A prior draining turn must never hide the newer active microphone.
        lease.cancel()
        active_closed=lease.closed.wait(.1)
    # Completion may transfer to retained just before the End signal.
    with _GUARD:saved=_retained
    retained_closed=True
    if saved is not None and saved['key']==key:retained_closed=close_retained(saved)
    with _GUARD:draining=any(item.key==key for item in _draining)
    return opening_closed and active_closed and retained_closed and not draining and not _cleanup_failed


def receive(h,api,owner):
    global _active
    if not enabled():raise api.RequestError(404,'Progressive microphone input is disabled.')
    import p4_live_voice
    import p4_voice
    if p4_live_voice.ready()!='codex-realtime':raise api.RequestError(503,'Live microphone input is unavailable.')
    project=api.require_id(h.headers.get('X-P4-Project'));turn=api.require_id(h.headers.get('X-P4-Turn'))
    visit=api.require_id(h.headers.get('X-P4-Voice-Session'))
    welcome=h.headers.get('X-P4-Welcome');actions=h.headers.get('X-P4-Actions')=='1'
    if welcome is not None and welcome not in api.p4_coach.WELCOME:raise api.RequestError(400,'Unknown voice opening.')
    lease=Lease(api,project,turn,owner,visit,welcome,actions)
    body=Body(h,lease.cancelled.is_set)
    lease.connection=getattr(h,"connection",None)
    # Authentication is already checked by dispatch; bind before any provider access.
    with timing.stage('inputProjectAdmission'):
        api._bind_voice_project(project,owner)
    import p4_voice_call_open
    try:
        admit_local(owner,api)
        p4_voice_call_open.admit(lease.key,api)
        if not api.VOICE_LOCK.acquire(blocking=False):raise api.RequestError(409,'Voice is busy.',code='voice_busy')
    except BaseException:
        h.close_connection=True
        raise
    lease.lock_owned=True
    with _GUARD:_active=lease
    token=CURRENT.set(lease)
    try:
        kind,draft=body.frame()
        if kind!=b'D':raise api.RequestError(400,'The first microphone frame must be the draft.')
        try:draft=draft.decode('utf-8')
        except UnicodeError:raise api.RequestError(400,'Invalid microphone draft.') from None
        if '\0' in draft:raise api.RequestError(400,'Invalid microphone draft.')
        with timing.stage('inputTurnReservation'):
            lease.reserve(draft)
        lease.start_sender()  # Setup overlaps upload; HTTP never waits on the peer.
        while True:
            with timing.accumulated('inputFrameRead'):
                kind,payload=body.frame()
            if kind==b'P' and len(payload)>=6:
                lease.feed(int.from_bytes(payload[:4],'big'),payload[4:])
            elif kind==b'C' and len(payload)==36:
                if body.read(1):raise api.RequestError(400,'Commit must be the last microphone frame.')
                lease.commit(int.from_bytes(payload[:4],'big'),payload[4:]);break
            elif kind==b'X' and not payload:
                if body.read(1):raise api.RequestError(400,'Abort must be the last microphone frame.')
                lease.cancel();return {'aborted':True}
            else:raise api.RequestError(400,'Invalid microphone frame sequence.')
        if lease.cancelled.is_set():
            raise api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
        result=api.conversation(project,turn,bytes(lease.pcm),draft,live=True,welcome=welcome,
                  actions=actions,owner=owner,session_id=visit,_input=lease)
        lease.result=result;lease.complete=result.get('provider')=='codex-realtime'
        return result
    except (OSError, TimeoutError, p4_voice.VoiceUnavailable) as error:
        raise api.RequestError(503,'The microphone upload was interrupted. Retry the saved turn.',code='voice_retry') from error
    finally:
        # An unread entity must never be mistaken for another HTTP request.
        if not body.ended:h.close_connection=True
        CURRENT.reset(token)
        try:
            lease.close()
            timing.mark('inputLeaseClosedAt')
        finally:
            with _GUARD:
                if _active is lease:_active=None
            if lease.lock_owned:api.VOICE_LOCK.release();lease.lock_owned=False
