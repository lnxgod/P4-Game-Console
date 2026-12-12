"""Durable, serialized voice receipts; no microphone or reply contents in logs.

WAL/FULL saves avoid repeated rollback-journal creation on supported local disks.
A file lock serializes writers across service processes. An idle anchor avoids
per-turn WAL teardown; it never writes or checkpoints beside the locked writer.
Keep SQLite's automatic checkpoints and FULL commit synchronization enabled.
"""
import atexit
import fcntl
import os
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time

_guard = threading.Lock()
_prepared = {}
_LOCAL = frozenset({'ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'overlay', 'tmpfs',
                    'zfs', 'f2fs', 'fuse.shfs'})


def _local_disk(path):
    if sys.platform == 'darwin':
        # macOS MNT_LOCAL: reject remote volumes even in local test environments.
        return bool(os.statvfs(path.parent).f_flag & 0x1000)
    if not sys.platform.startswith('linux'):
        return False
    try:
        target = str(path.resolve())
        best = ('', '')
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            left, right = line.split(' - ', 1)
            mount = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), left.split()[4])
            if (target == mount or target.startswith(mount.rstrip('/') + '/')) and len(mount) > len(best[0]):
                best = (mount, right.split()[0])
        return best[1] in _LOCAL
    except (OSError, ValueError, IndexError):
        return False


def _writer_lease(fd):
    deadline = time.monotonic() + 5
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise sqlite3.OperationalError('Voice storage is busy. Retry shortly.') from None
            time.sleep(.02)


def _identity(path):
    info = path.stat()
    return info.st_dev, info.st_ino


def _full(db):
    db.execute('PRAGMA synchronous=FULL')
    if db.execute('PRAGMA synchronous').fetchone()[0] != 2:
        raise sqlite3.OperationalError('Durable voice storage is unavailable.')


def _prepare(path):
    """Called with the exclusive writer lease, once per database inode."""
    key = str(path)
    with _guard:
        old = _prepared.get(key)
        if old and path.exists() and old[0] == _identity(path):
            return
        if old:
            old[1].close()
            del _prepared[key]
        db = sqlite3.connect(path, check_same_thread=False)
        try:
            _full(db)
            local = _local_disk(path)
            if local:
                try:
                    mode = db.execute('PRAGMA journal_mode=WAL').fetchone()[0]
                    # Force shared-memory initialization before accepting WAL.
                    db.execute('SELECT count(*) FROM sqlite_master').fetchone()
                except sqlite3.OperationalError:
                    db.close()
                    db = sqlite3.connect(path, check_same_thread=False)
                    _full(db)
                    mode = db.execute('PRAGMA journal_mode=DELETE').fetchone()[0]
            else:
                mode = db.execute('PRAGMA journal_mode=DELETE').fetchone()[0]
            if mode not in ('wal', 'delete', 'truncate', 'persist'):
                raise sqlite3.OperationalError('Durable voice journaling is unavailable.')
            # This connection stays idle, with no transaction, until shutdown.
            # It cannot race a writer with a last-connection checkpoint.
            _prepared[key] = (_identity(path), db)
        except BaseException:
            db.close()
            raise


class _Connection(sqlite3.Connection):
    _lease = None

    def close(self):
        try:
            super().close()
        finally:
            if self._lease is not None:
                lease, self._lease = self._lease, None
                lease.release()


class Writer:
    """One file lease for one operation; related threads use separate FULL transactions."""
    def __init__(self, path):
        self.path = Path(path).absolute()
        self._guard = threading.Lock()
        self._fd = None
        self._users = 0

    def connect(self):
        with self._guard:
            if self._fd is None:
                self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                fd = os.open(str(self.path) + '.writer-lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                try:
                    _writer_lease(fd)
                except BaseException:
                    os.close(fd)
                    raise
                self._fd = fd
            self._users += 1
        db = None
        try:
            _prepare(self.path)
            db = sqlite3.connect(self.path, factory=_Connection)
            db._lease = self
            _full(db)
            return db
        except BaseException:
            if db is None:
                self.release()
            else:
                db.close()
            raise

    def release(self):
        with self._guard:
            self._users -= 1
            if self._users == 0:
                # Closing the last descriptor releases the advisory lock.
                os.close(self._fd)
                self._fd = None


def connect(path):
    """Return a private writer; caller must close the connection in finally."""
    return Writer(path).connect()


def close_idle():
    """Shutdown/test cleanup; callers have finished and closed all voice writers."""
    with _guard:
        entries = list(_prepared.items())
        _prepared.clear()
    for name, (_, db) in entries:
        # Serialize a possible final checkpoint with a replacement service.
        try:
            lease = os.open(name + '.writer-lock', os.O_RDWR | os.O_NOFOLLOW)
        except OSError:
            db.close()
            continue
        try:
            fcntl.flock(lease, fcntl.LOCK_EX)
            db.close()
        finally:
            fcntl.flock(lease, fcntl.LOCK_UN)
            os.close(lease)


atexit.register(close_idle)
