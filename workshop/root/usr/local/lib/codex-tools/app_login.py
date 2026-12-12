"""Bridge only OAuth links created by the running desktop app."""
import fcntl, hmac, http.client, json, os, re, socket, subprocess, tempfile, time
from pathlib import Path
from urllib.parse import urlsplit, parse_qs, urlencode
FLOW_FILE = Path('/config/.codex/ipc/app-login.json')
LOCK_FILE = Path('/config/.codex/ipc/app-login.lock')

def one(query, name):
    values = query.get(name, [])
    if len(values) != 1: raise ValueError('Invalid app login URL')
    return values[0]

def parse_login(url):
    if not isinstance(url, str) or len(url) > 12000: raise ValueError('Invalid app login URL')
    parsed = urlsplit(url)
    if parsed.scheme == 'https' and parsed.netloc == 'chatgpt.com' and parsed.path == '/codex/desktop-auth':
        parsed = urlsplit(one(parse_qs(parsed.query), 'authorize_url'))
    if parsed.scheme != 'https' or parsed.netloc != 'auth.openai.com' or parsed.path != '/oauth/authorize':
        raise ValueError('Not a desktop app login URL')
    query = parse_qs(parsed.query)
    redirect = one(query, 'redirect_uri')
    if redirect not in ('http://localhost:1455/auth/callback', 'http://127.0.0.1:1455/auth/callback'):
        raise ValueError('Unsupported app callback address')
    state = one(query, 'state')
    if not 16 <= len(state) <= 256: raise ValueError('Invalid app login state')
    return state

def write_flow(value):
    FLOW_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.app-login-', dir=FLOW_FILE.parent)
    try:
        with os.fdopen(fd, 'w') as output: json.dump(value, output)
        os.replace(name, FLOW_FILE)
    finally:
        if os.path.exists(name): os.unlink(name)

def capture(url):
    state = parse_login(url)
    LOCK_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(LOCK_FILE, 'a') as lock:
        os.chmod(LOCK_FILE, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        write_flow({'phase':'waiting', 'url':url, 'state':state, 'created':time.time()})

def read_flow():
    try:
        flow = json.loads(FLOW_FILE.read_text())
        if flow.get('phase') == 'waiting' and time.time()-flow.get('created',0) > 600:
            return {'phase':'expired'}
        return flow
    except (OSError, ValueError): return {'phase':'idle'}

def status():
    flow = read_flow()
    return {'phase':flow.get('phase','idle')}

def browser_environment():
    environment = dict(os.environ)
    try:
        session = json.loads(Path('/config/.codex/ipc/desktop-environment.json').read_text())
        for key in ('DISPLAY','XAUTHORITY','DBUS_SESSION_BUS_ADDRESS','XDG_RUNTIME_DIR'):
            if session.get(key): environment[key] = session[key]
    except (OSError, ValueError): pass
    if not environment.get('DISPLAY'):
        raise ValueError('The desktop is still starting. Try again in a moment.')
    return environment

def open_browser(url):
    parse_login(url)
    environment = browser_environment()
    profile = Path('/config/.config/codex-login-browser')
    profile.mkdir(parents=True, exist_ok=True, mode=0o700)
    # An app window has no general browser toolbar. The official login page
    # talks directly to the app's unchanged localhost receiver inside Docker.
    subprocess.Popen(['/usr/bin/chromium', '--no-sandbox', '--no-first-run',
        '--no-default-browser-check', '--disable-sync', '--disable-extensions',
        '--disable-session-crashed-bubble',
        '--force-device-scale-factor=1.4', '--window-size=800,850',
        '--class=CodexSignIn', '--user-data-dir='+str(profile), '--app='+url],
        env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, start_new_session=True)

def open_pending():
    flow = read_flow()
    if flow.get('phase') != 'waiting':
        raise ValueError('Choose Sign in with ChatGPT inside the desktop app first.')
    open_browser(flow['url'])


def callback_listening():
    try:
        with socket.create_connection(('127.0.0.1', 1455), timeout=0.3):
            return True
    except OSError:
        return False

def refresh_completion(signed_in):
    """Forget the pending URL only after the native receiver and account agree."""
    flow = read_flow()
    if flow.get('phase') not in ('waiting', 'expired', 'returned') or callback_listening():
        return
    if signed_in() is not True:
        return
    with open(LOCK_FILE, 'a') as lock:
        os.chmod(LOCK_FILE, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        if read_flow() != flow:
            return
        write_flow({'phase': 'complete'})
    close_login_windows()

def close_login_windows():
    """Close only this integration's dedicated login windows after success."""
    try:
        environment = browser_environment()
        found = subprocess.run(['xdotool', 'search', '--class', '^CodexSignIn$'],
            env=environment, capture_output=True, text=True, timeout=3)
        for window in found.stdout.split():
            if window.isdecimal():
                subprocess.run(['xdotool', 'windowclose', window], env=environment,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=3)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass  # Sign-in success does not depend on closing a browser window.

def parse_callback(url):
    if not isinstance(url, str) or len(url) > 3500 or any(ord(c) < 32 for c in url):
        raise ValueError('Paste the complete localhost return link from the sign-in tab.')
    parsed = urlsplit(url.strip())
    if (parsed.scheme != 'http' or
        parsed.netloc not in ('127.0.0.1:1455', 'localhost:1455') or
        parsed.path != '/auth/callback' or parsed.fragment):
        raise ValueError('Use the localhost:1455/auth/callback return link from this app sign-in.')
    query = parse_qs(parsed.query, keep_blank_values=True, max_num_fields=12)
    state, code = one(query, 'state'), one(query, 'code')
    if not state.isascii() or not 16 <= len(state) <= 256 or not re.fullmatch(r'[A-Za-z0-9._~-]{8,2048}', code):
        raise ValueError('The sign-in return link is incomplete. Start app sign-in again.')
    # Rebuild only the supported fields. The destination is never caller-controlled.
    values = {'code': code, 'state': state}
    if 'scope' in query:
        values['scope'] = one(query, 'scope')
    # New OpenAI callbacks identify their issuer. Validate it here, but keep
    # the forwarded fields compatible with older native localhost receivers.
    if 'iss' in query and one(query, 'iss') not in ('https://auth.openai.com', 'https://auth.openai.com/'):
        raise ValueError('Unsupported sign-in return issuer.')
    if set(query) - {'code', 'state', 'scope', 'iss'}:
        raise ValueError('Unsupported sign-in return link.')
    return state, '/auth/callback?' + urlencode(values)

def return_callback(url):
    state, path = parse_callback(url)
    LOCK_FILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(LOCK_FILE, 'a') as lock:
        os.chmod(LOCK_FILE, 0o600)
        fcntl.flock(lock, fcntl.LOCK_EX)
        flow = read_flow()
        if flow.get('phase') != 'waiting':
            raise ValueError('Start a new sign-in in the desktop app, then use its return link.')
        if not hmac.compare_digest(state, flow.get('state', '')):
            raise ValueError('That return link belongs to a different sign-in. Use the latest app sign-in.')
        connection = http.client.HTTPConnection('127.0.0.1', 1455, timeout=15)
        try:
            connection.request('GET', path)
            response = connection.getresponse()
            response.read(65536)
            if response.status not in (200, 302, 303):
                raise ValueError('The app could not accept that return link. Start sign-in again.')
            # Some app versions finish after loading their local success page.
            # Never follow a response to another host or forward its body/tokens.
            if response.status in (302, 303):
                target = urlsplit(response.getheader('Location', ''))
                if (target.scheme in ('', 'http') and
                    target.netloc in ('', '127.0.0.1:1455', 'localhost:1455') and
                    target.path == '/success' and not target.fragment):
                    connection.close()
                    connection = http.client.HTTPConnection('127.0.0.1', 1455, timeout=5)
                    try:
                        connection.request('GET', target.path + ('?' + target.query if target.query else ''))
                        completion = connection.getresponse()
                        completion.read(65536)
                    except OSError:
                        pass  # The native app may already have closed the receiver.
            # Codes are single-use: do not persist the callback, code, or old URL/state.
            write_flow({'phase': 'returned'})
        except (OSError, http.client.HTTPException):
            raise ValueError('The app receiver is unavailable. Check the desktop, then restart sign-in if needed.') from None
        finally:
            connection.close()
