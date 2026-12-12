"""Private resident launcher for bounded local eSpeak WAV synthesis.

No sockets, credentials, persistent content, models, or startup speech. A failed
transaction is never followed by another synthesis attempt for that request.
"""
import atexit
import os
from pathlib import Path
import select
import signal
import struct
import subprocess
import sys
import threading
import time

import p4_voice_timing as timing

MAX_TEXT = 4096
MAX_WAV = 24 * 48000 * 2 + 128
ENV = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'LANG': 'C.UTF-8', 'HOME': '/config'}
_STATE_LOCK = threading.Lock()
_TRANSACTION = threading.Lock()
_state = None


class Unavailable(Exception):
    pass


def _read(fd, size, deadline):
    data = bytearray()
    while len(data) < size:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([fd], [], [], left)[0]:
            raise Unavailable('Local speech timed out.')
        try:
            block = os.read(fd, size - len(data))
        except BlockingIOError:
            continue
        if not block:
            raise Unavailable('Local speech stopped.')
        data.extend(block)
    return bytes(data)


def _write(fd, data, deadline):
    view = memoryview(data)
    while view:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([], [fd], [], left)[1]:
            raise Unavailable('Local speech timed out.')
        try:
            count = os.write(fd, view)
        except BlockingIOError:
            continue
        if count <= 0:
            raise Unavailable('Local speech stopped.')
        view = view[count:]


def _stop(state):
    process = state['process']
    if process is None:
        return
    if process.poll() is None:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    for stream in (process.stdin, process.stdout):
        if stream is not None:
            stream.close()
    try:
        process.wait(timeout=.25)
        state['retired'].set()
    except subprocess.TimeoutExpired:
        # Do not admit a replacement until this owned child is actually reaped.
        def reap():
            process.wait()
            state['retired'].set()
        threading.Thread(target=reap, daemon=True, name='p4-speech-reap').start()


def _open(state, deadline):
    process = None
    try:
        process = subprocess.Popen([sys.executable, '-B', str(Path(__file__).resolve()), '--worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=ENV, close_fds=True, start_new_session=True)
        with _STATE_LOCK:
            state['process'] = process
        os.set_blocking(process.stdin.fileno(), False)
        os.set_blocking(process.stdout.fileno(), False)
        if _read(process.stdout.fileno(), 4, deadline) != b'P4S1':
            raise Unavailable('Local speech did not start.')
        with _STATE_LOCK:
            if state['cancelled']:
                raise Unavailable('Local speech startup cancelled.')
            state['ready'] = True
    except (OSError, ValueError, Unavailable):
        with _STATE_LOCK:
            state['cancelled'] = True
        _stop(state)
        if process is None:
            state['retired'].set()
    finally:
        state['opened'].set()


def warmup(timeout=4.0):
    """Start only an idle local worker; false retains the direct fallback."""
    global _state
    timeout = max(0.0, min(float(timeout), 4.0))
    with _STATE_LOCK:
        state = _state
        if state is None or (state['cancelled'] and state['opened'].is_set() and state['retired'].is_set()):
            state = {'process': None, 'ready': False, 'cancelled': False, 'opened': threading.Event(), 'retired': threading.Event()}
            _state = state
            threading.Thread(target=_open, args=(state, time.monotonic()+4),
                             daemon=True, name='p4-speech-start').start()
        if state['ready'] and not state['cancelled']:
            return True
    state['opened'].wait(timeout)
    with _STATE_LOCK:
        return state['ready'] and not state['cancelled']


def shutdown():
    """Stop the owned process tree; startup also observes cancellation."""
    with _STATE_LOCK:
        state = _state
        if state is None:
            return
        state['cancelled'] = True
        state['ready'] = False
        process = state['process']
    _stop(state)


def synthesize(text, timeout=5.0):
    """Return WAV, or None only before delivery when the worker is unavailable."""
    payload = text.encode('utf-8')
    if not payload or len(payload) > MAX_TEXT:
        raise Unavailable('Local speech text is outside its bound.')
    with _STATE_LOCK:
        state = _state
        ready = state is not None and state['ready'] and not state['cancelled']
    if state is None:
        return None
    if not ready:
        # Startup/restart is independent of the current direct fallback. It
        # generates no speech and cannot duplicate the current request.
        warmup(timeout=0)
        return None
    # Reserve the bounded reap allowance inside the total transaction budget.
    deadline = time.monotonic() + max(0.0, min(5.0, float(timeout)) - .25)
    with timing.stage('localSpeechQueue'):
        acquired = _TRANSACTION.acquire(timeout=max(0, deadline-time.monotonic()))
    if not acquired:
        raise Unavailable('Local speech is busy. Retry the saved reply.')
    try:
        with _STATE_LOCK:
            if state is not _state or state['cancelled'] or not state['ready']:
                raise Unavailable('Local speech stopped.')
            process = state['process']
        with timing.stage('localSpeechWorker'):
            _write(process.stdin.fileno(), struct.pack('!Id', len(payload), deadline)+payload, deadline)
            size = struct.unpack('!I', _read(process.stdout.fileno(), 4, deadline))[0]
            if not 44 <= size <= MAX_WAV:
                raise Unavailable('Local speech failed.')
            return _read(process.stdout.fileno(), size, deadline)
    except (OSError, ValueError, Unavailable) as error:
        with _STATE_LOCK:
            state['cancelled'] = True
            state['ready'] = False
        _stop(state)
        raise Unavailable('Local speech is unavailable. Retry the saved reply.') from error
    finally:
        _TRANSACTION.release()


def _blocking_read(stream, size):
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size-len(data))
        if not chunk:
            return None
        data.extend(chunk)
    return bytes(data)


def _worker():
    source, target = sys.stdin.buffer, sys.stdout.buffer
    target.write(b'P4S1'); target.flush()
    while True:
        header = _blocking_read(source, 12)
        if header is None:
            return
        size, deadline = struct.unpack('!Id', header)
        if not 0 < size <= MAX_TEXT:
            return
        payload = _blocking_read(source, size)
        if payload is None:
            return
        try:
            payload.decode('utf-8')
            remaining = min(5.0, deadline-time.monotonic())
            if not remaining > 0:
                raise ValueError()
            with subprocess.Popen(['/usr/bin/espeak-ng', '--stdout', '-v', 'en-us', '-s', '165', '--stdin'],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    env=ENV, close_fds=True) as child:
                try:
                    output, _ = child.communicate(payload, timeout=remaining)
                except subprocess.TimeoutExpired:
                    child.kill(); child.communicate(); output = b''
                if child.returncode or not 44 <= len(output) <= MAX_WAV:
                    output = b''
        except (OSError, ValueError):
            output = b''
        try:
            target.write(struct.pack('!I', len(output))+output); target.flush()
        except BrokenPipeError:
            return


atexit.register(shutdown)
if __name__ == '__main__':
    if sys.argv[1:] != ['--worker']:
        raise SystemExit(2)
    _worker()
