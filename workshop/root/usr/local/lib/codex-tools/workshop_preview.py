"""Own one checked mission preview. Never accept a PID, path, or command from HTTP."""
import fcntl
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import time
from contextlib import contextmanager

def identity(pid):
    """Linux process identity, including start ticks to reject recycled PIDs."""
    try:
        folder=Path('/proc')/str(pid)
        stat=(folder/'stat').read_text()
        fields=stat[stat.rfind(')')+2:].split()
        if fields[0]=='Z' or folder.stat().st_uid!=os.getuid(): return None
        return {'pid':pid,'start':fields[19],'executable':os.readlink(folder/'exe').removesuffix(' (deleted)')}
    except (OSError,ValueError,IndexError): return None

class Preview:
    def __init__(self,progress):
        self.progress=progress
        self.record=progress.directory/'preview-process.json'
    @contextmanager
    def locked(self):
        with (self.progress.directory/'preview-process.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            yield
    def executable(self):
        from core2_mission import target_device
        name = 'core2_game_host' if target_device(self.progress.read()) == 'core2-faces' else 'p4_game_host'
        return self.progress.project/'build-host'/('mission-'+self.progress.game_dir().name)/name
    def current(self):
        try:
            saved=json.loads(self.record.read_text())
            pid=saved.get('pid')
            if type(pid) is not int or pid<=1: return None
            actual=identity(pid)
            if not actual or any(actual[k]!=saved.get(k) for k in ('pid','start','executable')): return None
            # Only our mission build output may be managed; never native Codex.
            executable=Path(actual['executable'])
            if str(executable)!=str(self.executable()): return None
            return actual
        except (OSError,ValueError,TypeError,KeyError): return None
    def status(self):
        with self.locked(): return {'open':self.current() is not None}
    def _checked(self, expected_source_hash=None, expected_chapter=None, expected_request=None):
        self.progress.assert_current()
        state=self.progress.status()
        self.progress._require_requested_version(state)
        if expected_request is not None:
            from preview_handoff import validate_binding
            validate_binding(self.progress,state,expected_request)
        if expected_chapter is not None and state.get('guidedChapter') != expected_chapter:
            raise ValueError('The selected game chapter changed before its preview opened.')
        if not state['testsCurrent']: raise ValueError('Build and check your latest game first.')
        executable=Path(state['build']['executable']).resolve()
        if str(executable)!=str(self.executable()):
            raise ValueError('This game needs to be rebuilt in the workshop before previewing.')
        source_hash=state['build'].get('sourceHash')
        if not isinstance(source_hash,str) or not re.fullmatch(r'[0-9a-f]{64}',source_hash):
            raise ValueError('Check your game again before opening its preview.')
        if expected_source_hash is not None and source_hash != expected_source_hash:
            raise ValueError('The checked game changed before its preview opened.')
        return executable,source_hash
    def open(self, expected_source_hash=None, expected_chapter=None, expected_request=None):
        # Match selection/build lock order. Never acquire this lock again while closing.
        with self.progress.build_lock(), self.locked():
            from weekend_preview import other_preview
            if other_preview(self):
                raise ValueError('Another saved game is playing. Close its window before opening this game on the laptop.')
            executable,source_hash=self._checked(expected_source_hash,expected_chapter,expected_request)
            from workshop_flow import defer_preview
            deferred = defer_preview(self.progress, source_hash)
            if deferred: return deferred
            from arcade import Arcade
            # The same process lock is already held. A finished demo never
            # supplies a learner play event; replace it only at real preview time.
            arcade = Arcade(self.progress)
            demo_was_open = arcade.current() is not None
            arcade._close_locked()
            if demo_was_open:
                # Closing a real process can wait. Source edits made outside the
                # coordinator must not launch or credit an outdated checked game.
                executable,source_hash=self._checked(source_hash,expected_chapter,expected_request)
            current=self.current()
            if current:
                saved=json.loads(self.record.read_text())
                if saved.get('sourceHash') == source_hash:
                    return {'opened':True,'alreadyOpen':True,'sourceHash':source_hash}
                previous_hash=saved.get('sourceHash')
                if not isinstance(previous_hash,str) or not re.fullmatch(r'[0-9a-f]{64}',previous_hash):
                    raise ValueError('Close the earlier game window, then open your new version.')
                # An explicit checked launch may replace only this owned earlier version.
                # Failed termination preserves its record and must not start a duplicate.
                self._close_locked(current)
                # Source files can be edited outside the build helper. Recheck the exact
                # requested version and selection after waiting for the old process.
                executable,source_hash=self._checked(source_hash,expected_chapter,expected_request)
            from quick_build import environment
            with (self.progress.directory/'mission-preview.log').open('a') as log:
                process=subprocess.Popen([str(executable)],cwd=self.progress.project,
                    env={**environment(),'SDL_VIDEODRIVER':'x11','SDL_AUDIODRIVER':'pulseaudio',
                         'SDL_SHUTDOWN_DBUS_ON_QUIT':'1','P4_PREVIEW_FIT_TO_WINDOW':'1'},stdin=subprocess.DEVNULL,
                    stdout=log,stderr=log,start_new_session=True)
            try: process.wait(timeout=.7)
            except subprocess.TimeoutExpired:
                actual=identity(process.pid)
                if actual:
                    temporary=self.record.with_suffix('.new')
                    temporary.write_text(json.dumps({**actual,'sourceHash':source_hash}));os.chmod(temporary,0o600);temporary.replace(self.record)
                    return {'opened':True,'sourceHash':source_hash}
            raise ValueError('The game could not stay open. Open Grown-up view to read the preview log.')
    def _close_locked(self, expected=None):
        """Caller holds preview lock; signal one verified process, never a group."""
        actual=self.current()
        if expected is not None and actual is not None and actual != expected:
            raise ValueError('That game changed before it could close. Use its Close button.')
        if not actual:
            from weekend_preview import other_preview
            if other_preview(self):
                return {'closed':False, 'otherGameOpen':True}
            self.record.unlink(missing_ok=True)
            return {'closed':True}
        # pidfd pins this exact process even if it exits while the button runs.
        descriptor=os.pidfd_open(actual['pid'])
        try:
            if identity(actual['pid'])!=actual: raise ValueError('That game already closed. Try again.')
            signal.pidfd_send_signal(descriptor,signal.SIGTERM)
        finally: os.close(descriptor)
        deadline=time.monotonic()+2
        while time.monotonic()<deadline and self.current(): time.sleep(.05)
        if self.current(): raise ValueError('The game is still closing. Use its Close button.')
        try: os.waitpid(actual['pid'],os.WNOHANG)
        except (ChildProcessError,OSError): pass
        self.record.unlink(missing_ok=True)
        return {'closed':True}
    def close(self):
        with self.locked(): return self._close_locked()
