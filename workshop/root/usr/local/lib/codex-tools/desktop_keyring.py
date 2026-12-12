"""Unlock the desktop's existing default keyring; never change its password."""
import os, tempfile, secrets, subprocess
from pathlib import Path
BUS_FILE = Path('/config/.codex/ipc/desktop-bus')
PASSWORD_FILE = Path('/config/.local/state/codex-desktop/keyring-password')

def connect():
    import dbus
    address = BUS_FILE.read_text().strip()
    bus = dbus.bus.BusConnection(address)
    obj = bus.get_object('org.freedesktop.secrets', '/org/freedesktop/secrets')
    service = dbus.Interface(obj, 'org.freedesktop.Secret.Service')
    collection = service.ReadAlias('default', timeout=3)
    if str(collection) == '/':
        bus.close()
        raise RuntimeError('Default keyring is not ready')
    props = dbus.Interface(bus.get_object('org.freedesktop.secrets', collection), 'org.freedesktop.DBus.Properties')
    return dbus, bus, obj, service, collection, props

def status():
    bus = None
    try:
        _, bus, _, _, _, props = connect()
        return {'available': True, 'locked': bool(props.Get('org.freedesktop.Secret.Collection', 'Locked', timeout=3)), 'remembered': PASSWORD_FILE.is_file()}
    except Exception:
        return {'available': False, 'locked': None, 'remembered': PASSWORD_FILE.is_file()}
    finally:
        if bus: bus.close()

def save_password(password, destination=PASSWORD_FILE):
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.keyring-', dir=destination.parent)
    try:
        with os.fdopen(fd, 'w') as output: output.write(password)
        os.chmod(name, 0o600)
        os.replace(name, destination)
    finally:
        if os.path.exists(name): os.unlink(name)

def unlock(password, remember=False):
    if not isinstance(password, str) or not password or len(password.encode()) > 512:
        raise ValueError('Enter the existing keyring password.')
    dbus, bus, obj, service, collection, props = connect()
    session = None
    try:
        if not props.Get('org.freedesktop.Secret.Collection', 'Locked', timeout=3):
            # An unlocked collection cannot validate a supplied password.
            if remember and not PASSWORD_FILE.is_file():
                raise ValueError('The keyring is already unlocked. Enter its password here after the next restart to remember it.')
            return
        _, session = service.OpenSession('plain', dbus.String('', variant_level=1), timeout=3)
        secret = dbus.Struct((session, dbus.Array([], signature='y'), dbus.ByteArray(password.encode()), 'text/plain; charset=utf8'), signature='oayays')
        internal = dbus.Interface(obj, 'org.gnome.keyring.InternalUnsupportedGuiltRiddenInterface')
        internal.UnlockWithMasterPassword(collection, secret, timeout=10)
        if props.Get('org.freedesktop.Secret.Collection', 'Locked', timeout=3):
            raise ValueError('The keyring did not unlock. Check its password.')
        if remember: save_password(password)
    finally:
        if session:
            try: dbus.Interface(bus.get_object('org.freedesktop.secrets', session), 'org.freedesktop.Secret.Session').Close(timeout=3)
            except Exception: pass
        bus.close()

def initialize_fresh(home=Path('/config'), destination=PASSWORD_FILE):
    """Create a private automatic keyring only when this profile has no keyring."""
    folder = home / '.local/share/keyrings'
    if folder.is_symlink() or (folder.exists() and any(folder.iterdir())):
        return False
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    password = destination.read_text() if destination.exists() else secrets.token_urlsafe(48)
    if not destination.exists():
        save_password(password, destination)
    subprocess.run(['gnome-keyring-daemon', '--unlock', '--components=secrets'],
                   input=password, text=True, env={**os.environ, 'HOME': str(home)},
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10, check=True)
    return True


if __name__ == '__main__':
    try:
        initialize_fresh()
        if PASSWORD_FILE.is_file(): unlock(PASSWORD_FILE.read_text())
    except Exception:
        pass  # Leave the normal unlock prompt available, without logging secrets.
