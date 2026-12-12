"""Linux command deadlines that retain ownership of compiler/package descendants.

A small, fresh helper is a child subreaper. It keeps the caller's process group
and session, so existing API/Codex group cancellation still reaches its children.
The parent lease also covers abrupt death of just the CLI process. Only explicitly
registered flock/inhibitor descriptors survive into the helper, never the command.
"""
from contextlib import ExitStack, contextmanager
import ctypes
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import threading
import time

_GUARDS = threading.local()
_CLEANUP_MESSAGE = 'Workshop cleanup is waiting for the operating system. Files and package power protection remain locked; ask your instructor for help.'


def supported():
    if not (sys.platform.startswith('linux') and hasattr(os, 'pidfd_open') and hasattr(signal, 'pidfd_send_signal')
            and all(hasattr(os, name) for name in ('waitid', 'WNOWAIT', 'WEXITED', 'WNOHANG', 'P_PID'))):
        return False
    descriptor = None
    try:
        # Some emulators expose Python's API but return ENOSYS. Probe only this
        # process, with signal zero, before launching any command that can write.
        descriptor = os.pidfd_open(os.getpid())
        signal.pidfd_send_signal(descriptor, 0)
        return True
    except OSError:
        return False
    finally:
        if descriptor is not None:
            os.close(descriptor)


@contextmanager
def retain_fd(descriptor):
    """Pass an existing flock OFD or inhibitor pipe lease into owned helpers.

    This does not extend POSIX lockf locks, which belong to one process.
    """
    previous = getattr(_GUARDS, 'fds', ())
    _GUARDS.fds = tuple(dict.fromkeys((*previous, descriptor)))
    try:
        yield
    finally:
        _GUARDS.fds = previous


def with_retained_fds(function):
    """Carry this command owner's leases into one joined background task."""
    descriptors = getattr(_GUARDS, 'fds', ())

    def wrapped(*args, **kwargs):
        with ExitStack() as scope:
            for descriptor in descriptors:
                scope.enter_context(retain_fd(descriptor))
            return function(*args, **kwargs)

    return wrapped


@contextmanager
def cleanup_signals():
    before = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
    try:
        yield
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, before)


def identity(pid):
    try:
        process = Path('/proc') / str(pid)
        fields = (process / 'stat').read_text().rsplit(')', 1)[1].split()
        return {'pid': pid, 'state': fields[0], 'parent': int(fields[1]), 'group': int(fields[2]),
                'session': int(fields[3]), 'start': int(fields[19]), 'uid': process.stat().st_uid}
    except (OSError, ValueError, IndexError):
        return None


def _owned(pid, birth, owner, sessions=None):
    """Recheck the current ancestry, not a stale PID-only tree snapshot."""
    row = identity(pid)
    sessions = {os.getsid(0)} if sessions is None else sessions
    if not row or row['start'] != birth or row['state'] in ('Z', 'X') or row['session'] not in sessions:
        return False
    visited = {pid}
    while row['parent'] != owner:
        parent = row['parent']
        if parent <= 1 or parent in visited:
            return False
        visited.add(parent)
        row = identity(parent)
        if not row:
            return False
    return True


def _descendants(owner, sessions=None):
    if identity(owner) is None:
        raise OSError('Process ownership is unavailable')
    rows = []
    for path in Path('/proc').iterdir():
        if path.name.isdecimal():
            row = identity(int(path.name))
            if row and row['pid'] != owner and _owned(row['pid'], row['start'], owner, sessions):
                rows.append(row)
    return rows


def _signal_owned(row, event, owner, sessions=None):
    try:
        fd = os.pidfd_open(row['pid'])
    except ProcessLookupError:
        return
    try:
        if _owned(row['pid'], row['start'], owner, sessions):
            signal.pidfd_send_signal(fd, event)
    except ProcessLookupError:
        pass
    finally:
        os.close(fd)


def _drain(owner, *, direct_pid=None, grace=.25, deadline=5, poll=.02):
    """Normally bounded cleanup; unkillable I/O retains guards until it stops."""
    started, warned = time.monotonic(), False
    while True:
        elapsed = time.monotonic() - started
        try:
            sessions = {os.getsid(0)}
            if direct_pid is not None:
                # WNOWAIT keeps the exact direct child unreaped and its PID
                # pinned, including setsid()+exit before the first poll.
                direct = identity(direct_pid)
                if direct is None or direct['parent'] != owner:
                    raise OSError('Direct command ownership is unavailable')
                sessions.add(direct['session'])
            rows = _descendants(owner, sessions)
            if not rows:
                return
            for row in rows:
                _signal_owned(row, signal.SIGTERM if elapsed < grace else signal.SIGKILL, owner, sessions)
        except OSError:
            # Unknown ownership is not permission to signal or release guards.
            elapsed = deadline
        if elapsed >= deadline and not warned:
            print(_CLEANUP_MESSAGE, file=sys.stderr, flush=True)
            warned = True
        time.sleep(1 if warned else poll)


def _helper(arguments):
    timeout, lease, report = float(arguments[0]), int(arguments[1]), int(arguments[2])
    command = arguments[4:]
    cancelled = [False]
    for event in (signal.SIGTERM, signal.SIGINT):
        signal.signal(event, lambda *_: cancelled.__setitem__(0, True))
    signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGTERM, signal.SIGINT})
    child, result = None, {}
    def parent_gone(wait=0):
        readable, _, _ = select.select([lease], [], [], wait)
        return bool(readable and os.read(lease, 1) == b'')
    try:
        # This is a fresh exec'd helper, not preexec_fn in the threaded API.
        libc = ctypes.CDLL(None, use_errno=True)
        if not supported():
            raise OSError('Safe child signalling is unavailable')
        if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
            raise OSError(ctypes.get_errno(), 'Child ownership is unavailable')
        if identity(os.getpid()) is None:
            raise OSError('Process ownership is unavailable')
        if cancelled[0] or parent_gone():
            result.update(interrupted=True, returncode=-signal.SIGTERM)
            return 0
        child = subprocess.Popen(command, close_fds=True)
        deadline = time.monotonic() + timeout
        while os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is None:
            disconnected = parent_gone(.02)
            if cancelled[0] or disconnected:
                result['interrupted'] = True
                break
            if time.monotonic() >= deadline:
                result['timeout'] = True
                break
    except (OSError, ValueError) as error:
        result['error'] = 'The command could not be started safely (' + type(error).__name__ + ').'
    finally:
        if child is not None:
            # Parent loss/group cancellation should not wait out a TERM grace
            # while the caller's supervisor is also stopping that same group.
            # Arbitrarily detached sessions plus a killed helper are outside
            # this ordinary compiler/package ownership guarantee.
            immediate = cancelled[0] or result.get('interrupted') or parent_gone()
            _drain(os.getpid(), direct_pid=child.pid, grace=0 if immediate else .25)
            result['returncode'] = child.wait()
            # Reap adopted zombies without waiting on intentionally detached
            # sessions (for example a package's successfully started service).
            try:
                while os.waitpid(-1, os.WNOHANG)[0]:
                    pass
            except ChildProcessError:
                pass
        if cancelled[0] or parent_gone():
            result['interrupted'] = True
        try:
            os.write(report, json.dumps(result).encode())
        except BrokenPipeError:
            pass  # The caller died; its inherited guards are released on exit.
        os.close(report)
        os.close(lease)
    return 0


def _lost_helper():
    # An externally killed ownership helper cannot prove its children stopped.
    # Retain the caller's guards rather than permit a concurrent retry. Normal
    # session/group termination still reaches those unchanged-group processes.
    print(_CLEANUP_MESSAGE, file=sys.stderr, flush=True)
    while True:
        time.sleep(1)


def _result(helper, descriptor):
    try:
        value = json.loads(os.read(descriptor, 1025))
    except (ValueError, UnicodeDecodeError):
        value = None
    if (helper.returncode != 0 or not isinstance(value, dict)
            or not (type(value.get('returncode')) is int or isinstance(value.get('error'), str))):
        _lost_helper()
    return value


def run(arguments, *, timeout, cwd=None, env=None, stdin=subprocess.DEVNULL,
        stdout=None, stderr=None, check=False):
    """File-output subset of subprocess.run; capture with a TemporaryFile."""
    if stdout == subprocess.PIPE or stderr == subprocess.PIPE or stdin == subprocess.PIPE:
        raise ValueError('Owned commands require file output, not unmanaged pipes.')
    if not sys.platform.startswith('linux'):
        return subprocess.run(arguments, timeout=timeout, cwd=cwd, env=env, stdin=stdin,
                              stdout=stdout, stderr=stderr, check=check)
    if not supported():
        raise ValueError('The operating system cannot safely own build commands.')
    lease_read, lease_write = os.pipe()
    report_read, report_write = os.pipe()
    helper, settled = None, False
    try:
        # Do not leave a signal-sized gap between starting a helper and owning
        # its Popen handle. The fresh helper unblocks these after its handlers.
        with cleanup_signals():
            helper = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()), '--owned-helper',
                str(timeout), str(lease_read), str(report_write), '--', *map(os.fspath, arguments)],
                cwd=cwd, env=env, stdin=stdin, stdout=stdout, stderr=stderr,
                pass_fds=(lease_read, report_write, *getattr(_GUARDS, 'fds', ())))
            os.close(lease_read); lease_read = None
            os.close(report_write); report_write = None
        helper.wait()
        # Reading the one-shot receipt and remembering completion are atomic
        # with respect to Python cancellation; never try to consume it twice.
        with cleanup_signals():
            result = _result(helper, report_read)
            settled = True
        if result.get('error'):
            raise OSError(result['error'])
        if result.get('timeout'):
            raise subprocess.TimeoutExpired(arguments, timeout)
        if result.get('interrupted'):
            raise InterruptedError('The command was interrupted after its children stopped.')
        completed = subprocess.CompletedProcess(arguments, result['returncode'])
        if check:
            completed.check_returncode()
        return completed
    except BaseException:
        if helper is not None and not settled:
            os.close(lease_write); lease_write = None
            with cleanup_signals():
                helper.wait()
                _result(helper, report_read)
        raise
    finally:
        for descriptor in (lease_read, lease_write, report_read, report_write):
            if descriptor is not None:
                os.close(descriptor)


if __name__ == '__main__':
    if len(sys.argv) < 7 or sys.argv[1] != '--owned-helper' or sys.argv[5] != '--':
        raise SystemExit('This module is an internal owned-command helper.')
    raise SystemExit(_helper(sys.argv[2:]))
