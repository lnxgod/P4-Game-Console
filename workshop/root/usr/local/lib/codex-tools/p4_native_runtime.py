"""Lease the dedicated workshop's official desktop and private virtual audio devices."""
from contextlib import contextmanager
import ctypes
from dataclasses import dataclass
import fcntl
import os
from pathlib import Path
import select
import signal
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import time

from p4_voice import VoiceUnavailable


ROOT = Path('/config/.codex/ipc/p4-native')
CONTROL = 'control.sock'
TX = 'p4_native_tx'
MIC = 'p4_native_mic'
RX = 'p4_native_rx'
TURN_SECONDS = 75
RETAINED_SECONDS = 180
UNAVAILABLE = 'The native voice desktop is unavailable. Use the signed-in workshop coach.'


@dataclass(frozen=True)
class NativeSession:
    env: dict
    tx_sink: str
    mic_source: str
    rx_sink: str
    deadline: float
    desktop_pid: int
    desktop_start: int


def audio_environment(root, base):
    return {**base, 'PULSE_SERVER': 'unix:' + str(root/'audio.sock'),
            'PULSE_RUNTIME_PATH': str(root), 'PULSE_STATE_PATH': str(root),
            'PULSE_COOKIE': str(root/'cookie'), 'PULSE_SOURCE': MIC, 'PULSE_SINK': RX}


class _DesktopStarting(VoiceUnavailable):
    pass


def _connect(command):
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(2)
        sock.connect(str(ROOT/CONTROL))
        sock.sendall(command)
        reply = sock.recv(1)
        if reply == b'B':
            raise VoiceUnavailable('Another native voice turn is active. Try again shortly.')
        if reply == b'N':
            raise _DesktopStarting(UNAVAILABLE)
        if reply != b'Y':
            raise VoiceUnavailable(UNAVAILABLE)
        return sock
    except (OSError, VoiceUnavailable) as error:
        sock.close()
        if isinstance(error, VoiceUnavailable):
            raise
        raise VoiceUnavailable(UNAVAILABLE) from None


def ready():
    with _connect(b'?'):
        pass


def _lease(*, retained=False):
    # The broker's N confirms it did not allocate a call. Wait only for this
    # explicit cold-start response; a busy owner or ambiguous socket loss fails.
    deadline = time.monotonic() + 6
    while True:
        try:
            return _connect(b'=' if retained else b'+')
        except _DesktopStarting:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(.25, remaining))


@contextmanager
def session(*, retained=False):
    from quick_build import environment
    with _lease(retained=retained) as sock:
        receipt = bytearray()
        try:
            while len(receipt) < 32:
                block = sock.recv(32 - len(receipt))
                if not block:
                    raise VoiceUnavailable(UNAVAILABLE)
                receipt.extend(block)
        except OSError:
            raise VoiceUnavailable(UNAVAILABLE) from None
        desktop_pid, desktop_start, generation = struct.unpack('!QQ16s',receipt)
        env = audio_environment(ROOT/generation.hex(), environment())
        yield NativeSession(env, TX, MIC, RX, time.monotonic() + (RETAINED_SECONDS if retained else TURN_SECONDS) - 2, desktop_pid, desktop_start)
        # Only a completed, verified UI hangup releases the still-warm desktop.
        # Exceptions and API process loss close the socket without this handshake.
        try:
            sock.sendall(b'.')
            if sock.recv(1) != b'Y':
                raise VoiceUnavailable(UNAVAILABLE)
        except OSError:
            raise VoiceUnavailable(UNAVAILABLE) from None


def _stop(child):
    if child and child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)


@contextmanager
def _viewport(env):
    geometry = subprocess.check_output(['xdotool','getdisplaygeometry'],env=env,text=True,timeout=3)
    width,height = map(int, geometry.split())
    if width >= 1920 and height >= 1200:
        yield
        return
    if _windows(env):
        raise RuntimeError('Another desktop is already open.')
    def randr(*args):
        return subprocess.check_output(['xrandr',*args],env=env,text=True,
                                       stderr=subprocess.DEVNULL,timeout=3)
    lines=randr('--current').splitlines()
    outputs=[line.split()[0] for line in lines if ' connected ' in line]
    active=[line.split()[0] for line in lines if line[:1].isspace() and '*' in line]
    if len(outputs)!=1 or len(active)!=1:
        raise RuntimeError('The native desktop needs one verified virtual display.')
    output,previous=outputs[0],active[0]
    mode='P4_VOICE_'+str(os.getpid())
    randr('--newmode',mode,'193.25','1920','2056','2256','2592','1200','1203','1209','1245','-hsync','+vsync')
    try:
        randr('--addmode',output,mode)
        try:
            randr('--output',output,'--mode',mode)
            try:
                yield
            finally:
                randr('--output',output,'--mode',previous)
        finally:
            randr('--delmode',output,mode)
    finally:
        randr('--rmmode',mode)


def _pulse(root, env):
    # No ALSA, monitor of the shared desktop, or hardware discovery modules are
    # loaded. Even an application selecting "default" sees only synthetic audio.
    root.mkdir(mode=0o700, exist_ok=True)
    cookie = root/'cookie'
    if not cookie.exists():
        with cookie.open('xb') as f:
            f.write(os.urandom(256))
        cookie.chmod(0o600)
    config = root/'audio.pa'
    config.write_text(
        f'load-module module-native-protocol-unix socket={root}/audio.sock auth-cookie={cookie}\n'
        f'load-module module-null-sink sink_name={TX} rate=16000 channels=1\n'
        f'load-module module-remap-source master={TX}.monitor source_name={MIC} source_properties=device.description=P4GameMicrophone\n'
        f'load-module module-null-sink sink_name={RX} rate=48000 channels=2\n'
        f'set-default-source {MIC}\nset-default-sink {RX}\n')
    penv = dict(env)
    penv.pop('DBUS_SESSION_BUS_ADDRESS', None)
    # Start an independent server, rather than having the daemon address a server
    # from the PULSE_SERVER setting that is intended for its clients.
    penv.pop('PULSE_SERVER', None)
    # X11 discovery belongs to the normal desktop process, not this server.
    penv.pop('DISPLAY', None)
    child = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--pulse-owner',
                              str(os.getpid()), str(config)],
                             env=penv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            if child.poll() is not None:
                break
            if (root/'audio.sock').exists():
                def default(kind):
                    value = subprocess.run(['pactl','get-default-'+kind],env=env,
                                           capture_output=True,text=True,timeout=2)
                    return value.stdout.strip()
                if default('source') == MIC and default('sink') == RX:
                    return child
            time.sleep(.15)
        raise RuntimeError(f'Private audio could not start (exit {child.poll()}, socket {(root / "audio.sock").exists()}).')
    except BaseException:
        _stop(child)
        raise


def _windows(env):
    query = subprocess.run(['xdotool','search','--onlyvisible','--class','^chatgpt$'],
                           env=env, capture_output=True, text=True, timeout=2)
    if query.returncode == 1:
        return []
    query.check_returncode()
    windows = []
    for window in query.stdout.splitlines():
        pid = subprocess.run(['xdotool','getwindowpid',window],env=env,
                             capture_output=True,text=True,timeout=2)
        windows.append(int(pid.stdout.strip()) if pid.stdout.strip().isdigit() else 0)
    return windows


def _existing_desktop_process():
    # Electron may retain a profile owner without a visible window. Its normal
    # single-instance forwarding would otherwise open someone else's window.
    for process in Path('/proc').iterdir():
        if not process.name.isdecimal():
            continue
        try:
            if process.stat().st_uid == os.getuid() and (process/'comm').read_text().strip() == 'ChatGPT':
                return True
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            pass
    return False


def _owns_window(pid, owner):
    from owned_commands import identity
    seen = set()
    while pid > 1 and pid not in seen:
        if pid == owner:
            return True
        seen.add(pid)
        row = identity(pid)
        if not row:
            return False
        pid = row['parent']
    return False


def owns_desktop_process(pid, session):
    from owned_commands import identity
    root = identity(session.desktop_pid)
    return bool(root and root['start'] == session.desktop_start and root['uid'] == os.getuid()
                and root['state'] not in ('X','Z') and _owns_window(pid, session.desktop_pid))


def _watch_parent(parent):
    return ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0) == 0 and os.getppid() == parent


def _app_owner(parent):
    # The owned-command helper drains only this Electron process tree on loss
    # of its caller. The kernel also closes that caller on loss of the broker.
    if not _watch_parent(parent):
        return 1
    import owned_commands
    return owned_commands.run(['/usr/local/bin/codex-desktop'],timeout=7*24*3600).returncode


class Broker:
    def __init__(self, generation, env):
        self.generation = generation
        self.recycle = False
        self.env = env
        self.app = None
        self.owner = None
        self.expires = 0
        self.next_launch = 0
        self.visible = False
        self.next_probe = 0

    def release(self, *, reset):
        if self.owner:
            self.owner.close()
            self.owner = None
        if reset:
            self.recycle = True
            _stop(self.app)
            self.app = None
            self.visible = False
            self.next_launch = time.monotonic() + 1
            self.next_probe = 0

    def maintain(self, now):
        if self.owner and (now >= self.expires or self.app is None or self.app.poll() is not None):
            self.release(reset=True)
            return
        if now < self.next_probe:
            return
        self.next_probe = now + .7
        windows = _windows(self.env)
        if self.app and self.app.poll() is None:
            self.visible = bool(windows) and all(_owns_window(pid,self.app.pid) for pid in windows)
            return
        self.release(reset=False)
        self.visible = False
        # Never adopt or close a separate operator-owned desktop.
        if windows or now < self.next_launch or _existing_desktop_process():
            return
        self.app = subprocess.Popen([sys.executable, str(Path(__file__).resolve()),
                                     '--app-owner',str(os.getpid())],env=self.env,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL)
        self.next_launch = now + 8

    def run(self, listener, pulse, stopping):
        while not stopping() and pulse.poll() is None and not self.recycle:
            now = time.monotonic()
            self.maintain(now)
            if self.recycle:
                break
            channels = [listener] + ([self.owner] if self.owner else [])
            readable,_,_=select.select(channels,[],[],.25)
            if self.owner and self.owner in readable:
                try:
                    done = self.owner.recv(1) == b'.'
                    if done:
                        self.owner.sendall(b'Y')
                except OSError:
                    done = False
                self.release(reset=not done)
                if self.recycle:
                    break
            if listener not in readable:
                continue
            client,_ = listener.accept()
            client.settimeout(.5)
            try:
                command = client.recv(1)
                if command in (b'+', b'=') and self.owner:
                    client.sendall(b'B')
                elif command in (b'?', b'+', b'=') and self.visible:
                    if command == b'?':
                        client.sendall(b'Y')
                    else:
                        from owned_commands import identity
                        app = identity(self.app.pid)
                        if not app or app['state'] in ('X','Z'):
                            client.sendall(b'N')
                            continue
                        client.sendall(b'Y' + struct.pack('!QQ16s',self.app.pid,app['start'],self.generation))
                        self.owner = client
                        self.expires = time.monotonic() + (RETAINED_SECONDS if command == b'=' else TURN_SECONDS)
                else:
                    client.sendall(b'N')
            except OSError:
                pass
            finally:
                if client is not self.owner:
                    client.close()


def supervise():
    if os.geteuid()==0 or os.environ.get('P4_LIVE_VOICE_MODE')!='chatgpt-native':
        return 2
    ROOT.mkdir(mode=0o700,parents=True,exist_ok=True)
    ROOT.chmod(0o700)
    env=dict(os.environ)
    stop=[False]
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_: stop.__setitem__(0,True))
    with (ROOT/'supervisor.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # The tmpfs is private to this workspace and the flock excludes a live
        # supervisor. A socket from a previous exited process is safe to replace.
        path=ROOT/CONTROL
        path.unlink(missing_ok=True)
        with _viewport(env), socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            listener.bind(str(path))
            path.chmod(0o600)
            listener.listen(8)
            try:
                while not stop[0]:
                    generation=secrets.token_bytes(16)
                    audio_dir=ROOT/generation.hex()
                    isolated=audio_environment(audio_dir,env)
                    broker=Broker(generation,isolated)
                    pulse=None
                    try:
                        pulse=_pulse(audio_dir,isolated)
                        broker.run(listener,pulse,lambda: stop[0])
                    finally:
                        broker.release(reset=True)
                        _stop(pulse)
                        # No other client can reopen an old generation's socket
                        # or route late audio into the next project.
                        if audio_dir.exists():
                            shutil.rmtree(audio_dir)
                    if not stop[0]:
                        time.sleep(.3)
            finally:
                path.unlink(missing_ok=True)
    return 0 if stop[0] else 1


if __name__=='__main__':
    if len(sys.argv)==3 and sys.argv[1]=='--app-owner':
        raise SystemExit(_app_owner(int(sys.argv[2])))
    if len(sys.argv)==4 and sys.argv[1]=='--pulse-owner':
        if not _watch_parent(int(sys.argv[2])):
            raise SystemExit(1)
        os.execv('/usr/bin/pulseaudio',['pulseaudio','-n','--daemonize=no','--use-pid-file=no',
                                       '--exit-idle-time=-1','--log-target=stderr','-F',sys.argv[3]])
    raise SystemExit(supervise())
