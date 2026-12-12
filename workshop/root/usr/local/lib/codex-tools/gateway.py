"""LAN workshop login: fixed users map to private, persistent Docker desktops."""
from contextlib import contextmanager
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = Path('/gateway')
COOKIE = '__Host-workshop'
TTL = 12 * 60 * 60

def registry():
    value = json.loads((DATA / 'users.json').read_text())
    for user, record in value.items():
        if not re.fullmatch(r'user[1-9][0-9]*', user):
            raise ValueError('Invalid user registry')
        if not re.fullmatch(r'gamechangers-user-[1-9][0-9]*', record['backend']):
            raise ValueError('Invalid backend registry')
    return value

def device_backend(authorization):
    """Resolve a paired bearer to an existing workshop account's private backend."""
    scheme, _, token = (authorization or '').partition(' ')
    if scheme != 'Bearer' or not 32 <= len(token) <= 128 or not token.isascii():
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    try:
        devices = json.loads((DATA / 'p4-devices.json').read_text())
        if not isinstance(devices, dict):
            return None
        username = devices.get(digest)
        if not isinstance(username, str):
            return None
        record = registry().get(username)
        return record['backend'] + ':3001' if record else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None

@contextmanager
def database():
    connection = sqlite3.connect(DATA / 'sessions.sqlite', timeout=5)
    connection.execute('CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, username TEXT NOT NULL, expires INTEGER NOT NULL)')
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

def authenticate(username, password):
    if not isinstance(username, str) or not isinstance(password, str) or len(password) > 512:
        return False
    record = registry().get(username)
    salt = record['salt'] if record else 'invalid-user-salt'
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt.encode(), 300000).hex()
    return bool(record and hmac.compare_digest(digest, record['passwordHash']))

def new_session(username):
    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    with database() as db:
        db.execute('DELETE FROM sessions WHERE expires <= ?', (int(time.time()),))
        db.execute('INSERT INTO sessions VALUES (?,?,?)', (digest, username, int(time.time()) + TTL))
    return token

def token_from_cookie(header):
    try:
        cookie = SimpleCookie()
        cookie.load(header or '')
        token = cookie[COOKIE].value
        return token if re.fullmatch(r'[A-Za-z0-9_-]{43}', token) else None
    except (KeyError, ValueError):
        return None

def session(header):
    token = token_from_cookie(header)
    if not token:
        return None
    with database() as db:
        row = db.execute('SELECT username FROM sessions WHERE token = ? AND expires > ?',
                         (hashlib.sha256(token.encode()).hexdigest(), int(time.time()))).fetchone()
    if row is None:
        return None
    record = registry().get(row[0])
    return {'username': row[0], **record} if record else None

def remove_session(header):
    token = token_from_cookie(header)
    if token:
        with database() as db:
            db.execute('DELETE FROM sessions WHERE token = ?', (hashlib.sha256(token.encode()).hexdigest(),))

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=None, headers=None):
        data = json.dumps(body or {}).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(data)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == '/health':
            return self.reply(200, {'ok': True})
        if self.path == '/device-auth':
            backend = device_backend(self.headers.get('Authorization'))
            if not backend:
                return self.reply(401)
            return self.reply(200, headers={'X-Workshop-Backend': backend})
        if self.path not in ('/auth', '/session'):
            return self.reply(404)
        current = session(self.headers.get('Cookie'))
        if not current:
            return self.reply(401)
        if self.path == '/session':
            return self.reply(200, {'username': current['username'], 'name': current['name']})
        credentials = (current['backendUser'] + ':' + current['backendPassword']).encode()
        return self.reply(200, headers={
            'X-Workshop-Backend': current['backend'] + ':3001',
            'X-Workshop-Authorization': 'Basic ' + base64.b64encode(credentials).decode(),
        })

    def do_POST(self):
        expected = 'https://' + self.headers.get('Host', '')
        if self.headers.get('Origin') != expected or self.headers.get('X-Workshop-Action') != '1':
            return self.reply(403, {'error': 'Use the workshop sign-in page.'})
        if self.path == '/logout':
            remove_session(self.headers.get('Cookie'))
            return self.reply(200, {'ok': True}, {
                'Set-Cookie': COOKIE + '=; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=0'})
        if self.path != '/login':
            return self.reply(404)
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 2048 or self.headers.get('Content-Type') != 'application/json':
                raise ValueError()
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise ValueError()
        except (ValueError, json.JSONDecodeError):
            return self.reply(400, {'error': 'Enter your username and password.'})
        username = body.get('username', '').strip().lower() if isinstance(body.get('username'), str) else ''
        if not authenticate(username, body.get('password')):
            return self.reply(401, {'error': 'Check your username and password, then try again.'})
        # Signing in replaces this browser's prior session, never its saved desktop.
        remove_session(self.headers.get('Cookie'))
        token = new_session(username)
        return self.reply(200, {'ok': True}, {
            'Set-Cookie': COOKIE + '=' + token + '; Path=/; Secure; HttpOnly; SameSite=Lax; Max-Age=' + str(TTL)})

if __name__ == '__main__':
    os.umask(0o077)
    registry()
    ThreadingHTTPServer(('127.0.0.1', 9090), Handler).serve_forever()
