"""A standalone weekend booth. Guest recordings and builds live only for their request."""
import hashlib
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import os
import sys
import re
import ssl
import threading
import time
from urllib.parse import urlsplit

import weekend_brief

WEB = Path(__file__).resolve().parents[3] / 'share/codex-desktop/weekend-event/web'
STAFF_KIT = WEB.parent / 'staff' / 'cores3-kit.zip'
CORE2_KIT = WEB.parent / 'staff' / 'core2-demo-kit.zip'
FILES = {'/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript'),
         '/open-idea.js': ('open-idea.js', 'text/javascript'), '/poster.js': ('poster.js','text/javascript'),
         '/handheld-result.js': ('handheld-result.js', 'text/javascript'),
         '/arcade-star.webp': ('play/star.webp','image/webp'),
         '/connect.js': ('connect.js', 'text/javascript'), '/call.js': ('call.js', 'text/javascript'),
         '/opening.wav': ('opening.wav', 'audio/wav'),
         '/style.css': ('style.css', 'text/css'), '/patrol.webp': ('patrol.webp', 'image/webp'),
         '/rally.webp': ('rally.webp', 'image/webp')}
BUILD_SLOTS = threading.BoundedSemaphore(6)
CALL_SLOTS = threading.BoundedSemaphore(6)
GAME_SLOTS = threading.BoundedSemaphore(8)
GAME_ROUTES = {'/api/game/' + action: 'game-' + action for action in
               ('status', 'open', 'ports', 'install', 'install-status', 'list')}
CALL_ROUTES = {'/api/call/' + action: action for action in ('start', 'status', 'finish', 'end')}
EVENT_ROUTES = {**CALL_ROUTES, '/api/workshop':'workshop', '/api/build':'handheld-build',
                '/api/game/install':'game-install', '/api/game/open':'game-open',
                '/api/laptop-game':'keyboard-build'}
EVENT_PHASES = ('starting','connected','ended','failed','complete','open-idea',
                'building','workshop-starting','workshop-started','workshop-unavailable','workshop-resumable')


def native_call(action, body):
    """Forward a fixed local operation. Only the learner's native service handles sign-in."""
    if action not in (*CALL_ROUTES.values(), *GAME_ROUTES.values(), 'build', 'revision','open-plan', 'workshop'):
        raise ValueError('Unknown voice operation.')
    conn = HTTPConnection('127.0.0.1', 3001, timeout=42 if action == 'start' else 7)
    try:
        conn.request('POST', '/flash/api/native/weekend-call/'+action, json.dumps(body),
                     {'Content-Type':'application/json','Origin':'http://127.0.0.1:3001','X-Codex-Action':'1'})
        response = conn.getresponse()
        raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError('Unexpected response from Workshop.')
        result = json.loads(raw)
        if not isinstance(result, dict):
            raise ValueError('Unexpected response from Workshop.')
        return response.status, result
    finally:
        conn.close()


def workshop_handoff(body):
    required = {'callId', 'target', 'idea', 'twist'}
    if (not isinstance(body, dict) or not required <= body.keys() <= required | {'poll'}
            or type(body.get('poll',False)) is not bool
            or not isinstance(body['callId'], str)
            or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', body['callId'])
            or body['target'] not in ('p4', 'core2') or not all(
                isinstance(body[k], str) and 0 < len(body[k].strip()) <= 220 for k in ('idea', 'twist'))):
        return 400, {'error': 'Choose the handheld and finished game plan from your call.'}
    encoded = json.dumps([body['idea'], body['twist']], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    request = {'callId': body['callId'], 'target': body['target'],
               'briefHash': hashlib.sha256(encoded).hexdigest(), 'poll': body.get('poll',False)}
    deadline = time.monotonic() + 90
    try:
        while True:
            code, result = native_call('workshop', request)
            phase = result.get('phase')
            if code == 200 and phase in ('workshop-started','workshop-resumable'):
                return 200, result
            if code == 200 and phase == 'workshop-unavailable':
                return 409, result
            if code in (400,404,409,410):
                return 409, {'requiresInterview':True,'error':'That interview has ended. Your idea is saved. Talk about it again to open Workshop.'}
            if code != 200 or phase != 'workshop-starting':
                break
            if 'poll' in body:
                return 202, {'phase':'workshop-starting','target':body['target']}
            if time.monotonic() >= deadline:
                break
            request['poll'] = True
            time.sleep(.35)
    except (OSError, HTTPException, ValueError):
        pass
    message = 'Workshop has not answered yet. Check Workshop on this laptop, then try the same game again.'
    return 503, {'phase': 'workshop-unavailable', 'error': message, 'message': message,'statusUnknown':True}


class Handler(BaseHTTPRequestHandler):
    server_version = 'WeekendArcade'

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_request(self, code='-', size='-'):
        # Access paths can include unexpected user input. Retain no guest dialogue.
        pass

    def handle_one_request(self):
        self.request_started = time.monotonic()
        self.call_tag = None
        self.game_target = None
        self.workshop_poll = False
        super().handle_one_request()

    def note_request(self, body):
        if not isinstance(body, dict):
            return
        call_id = body.get('callId')
        if isinstance(call_id, str) and re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}', call_id):
            self.call_tag = hashlib.sha256(call_id.encode('ascii')).hexdigest()[:12]
        if body.get('target') in ('laptop','p4','core2','s3'):
            self.game_target = body['target']
        self.workshop_poll = self.path == '/api/workshop' and body.get('poll') is True

    def send_data(self, status, mime, data):
        self.send_response(status)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store' if mime.startswith('application/json') else 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        if urlsplit(self.path).path == '/play/original-worker.js':
            from workshop_browser_game import worker_policy
            policy = worker_policy('original-worker.js')
        else:
            policy = "default-src 'self'; script-src 'self'; worker-src 'self'; style-src 'self'; img-src 'self'; media-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        self.send_header('Content-Security-Policy', policy)
        self.end_headers()
        self.wfile.write(data)

    def reply(self, status, obj):
        disconnected = False
        try:
            self.send_data(status, 'application/json', json.dumps(obj, separators=(',', ':')).encode())
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            disconnected = True
        if self.command == 'POST' and self.path in EVENT_ROUTES:
            phase = obj.get('phase') if isinstance(obj, dict) else None
            waiting = (self.path == '/api/call/status' and phase in ('starting','connected')
                       or self.workshop_poll and phase=='workshop-starting')
            if waiting and status < 400 and not disconnected:
                return
            event = {'operation':EVENT_ROUTES[self.path], 'status':int(status),
                     'elapsedMs':round((time.monotonic()-self.request_started)*1000)}
            if self.workshop_poll: event['operation'] = 'workshop-status'
            if phase in EVENT_PHASES: event['phase'] = phase
            if self.call_tag: event['call'] = self.call_tag
            if self.game_target: event['target'] = self.game_target
            if disconnected: event['clientDisconnected'] = True
            print('weekend_request', json.dumps(event, separators=(',', ':')), flush=True)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == '/health':
            return self.reply(200, {'service': 'weekend-arcade', 'ready': True})
        if url.path == '/staff/cores3-kit.zip' and STAFF_KIT.is_file():
            return self.send_data(200, 'application/zip', STAFF_KIT.read_bytes())
        if url.path == '/staff/core2-demo-kit.zip' and CORE2_KIT.is_file():
            return self.send_data(200, 'application/zip', CORE2_KIT.read_bytes())
        if url.path == '/api/questions':
            return self.reply(410, {'error': 'Open Weekend Arcade and talk to Cody about your own idea.'})
        item = FILES.get(url.path)
        if not item or not (WEB/item[0]).is_file():
            return self.reply(404, {'error':'This page is unavailable.'})
        self.send_data(200, item[1], (WEB/item[0]).read_bytes())

    def local_station(self):
        host = urlsplit('//' + self.headers.get('Host', '')).hostname
        return (self.client_address[0] == '127.0.0.1' and self.server.server_address[0] == '127.0.0.1'
                and host in ('127.0.0.1', 'localhost'))

    def do_POST(self):
        try:
            origin = urlsplit(self.headers.get('Origin',''))
            if (origin.scheme not in ('http','https') or origin.netloc != self.headers.get('Host')
                    or self.headers.get('X-Weekend-Action') != '1'):
                return self.reply(403, {'error':'Open the Weekend Arcade page to make a game.'})
            endpoints = {'/api/build': ('application/json', 2048, BUILD_SLOTS),
                         '/api/workshop': ('application/json', 8192, BUILD_SLOTS),
                         **{route: ('application/json', 4096, GAME_SLOTS) for route in GAME_ROUTES},
                         **{route: ('application/json', 32768 if action == 'start' else 256, CALL_SLOTS)
                            for route, action in CALL_ROUTES.items()}}
            if self.path not in endpoints:
                return self.reply(404, {'error':'This activity is unavailable.'})
            typ, limit, slots = endpoints[self.path]
            if self.headers.get_content_type() != typ:
                return self.reply(415, {'error':'Please try that answer again.'})
            if not re.fullmatch(r'[0-9]{1,7}', self.headers.get('Content-Length','')):
                return self.reply(411, {'error':'Please send one complete answer.'})
            length = int(self.headers['Content-Length'])
            if not 0 < length <= limit:
                return self.reply(413, {'error':'Try a shorter answer.'})
            if not slots.acquire(blocking=False):
                return self.reply(HTTPStatus.TOO_MANY_REQUESTS, {'error':'The booth is busy. Try again in a moment.'})
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self.reply(400, {'error':'Please send the answer again.'})
                try:
                    body = json.loads(raw)
                except (ValueError, UnicodeError):
                    return self.reply(400, {'error':'Please send your two answers again.'})
                self.note_request(body)
                if self.path in GAME_ROUTES:
                    if not self.local_station():
                        return self.reply(403, {'error':'Open your game on the Workshop laptop.'})
                    if not isinstance(body, dict):
                        return self.reply(400, {'error':'Select a game in Weekend Arcade.'})
                    try:
                        code, result = native_call(GAME_ROUTES[self.path], body)
                    except (ValueError, OSError, HTTPException):
                        return self.reply(503, {'error':'Workshop is reconnecting. Check your game again in a moment.'})
                    return self.reply(code, result)
                if self.path == '/api/workshop':
                    if not self.local_station():
                        return self.reply(403, {'error':'Open Weekend Arcade on your Workshop laptop.'})
                    return self.reply(*workshop_handoff(body))
                if self.path in CALL_ROUTES:
                    if not self.local_station():
                        return self.reply(403, {'error':'Open Weekend Arcade on the Workshop laptop to call your helper.'})
                    if not isinstance(body, dict):
                        return self.reply(400, {'error':'Please open a new call.'})
                    try:
                        code, payload = native_call(CALL_ROUTES[self.path], body)
                    except (ValueError, OSError, HTTPException):
                        return self.reply(503, {'error':'Your helper could not connect. Check Wi-Fi and Workshop sign-in, then try again.'})
                    if code >= 400:
                        if CALL_ROUTES[self.path] == 'finish' and code in (400, 409):
                            return self.reply(code, {'error':'Tell your helper what you want to make or change first.'})
                        return self.reply(code, {'error': 'Your helper could not connect. Check Workshop sign-in or try again.'})
                    return self.reply(200, payload)
                # Old tabs expect a finished cartridge here. Require the learner to
                # reopen the original writer rather than acknowledge a build that never ran.
                return self.reply(409, {'error':'Refresh Weekend Arcade and choose Build It Now to build your game in Workshop.'})
            finally:
                slots.release()
        except (ConnectionError, TimeoutError):
            return
        except Exception as error:
            print('Weekend build error:',type(error).__name__,flush=True)
            return self.reply(503, {'error':'The booth could not finish this turn. Your answers are here to try again.'})


def self_check():
    for kit in (CORE2_KIT, STAFF_KIT):
        if not kit.is_file():
            raise FileNotFoundError(kit)
    for item, _ in FILES.values():
        if not (WEB/item).is_file():
            raise FileNotFoundError(item)
def main():
    self_check()
    if sys.argv[1:] == ['--self-check']:
        print('Weekend assets and handheld game targets are ready.')
        return
    server = ThreadingHTTPServer((os.getenv('WEEKEND_BIND','127.0.0.1'), int(os.getenv('WEEKEND_PORT','3018'))), Handler)
    cert, key = os.getenv('WEEKEND_TLS_CERT'), os.getenv('WEEKEND_TLS_KEY')
    if cert or key:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert,key)
        # A browser may preconnect without making a request. Complete the TLS
        # handshake in its request thread so other booths can still connect.
        server.socket = context.wrap_socket(server.socket,server_side=True,do_handshake_on_connect=False)
    with server:
        server.serve_forever()


if __name__ == '__main__':
    main()
