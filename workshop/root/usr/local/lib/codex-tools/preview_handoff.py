"""A fixed checked-game preview request, usable from a network-isolated task.

The desktop service consumes files, not shell commands. It never accepts a path,
PID, executable, environment, or arbitrary desktop action from the task.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import threading
import time
import uuid

LIMIT = 4096
WAIT_SECONDS = 8
FIELDS = {'schema', 'requestId', 'threadId', 'tutorialId', 'guidedChapter',
          'sourceHash', 'intentId', 'revision', 'expiresAt'}


class PublicationPending(ValueError):
    """An exclusive publication may briefly have its temporary hardlink."""


def canonical_uuid(value):
    return isinstance(value, str) and str(uuid.UUID(value)) == value


def validate_request(value):
    try:
        valid = (isinstance(value, dict) and set(value) in (FIELDS, FIELDS|{'recoveryId'}) and
                 type(value['schema']) is int and value['schema'] == 1 and
                 ('recoveryId' not in value or canonical_uuid(value['recoveryId'])) and
                 canonical_uuid(value['requestId']) and canonical_uuid(value['threadId']) and
                 (value['intentId'] is None or canonical_uuid(value['intentId'])) and type(value['tutorialId']) is int and
                 1 <= value['tutorialId'] <= 5 and type(value['revision']) is int and value['revision'] >= 0 and
                 isinstance(value['sourceHash'], str) and re.fullmatch(r'[0-9a-f]{64}', value['sourceHash']) and
                 type(value['expiresAt']) in (int, float) and time.time() < value['expiresAt'] <= time.time()+WAIT_SECONDS+2)
        chapter = value.get('guidedChapter')
        valid = valid and ((value['tutorialId'] == 1 and type(chapter) is int and 1 <= chapter <= 3) or
                           (value['tutorialId'] != 1 and chapter is None))
    except (ValueError, TypeError, KeyError, AttributeError):
        valid = False
    if not valid:
        raise ValueError('This preview request expired or is invalid. Use Play my game in the workshop.')


def validate_binding(progress, state, request):
    """Called inside Preview's build lock immediately before opening the binary."""
    validate_request(request)
    intent = state.get('intent') or {}; execution = intent.get('execution') or {}
    chapter = state.get('guidedChapter') if state.get('tutorialId') == 1 else None
    requested_idea = (bool(intent) and intent.get('id') == request['intentId'] and
                      intent.get('confirmed') is True and execution.get('status') == 'passed' and
                      execution.get('sourceHash') == request['sourceHash'])
    legacy_first_game = (not intent and request['intentId'] is None and
                         state.get('tutorialId') == 1 and chapter == 1 and state.get('confirmed') is True)
    recovered = (progress.recovery_ready(state) is True and
                 request.get('recoveryId') == (state.get('recovery') or {}).get('id') and
                 request['intentId'] == intent.get('id'))
    authorized = (recovered if 'recoveryId' in request else
                  (requested_idea or legacy_first_game) and not progress._recovery(state))
    if (state.get('tutorialId') != request['tutorialId'] or chapter != request['guidedChapter'] or
            state.get('threadId') != request['threadId'] or not authorized or
            not state.get('testsCurrent') or
            (state.get('build') or {}).get('sourceHash') != request['sourceHash'] or
            state.get('revision', -1) < request['revision'] or
            (request['tutorialId'] == 1 and not recovered and not state.get('chapterReady'))):
        raise ValueError('The selected game, chapter, or checked idea changed. Use Play my game in the workshop.')
    # Delivery acknowledgments and preview timestamps may increment revision.
    # Selection away and back must still invalidate a previously queued request.
    with progress.connect() as con:
        changed = con.execute("SELECT 1 FROM events WHERE revision > ? AND action IN ('tutorial-selected','chapter-selected','studio-created','studio-selected') LIMIT 1",
                              (request['revision'],)).fetchone()
    if changed:
        raise ValueError('The selected game changed after this preview was requested.')


class Mailbox:
    def __init__(self, directory):
        self.directory = Path(directory)

    @contextmanager
    def opened(self):
        folder = self.directory
        if folder.absolute() != folder.resolve():
            raise ValueError('The private preview folder must not be a symbolic link.')
        parent = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(parent)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('The private preview folder is not owned by this desktop.')
            try: os.mkdir('preview-handoff', 0o700, dir_fd=parent)
            except FileExistsError: pass
            fd = os.open('preview-handoff', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError('The preview mailbox is not private to this desktop.')
            yield fd
        finally:
            os.close(fd)

    def read(self, fd, name):
        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
        try:
            info = os.fstat(handle)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    info.st_mode & 0o077 or info.st_size > LIMIT):
                raise ValueError('Invalid private preview message.')
            if info.st_nlink != 1:
                # Do not read links. A publisher removes its temporary link
                # before returning; the watcher may safely try on its next poll.
                raise PublicationPending('Private preview message is still publishing.')
            data = os.read(handle, LIMIT+1)
            if len(data) > LIMIT: raise ValueError('Preview message is too large.')
            return json.loads(data)
        finally:
            os.close(handle)

    def write(self, fd, name, value, exclusive=False):
        data = json.dumps(value, separators=(',', ':')).encode()
        if len(data) > LIMIT: raise ValueError('Preview message is too large.')
        temporary = '.'+str(uuid.uuid4())+'.tmp'
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        try:
            with os.fdopen(handle, 'wb') as output:
                output.write(data); output.flush(); os.fsync(output.fileno())
            if exclusive:
                os.link(temporary, name, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
            else:
                os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try: os.unlink(temporary, dir_fd=fd)
            except FileNotFoundError: pass


def request_preview(progress, state, timeout=WAIT_SECONDS):
    intent = state.get('intent') or {}
    request = {'schema': 1, 'requestId': str(uuid.uuid4()), 'threadId': state.get('threadId'),
               'tutorialId': progress.tutorial_id,
               'guidedChapter': state.get('guidedChapter') if progress.tutorial_id == 1 else None,
               'sourceHash': (state.get('build') or {}).get('sourceHash'), 'intentId': intent.get('id'),
               'revision': state.get('revision'), 'expiresAt': time.time()+min(timeout, WAIT_SECONDS)}
    if progress.recovery_ready(state): request['recoveryId'] = state['recovery']['id']
    task_thread = os.environ.get('CODEX_THREAD_ID')
    if task_thread and task_thread != request['threadId']:
        raise ValueError('Open the saved game chat before requesting its preview.')
    validate_binding(progress, state, request)
    mailbox = Mailbox(progress.directory); name = request['requestId']
    deadline = time.monotonic()+min(timeout, WAIT_SECONDS)+1
    with mailbox.opened() as fd:
        mailbox.write(fd, name+'.request', request, exclusive=True)
        while time.monotonic() < deadline:
            try: result = mailbox.read(fd, name+'.response')
            except FileNotFoundError:
                time.sleep(.05); continue
            if not isinstance(result, dict) or result.get('requestId') != name:
                raise ValueError('The desktop preview response was invalid. Use Play my game.')
            if result.get('ok') is not True:
                raise ValueError(result.get('error', 'Use Play my game in the workshop.'))
            opened = result.get('result') or {}
            if (opened.get('opened') is not True and opened.get('deferred') is not True) or opened.get('sourceHash') != request['sourceHash']:
                raise ValueError('The desktop did not verify this game window. Use Play my game.')
            return opened
        # Never retry an uncertain desktop action. A late/claimed request may
        # already have opened the window; the web control can inspect it safely.
        try: os.unlink(name+'.request', dir_fd=fd)
        except FileNotFoundError: pass
    raise ValueError('The desktop did not confirm the preview in time. Check the game window or use Play my game; this request will not be retried.')


class Receiver:
    def __init__(self, directory=None, progress_factory=None):
        from missions import Progress, STATE_DIR
        self.mailbox = Mailbox(directory if directory is not None else STATE_DIR)
        self.progress_factory = progress_factory or Progress

    def handle(self, request):
        from quick_build import LOCK
        from workshop_preview import Preview
        # Same order as HTTP selection: quick-build lock, then file build lock
        # inside Preview.open. Never hold a Relay lock or SQLite transaction.
        with LOCK:
            progress = self.progress_factory()
            progress.assert_current()
            result = Preview(progress).open(expected_source_hash=request['sourceHash'],
                                           expected_chapter=request['guidedChapter'],
                                           expected_request=request)
            return progress._record_preview_opened(result)

    def once(self):
        with self.mailbox.opened() as fd:
            lock = os.open('.receiver.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600, dir_fd=fd)
            try:
                info = os.fstat(lock)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1:
                    raise ValueError('Invalid preview receiver lock.')
                try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError: return
                names = sorted(name for name in os.listdir(fd) if re.fullmatch(r'[0-9a-f-]{36}\.request', name))
                for name in names[:64]:
                    identity = name[:-8]
                    publishing = False
                    try:
                        if not canonical_uuid(identity): continue
                        request = self.mailbox.read(fd, name)
                        if request.get('requestId') != identity: raise ValueError('Invalid preview request identity.')
                        validate_request(request)
                        try: self.mailbox.write(fd, identity+'.claimed', request, exclusive=True)
                        except FileExistsError:
                            if self.mailbox.read(fd, identity+'.claimed') != request:
                                raise ValueError('A preview request ID cannot be reused for another request.')
                            # A durable claim without a result means an uncertain
                            # service interruption, never permission to replay.
                            try: self.mailbox.read(fd, identity+'.response')
                            except FileNotFoundError:
                                self.mailbox.write(fd, identity+'.response', {'requestId':identity,'ok':False,
                                    'error':'The preview receiver restarted. Check the game window or use Play my game.'})
                            continue
                        result = self.handle(request)
                        self.mailbox.write(fd, identity+'.response', {'requestId':identity,'ok':True,'result':result})
                    except PublicationPending:
                        publishing = True
                    except (OSError, ValueError, TypeError, AttributeError, KeyError):
                        self.mailbox.write(fd, identity+'.response', {'requestId':identity,'ok':False,
                            'error':'This checked preview could not open. Use Play my game in the workshop.'})
                    finally:
                        if not publishing:
                            try: os.unlink(name, dir_fd=fd)
                            except FileNotFoundError: pass
            finally:
                os.close(lock)


def start_receiver():
    receiver = Receiver()
    def watch():
        while True:
            try: receiver.once()
            except (OSError, ValueError): pass  # Project can still be starting.
            time.sleep(.1)
    thread = threading.Thread(target=watch, name='checked-game-preview', daemon=True)
    thread.start()
    return thread
