"""Bounded provisional PCM delivery on one resource-owning worker.

The caller owns HTTP, durable receipts and the original recording. This helper
never emits audio or retries an upstream operation. Call discard() in every
untransferred exit path and wait for done before admitting another native call.
An open callback that raises must clean its own partly constructed resources;
set exception.cleanup_verified=False if that cleanup could not be verified.
"""
from collections import deque
from contextvars import copy_context
import hashlib
import re
import threading
import time

MAX_PCM = 480000
MAX_CHUNK = 8192
MAX_CHUNKS = 1024


class Cancelled(RuntimeError):
    pass


class CleanupError(RuntimeError):
    pass


class Sender:
    """Callbacks: open(cancelled), feed(call, offset, pcm, cancelled),
    seal(call, count, shahex, cancelled), close(call)->bool.

    All resource and optional stage(name, elapsed_ms) callbacks run on the same
    worker in the context captured by start(). Cancellation predicates must be
    fast and thread-safe. The worker parks after ready until take() or discard().
    """
    def __init__(self, open_call, feed_call, seal_call, close_call, cancelled,
                 *, stage=None):
        self._open = open_call
        self._feed = feed_call
        self._seal = seal_call
        self._close = close_call
        self._external_cancelled = cancelled
        self._stage = stage
        self._cv = threading.Condition()
        self._queue = deque()
        self._stop = threading.Event()
        self._thread = None
        self._started = False
        self._sealed = False
        self._taken = False
        self._call = None
        self._bytes = 0
        self._chunks = 0
        self.ready = threading.Event()
        self.done = threading.Event()
        self.error = None
        self.cleanup_error = None
        self.cleanup_verified = None

    def start(self):
        with self._cv:
            if self._started:
                raise RuntimeError('The microphone sender was already started.')
            self._started = True
            context = copy_context()
            self._thread = threading.Thread(target=context.run, args=(self._run,),
                                            name='p4-mic-sender', daemon=True)
            try:
                self._thread.start()
            except BaseException as error:
                self.error = error
                self.cleanup_verified = True  # No resource callback ran.
                self.done.set()
                raise
        return self

    def _admit(self):
        if not self._started or self.done.is_set() or self.error is not None or self._stop.is_set():
            raise RuntimeError('The microphone sender is not accepting input.')
        if self._sealed:
            raise RuntimeError('The microphone sender is already sealed.')

    def feed(self, offset, immutable_pcm):
        if (type(offset) is not int or type(immutable_pcm) is not bytes or
                not 2 <= len(immutable_pcm) <= MAX_CHUNK or len(immutable_pcm) % 2):
            raise ValueError('Invalid microphone chunk.')
        with self._cv:
            self._admit()
            if (offset != self._bytes or self._bytes + len(immutable_pcm) > MAX_PCM or
                    self._chunks >= MAX_CHUNKS):
                raise ValueError('Invalid microphone offset or capacity.')
            self._queue.append(('feed', offset, immutable_pcm))
            self._bytes += len(immutable_pcm)
            self._chunks += 1
            self._cv.notify()

    def seal(self, count, shahex):
        if (type(count) is not int or type(shahex) is not str or
                re.fullmatch(r'[0-9a-f]{64}', shahex) is None):
            raise ValueError('Invalid microphone seal.')
        with self._cv:
            self._admit()
            if count != self._bytes or count < 2:
                raise ValueError('The microphone seal changed the recording length.')
            self._sealed = True
            self._queue.append(('seal', count, shahex))
            self._cv.notify()

    def discard(self):
        """Request cancellation; never close a resource on the caller thread."""
        with self._cv:
            if not self._taken:
                self._stop.set()
                self._queue.clear()
                self._cv.notify_all()

    def cancelled(self):
        if self._stop.is_set():
            return True
        # A broken cancellation source must not allow microphone delivery.
        try:
            return bool(self._external_cancelled())
        except Exception:
            return True

    def _check(self):
        if self.cancelled():
            raise Cancelled('The microphone sender was cancelled.')

    def get_call(self):
        with self._cv:
            if (not self.ready.is_set() or self.error is not None or self._taken or
                    self._call is None or self.cancelled()):
                raise RuntimeError('The completed microphone call is unavailable.')
            return self._call

    def take(self):
        """Atomically transfer a sealed call; the recipient now owns cleanup."""
        with self._cv:
            call = self.get_call()
            self._taken = True
            self._call = None
            self._cv.notify_all()
            return call

    release = take

    def _invoke(self, name, callback, *args):
        started = time.monotonic()
        try:
            return callback(*args)
        finally:
            if self._stage is not None:
                try:
                    self._stage(name, max(0, int((time.monotonic() - started) * 1000)))
                except BaseException:
                    pass  # Optional numeric telemetry cannot change ownership.

    def _run(self):
        call = None
        digest = hashlib.sha256()
        count = 0
        try:
            self._check()
            call = self._invoke('open', self._open, self.cancelled)
            if call is None:
                raise RuntimeError('The microphone opener returned no call.')
            with self._cv:
                self._call = call
            self._check()
            while True:
                self._check()
                with self._cv:
                    if not self._queue:
                        self._cv.wait(.05)
                        continue
                    kind, offset, payload = self._queue.popleft()
                self._check()
                if kind == 'feed':
                    if offset != count:
                        raise ValueError('The microphone delivery order changed.')
                    digest.update(payload)
                    count += len(payload)
                    self._invoke('feed', self._feed, call, offset, payload, self.cancelled)
                    self._check()
                    continue
                if offset != count or payload != digest.hexdigest():
                    raise ValueError('The microphone seal changed the recording.')
                self._invoke('seal', self._seal, call, count, payload, self.cancelled)
                self._check()
                with self._cv:
                    if self._stop.is_set():
                        raise Cancelled('The microphone sender was cancelled.')
                    self.ready.set()
                while True:
                    with self._cv:
                        if self._taken:
                            call = None  # Ownership was transferred under this lock.
                            return
                    self._check()
                    with self._cv:
                        self._cv.wait(.05)
        except BaseException as error:
            with self._cv:
                if self._taken:
                    call = None
                else:
                    self.error = error
            if call is None and not self._taken:
                self.cleanup_verified = getattr(error, 'cleanup_verified', True) is True
                if not self.cleanup_verified:
                    self.cleanup_error = error
        finally:
            with self._cv:
                # take may race a cancellation check outside this lock. Once
                # transferred, even that losing check must never close the call.
                if self._taken:
                    call = None
                self._call = None
                self._queue.clear()
            if call is not None:
                try:
                    self.cleanup_verified = self._invoke('close', self._close, call) is True
                    if not self.cleanup_verified:
                        raise CleanupError('Native microphone cleanup was not verified.')
                except BaseException as error:
                    self.cleanup_verified = False
                    self.cleanup_error = error
                    if self.error is None:
                        self.error = error
            self.done.set()
