"""Retain one official live voice call; HTTP/SQLite callbacks stay on their caller."""
import base64
from contextvars import copy_context
from dataclasses import dataclass, field
import hashlib
import json
import queue
import re
import threading
import time

import p4_voice as voice
import p4_voice_stream as stream

IDLE_SECONDS = 40
SESSION_SECONDS = 180
TURN_SECONDS = 73
ERROR = 'The live voice session ended. Try voice mode again.'
_LOCK = threading.RLock()
_worker = None
_ID = re.compile('[a-f0-9]{32}')
_OWNER = re.compile('[a-f0-9]{64}')


def _context(game):
    keys = ('title','state','message','latest_job','current_job','last_request','earlier_releases',
            'history_omitted','workshop_lesson')
    return hashlib.sha256(json.dumps({key:game[key] for key in keys if key in game},
                                    ensure_ascii=False,sort_keys=True).encode()).digest()


def _previous(heard, reply):
    return hashlib.sha256(json.dumps([heard,reply],ensure_ascii=False).encode()).digest()


@dataclass
class Request:
    owner: str
    project: str
    session_id: str | None
    pcm: bytes
    history: list
    game: dict
    draft: str
    heard: str
    turn: str
    streaming: bool
    context: object = field(default_factory=copy_context)
    events: object = field(default_factory=queue.Queue)
    delivery_done: object = field(default_factory=threading.Event)
    delivery_error: object = None
    delivered: bool = False
    deadline: float = field(default_factory=lambda: time.monotonic() + TURN_SECONDS)

    @property
    def key(self):
        return self.owner,self.project,self.session_id


class Worker:
    def __init__(self):
        self.requests = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.closed = threading.Event()
        self.busy = False
        self.key = None
        self.last_key = self.last_context = self.last_turn = self.last_text = None
        self.call = None
        self.hard_deadline = 0
        self.cleaned = True
        self.thread = threading.Thread(target=self.run,daemon=True,name='p4-live-session')
        self.thread.start()

    def close_call(self):
        if self.call is None:
            return
        call,self.call = self.call,None
        self.cleaned = False
        if call.close() is not True:
            raise voice.VoiceUnavailable(ERROR)
        self.cleaned = True
        self.last_key = self.last_context = self.last_turn = self.last_text = None

    def reusable(self, request):
        if (self.call is None or request.key != self.last_key or
                self.hard_deadline-time.monotonic() <= TURN_SECONDS+8 or
                _context(request.game) != self.last_context or not request.history):
            return False
        previous = request.history[-1]
        return (previous.get('resume_turn') == self.last_turn and
                _previous(previous.get('heard',''),previous.get('reply','')) == self.last_text)

    def prepare(self, request):
        if self.reusable(request):
            return
        self.close_call()
        if self.stop.is_set():
            raise voice.VoiceUnavailable(ERROR)
        import p4_codex_realtime
        self.hard_deadline = time.monotonic()+SESSION_SECONDS
        self.cleaned = False
        try:
            self.call = p4_codex_realtime.Session(request.project,request.turn,request.history,
                request.game,request.draft,deadline=min(request.deadline,time.monotonic()+25),cancelled=self.stop.is_set)
        except BaseException as error:
            # A constructor cannot return its partial session. Retry only after
            # its own owned-process cleanup has been explicitly verified.
            self.cleaned = getattr(error,'cleanup_verified',False) is True
            raise
        if self.stop.is_set():
            raise voice.VoiceUnavailable(ERROR)

    def perform(self, request):
        self.prepare(request)
        digest=hashlib.sha256();emitted=0
        def before_audio():
            if request.delivered or request.delivery_done.is_set():
                raise voice.VoiceUnavailable('The microphone turn was already delivered.')
            request.events.put(('delivery',None))
            while not request.delivery_done.wait(.05):
                if self.stop.is_set() or time.monotonic() >= request.deadline:
                    raise voice.VoiceUnavailable(ERROR)
            if request.delivery_error is not None:
                raise request.delivery_error
            if self.stop.is_set():
                raise voice.VoiceUnavailable(ERROR)
            request.delivered = True
        def emit(pcm):
            nonlocal emitted
            if not request.delivered or self.stop.is_set() or not isinstance(pcm,bytes) or not pcm or len(pcm)%2:
                raise voice.VoiceUnavailable('The live voice audio could not be verified.')
            emitted += len(pcm)
            if emitted > stream.MAX_AUDIO:
                raise voice.VoiceUnavailable('The live voice reply is too long.')
            digest.update(pcm)
            request.events.put(('audio',pcm))
        result = self.call.exchange(request.pcm,heard=request.heard,turn=request.turn,
            deadline=min(self.hard_deadline-8,request.deadline),before_audio=before_audio,
            emit_audio=emit if request.streaming else None,cancelled=self.stop.is_set)
        pcm = result.get('audio')
        reply = result.get('reply')
        if (self.stop.is_set() or not request.delivered or not isinstance(pcm,bytes) or not pcm or
                len(pcm)%2 or len(pcm)>stream.MAX_AUDIO or not any(pcm) or
                not isinstance(reply,str) or not reply.strip() or len(reply.encode())>4096):
            raise voice.VoiceUnavailable('The live voice reply could not be verified.')
        if emitted and (emitted != len(pcm) or digest.digest()!=hashlib.sha256(pcm).digest()):
            raise voice.VoiceUnavailable('The live voice audio changed. Retry the saved turn.')
        self.last_key = request.key
        self.last_context = _context(request.game)
        self.last_turn = request.turn
        self.last_text = _previous(request.heard,reply)
        return {'heard':request.heard,'reply':reply,'audio':base64.b64encode(pcm).decode()}

    def run(self):
        try:
            while not self.stop.is_set():
                try:
                    timeout = min(IDLE_SECONDS,max(.001,self.hard_deadline-time.monotonic())) if self.call else IDLE_SECONDS
                    request = self.requests.get(timeout=timeout)
                except queue.Empty:
                    self.stop.set()
                    break
                if request is None:
                    break
                try:
                    if self.stop.is_set():
                        raise voice.VoiceUnavailable(ERROR)
                    answer = request.context.run(self.perform,request)
                    outcome = ('done',answer)
                except BaseException as error:
                    outcome = ('error',error)
                    self.stop.set()
                finally:
                    with _LOCK:
                        self.busy = False
                request.events.put(outcome)
        finally:
            self.stop.set()
            try:
                self.close_call()
            except BaseException:
                self.cleaned = False
            finally:
                self.closed.set()
                while True:
                    try:
                        request = self.requests.get_nowait()
                    except queue.Empty:
                        break
                    if request is not None:
                        request.events.put(('error',voice.VoiceUnavailable(ERROR)))


def converse(project,pcm,history,project_context,draft,*,heard,turn,owner,session_id=None,before_audio=None,provider='codex-realtime'):
    global _worker
    if provider != 'codex-realtime':
        raise ValueError('Unsupported live voice transport.')
    if (not isinstance(owner,str) or not _OWNER.fullmatch(owner) or
            not isinstance(project,str) or not _ID.fullmatch(project) or
            not isinstance(turn,str) or not _ID.fullmatch(turn) or
            (session_id is not None and (not isinstance(session_id,str) or not _ID.fullmatch(session_id)))):
        raise ValueError('Live voice requires the paired project and session.')
    if not isinstance(pcm,bytes) or not 2<=len(pcm)<=voice.MAX_INPUT_BYTES or len(pcm)%2:
        raise ValueError('Invalid microphone recording.')
    request = Request(owner,project,session_id,pcm,list(history),dict(project_context),draft,heard,turn,stream.negotiated())
    with _LOCK:
        if _worker is not None and _worker.closed.is_set() and not _worker.cleaned:
            raise voice.VoiceUnavailable('The live voice call could not be closed. Check the workshop.')
        if _worker is None or _worker.closed.is_set():
            _worker = Worker()
        worker = _worker
        if worker.busy or worker.stop.is_set():
            raise voice.VoiceUnavailable('Another live voice turn is active. Try again shortly.')
        worker.busy = True
        worker.key = request.key
        worker.requests.put_nowait(request)
    # Both the durable delivery receipt and progressive output run in the HTTP
    # caller. The owned I/O thread receives only handshake/PCM queue proxies.
    try:
        while True:
            remaining = request.deadline-time.monotonic()
            if remaining <= 0:
                raise voice.VoiceUnavailable(ERROR)
            try:
                kind,value = request.events.get(timeout=min(.2,remaining))
            except queue.Empty:
                continue
            if kind == 'delivery':
                try:
                    if before_audio is not None:
                        before_audio()
                except BaseException as error:
                    request.delivery_error = error
                finally:
                    request.delivery_done.set()
            elif kind == 'audio':
                stream.emit(value)
            elif kind == 'done':
                return value
            elif kind == 'error':
                raise value
    except BaseException:
        worker.stop.set()
        request.delivery_done.set()
        with _LOCK:
            if not worker.busy:
                try:
                    worker.requests.put_nowait(None)
                except queue.Full:
                    pass
        raise


def end(owner,project,session_id):
    with _LOCK:
        worker = _worker
        if worker is None or worker.key != (owner,project,session_id):
            return True
        if worker.closed.is_set():
            return worker.cleaned
        worker.stop.set()
        if not worker.busy:
            try:
                worker.requests.put_nowait(None)
            except queue.Full:
                pass
    return worker.closed.wait(10) and worker.cleaned


def close_for_input():
    """Hand the sole provider slot to an explicitly requested incremental turn."""
    with _LOCK:
        worker = _worker
        if worker is None:return True
        if worker.busy:return False
        if worker.closed.is_set():return worker.cleaned
        worker.stop.set()
        try:worker.requests.put_nowait(None)
        except queue.Full:pass
    return worker.closed.wait(10) and worker.cleaned
