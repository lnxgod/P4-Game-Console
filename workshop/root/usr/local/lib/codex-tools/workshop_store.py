"""Share verified Workshop cartridges through the classroom's Tab5 broker."""
import base64
import hashlib
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import stat
import time
from urllib.parse import urlsplit
import uuid

import p4_store_storage as storage

LOCAL = '/classroom-store'
REMOTE = '/p4/v1/classroom-store'
CONFIG = Path('/etc/gamechangers/classroom-store.json')
CA_FILE = CONFIG.with_name('classroom-store-ca.pem')
STATION = Path('/etc/gamechangers/station')
SESSION = Path('/run/gamechangers-station/session.json')
MAX_MESSAGE = 768 * 1024
_paired_course = None
TOKEN = re.compile(r'[A-Za-z0-9_-]{43}')
ACTIONS = {'workshop_catalog', 'workshop_artifact', 'publish_cartridge', 'unpublish', 'publish_browser_game', 'browser_recipe'}
BROWSER_PLAY = re.compile(LOCAL + r'/([0-9a-f]{32})/play')
CART_ROUTE = re.compile(LOCAL + r'/([0-9a-f]{32})/cart')


# Keep the classroom shelf consistent with the Tab5's known content identities.
# Match whole titles and package IDs so that original student titles remain available.
RESTRICTED_GAMES = frozenset({
    'doom', 'doom 1', 'doom 2', 'doom ii', 'doom 3', 'doom 64', 'doom arena',
    'doom arena by game changers', 'doom shareware', 'final doom', 'ultimate doom',
    'the ultimate doom', 'freedoom', 'freedoom: phase 1', 'freedoom: phase 2',
    'pure hades', 'doom1', 'doom2', 'freedoom1', 'freedoom2', 'gcadoom',
    'doom.wad', 'doom1.wad', 'doom2.wad', 'freedoom1.wad', 'freedoom2.wad',
    'purehades.wad', 'dwango5.wad', 'arena2.wad', 'tnt.wad', 'plutonia.wad',
    'doom.p4g', 'doom2.p4g',
})


def visible_game(game):
    if os.environ.get('P4_KIDS_MODE') == '0':
        return True
    for key in ('title', 'cartridge_title', 'display_title', 'name', 'package_id'):
        value = game.get(key)
        if isinstance(value, str):
            name = value.strip().casefold()
            if name == 'org.p4console.gamechangersai':
                return False
            name = name.removeprefix('org.p4console.')
            if name in RESTRICTED_GAMES or name.startswith(('doom: ', 'doom ii: ')):
                return False
    return True


def require_visible(game):
    if not visible_game(game):
        raise StoreError(404, 'This game is unavailable in Kids Mode.')


class StoreError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def enabled():
    return STATION.is_dir() or bool(relay_digest()) or CONFIG.is_file()


def relay_digest():
    digest = os.environ.get('P4_CLASSROOM_TOKEN_SHA256', '')
    if re.fullmatch(r'[0-9a-f]{64}', digest) and os.environ.get('P4_STORE_SOCKET', '').strip():
        return digest
    return ''


def local_route(path):
    path = path.partition('?')[0]
    return path == LOCAL or path.startswith(LOCAL + '/')


def broker_request(action, body):
    import p4_maker_jobs as maker
    import p4_shared_games as shared
    try:
        return shared._request(action, body)
    except shared.NotOwner as error:
        raise StoreError(403, str(error)) from error
    except shared.Unavailable as error:
        raise StoreError(503, str(error)) from error
    except maker.Conflict as error:
        raise StoreError(409, str(error)) from error
    except KeyError:
        raise StoreError(404, 'That game is no longer on your class shelf.') from None


def pairing():
    info = CONFIG.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022
            or info.st_size > 4096):
        raise ValueError('Invalid classroom store pairing file.')
    config = json.loads(CONFIG.read_bytes())
    if not isinstance(config, dict) or set(config) != {'origin', 'token'}:
        raise ValueError('Invalid classroom store pairing.')
    return credentials(config)


def credentials(config):
    if not isinstance(config.get('origin'), str) or not isinstance(config.get('token'), str):
        raise ValueError('Invalid classroom store pairing.')
    origin = urlsplit(config['origin'])
    if (origin.scheme != 'https' or not origin.hostname or origin.username is not None
            or origin.password is not None or origin.path not in ('', '/') or origin.query or origin.fragment or not TOKEN.fullmatch(config['token'])):
        raise ValueError('Invalid classroom store HTTPS origin or token.')
    return origin, config['token']


def station_pairing():
    try:
        with os.fdopen(os.open(SESSION, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            meta = os.fstat(stream.fileno())
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0
                    or meta.st_mode & 0o027 or meta.st_size > 8192):
                raise ValueError('Invalid session file.')
            config = json.loads(stream.read(8193))
        if (not isinstance(config, dict) or type(config.get('expiresAt')) not in (int, float)
                or not time.time() < config['expiresAt']):
            raise ValueError('Station session expired.')
        return credentials(config)
    except (OSError, ValueError, RecursionError):
        raise StoreError(503, 'Connect to the class network. Your instructor can check this laptop’s connection.') from None


def store_request(action, body):
    station = STATION.is_dir()
    if not station and os.environ.get('P4_STORE_SOCKET', '').strip():
        return broker_request(action, body)
    connection = None
    try:
        origin, token = station_pairing() if station else pairing()
        ca = STATION / 'ca.pem' if station else CA_FILE
        context = ssl.create_default_context(cafile=str(ca) if station or ca.is_file() else None)
        connection_type = http.client.HTTPSConnection
        if station:
            from gamechangers_broker import BrokerConnection
            connection_type = BrokerConnection
        connection = connection_type(origin.hostname, origin.port, context=context, timeout=12)
        connection.request('POST', REMOTE, json.dumps({'action': action, 'body': body}),
                           {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        response = connection.getresponse()
        data = response.read(MAX_MESSAGE + 1)
        if len(data) > MAX_MESSAGE:
            raise ValueError('Oversized store response.')
        if response.status == 401:
            raise StoreError(403, 'Ask your instructor to check this laptop’s store pairing.')
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError('Invalid store response.')
        if response.status in (400, 403, 404, 409) and isinstance(result.get('error'), str):
            raise StoreError(response.status, result['error'][:240])
        if response.status != 200:
            raise ValueError('Store request failed.')
        return result
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        raise StoreError(503, 'The class shelf is unavailable. Check your connection or ask your instructor.') from None
    finally:
        if connection:
            connection.close()


def read_json(handler, limit):
    length = handler.headers.get('Content-Length', '')
    if (handler.headers.get('Content-Type') != 'application/json'
            or not re.fullmatch(r'[0-9]{1,7}', length) or not 0 < int(length) <= limit):
        raise StoreError(400, 'Invalid classroom store request.')
    previous_timeout = handler.connection.gettimeout()
    try:
        handler.connection.settimeout(15)
        data = handler.rfile.read(int(length))
    finally:
        handler.connection.settimeout(previous_timeout)
    if len(data) != int(length):
        raise StoreError(400, 'The classroom store request was interrupted. Try again.')
    value = json.loads(data)
    if not isinstance(value, dict):
        raise StoreError(400, 'Invalid classroom store request.')
    return value


def serve_remote(handler, method):
    digest = relay_digest()
    if not digest:
        return handler.reply(404, {'error': 'Classroom game sharing is disabled.'})
    scheme, _, token = handler.headers.get('Authorization', '').partition(' ')
    if (scheme != 'Bearer' or not TOKEN.fullmatch(token)
            or not hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), digest)):
        return handler.reply(401, {'error': 'Use this laptop’s classroom store pairing.'})
    if method != 'POST':
        return handler.reply(405, {'error': 'Use the classroom store client.'})
    try:
        request = read_json(handler, MAX_MESSAGE)
        action, body = request.get('action'), request.get('body')
        if action == 'workshop_course' and body == {}:
            return serve_course(handler, remote=True)
        if action == 'workshop_course_answer' and isinstance(body, dict):
            return serve_course(handler, remote=True, answer_body=body)
        if not isinstance(action, str) or action not in ACTIONS or not isinstance(body, dict):
            raise StoreError(400, 'Unknown classroom store action.')
        return handler.reply(200, broker_request(action, body))
    except (ValueError, RecursionError):
        return handler.reply(400, {'error': 'Invalid classroom store request.'})
    except StoreError as error:
        return handler.reply(error.status, {'error': str(error)})
    except OSError:
        return handler.reply(503, {'error': 'The class shelf is unavailable. Please try again.'})


def checked_release(revision=None, checksum=None):
    from device_send import checked_artifacts
    from missions import Progress

    progress = Progress()
    try:
        with progress.build_lock():
            state, artifacts = checked_artifacts(progress)
            if len(artifacts) != 1 or artifacts[0]['kind'] != 'p4g':
                raise ValueError('Choose a checked Tab5 game packaged as one cartridge.')
            cart = artifacts[0]
            if revision is not None and (state['revision'] != revision or cart['sha256'] != checksum):
                raise ValueError('Your checked game changed. Review the version again before sharing.')
            title, package_id, _ = storage.cartridge_identity(cart['data'])
            require_visible({'title': title, 'package_id': package_id, 'name': cart['name']})
            project = uuid.UUID(state['learnerId']).hex
            return {'title': title, 'revision': state['revision'], 'sha256': cart['sha256']}, cart, project
    except (OSError, ValueError, storage.Conflict) as error:
        message = str(error) if not isinstance(error, OSError) else 'Check your current Tab5 game before sharing it.'
        raise StoreError(409, message) from error


def download(handler, share):
    result = store_request('workshop_artifact', {'share': share})
    try:
        game = result['game']
        require_visible(game)
        name = game['name']
        data = storage.decode(result['cartridge'], storage.MAX_CART)
        identity = storage.cartridge_identity(data)
        if (game['share'] != share or not storage.CARTRIDGE_NAME.fullmatch(name)
                or len(data) != game['bytes'] or storage.digest(data) != game['sha256']
                or identity != (game['title'], game['package_id'], game['launcher_id'])):
            raise ValueError('Cartridge mismatch.')
    except (KeyError, TypeError, ValueError, storage.Conflict):
        raise StoreError(503, 'This download could not be verified. Ask your instructor to check the release.') from None
    handler.send_response(200)
    handler.send_header('Content-Type', 'application/octet-stream')
    handler.send_header('Content-Disposition', 'attachment; filename="' + name + '"')
    handler.send_header('Content-Length', str(len(data)))
    handler.send_header('Cache-Control', 'no-store')
    handler.send_header('X-Content-Type-Options', 'nosniff')
    handler.end_headers()
    handler.wfile.write(data)


def send_player_bytes(handler, mime, data, policy=None):
    handler.send_response(200)
    for name,value in (('Content-Type',mime),('Content-Length',str(len(data))),('Cache-Control','no-store'),
                       ('Referrer-Policy','no-referrer'),('X-Content-Type-Options','nosniff')):
        handler.send_header(name,value)
    if policy:
        handler.send_header('Content-Security-Policy',policy)
        handler.send_header('X-Frame-Options','DENY')
    handler.end_headers()
    handler.wfile.write(data)


def serve_local(handler, method):
    if not handler.authenticated():
        return handler.reply(401, {'error': 'Open your Workshop to see shared games.'})
    path, _, query = handler.path.partition('?')
    if method == 'GET' and path == LOCAL + '/status' and not query:
        if not STATION.is_dir():
            return handler.reply(200, {'enabled': enabled()})
        try:
            return handler.reply(200, store_request('access', {}))
        except StoreError as error:
            return handler.reply(200, {'enabled': True, 'unlocked': False, 'unavailable': True,
                                       'message': str(error)})
    if method == 'GET' and path == LOCAL + '/course' and not query:
        return serve_course(handler)
    if method == 'POST':
        origin = handler.headers.get('X-Forwarded-Proto', 'http') + '://' + handler.headers.get('Host', '')
        if handler.headers.get('Origin') != origin or handler.headers.get('X-Codex-Action') != '1':
            return handler.reply(403, {'error': 'Use the sharing controls in your Workshop.'})
    if method == 'POST' and path == LOCAL + '/course/answer' and not query:
        try:
            return serve_course(handler, answer_body=read_json(handler, 4096))
        except StoreError as error:
            return handler.reply(error.status, {'error': str(error)})
        except (ValueError, RecursionError):
            return handler.reply(400, {'error': 'Use the answer box in your lesson.'})
    if not enabled():
        return handler.reply(404, {'error': 'Ask your instructor to connect this station to the class shelf.'})
    try:
        # Candidate review and sharing both touch local game files. Get an
        # authoritative grant before either reads the currently checked build.
        if STATION.is_dir() and path in (LOCAL + '/candidate', LOCAL + '/share'):
            if store_request('access', {}).get('unlocked') is not True:
                raise StoreError(403, 'Finish step 5 to open your class app store.')
        if method == 'GET' and path == LOCAL:
            before = re.fullmatch(r'before=([0-9a-f]{32})', query) if query else None
            if query and not before:
                raise ValueError('Invalid shelf page.')
            page = store_request('workshop_catalog', {'before': before[1]} if before else {})
            return handler.reply(200, {**page, 'games': [g for g in page['games'] if visible_game(g)]})
        if not query:
            if method == 'GET' and path.startswith(LOCAL+'/assets/'):
                from workshop_browser_game import asset, worker_policy
                try:
                    mime, data = asset(path[len(LOCAL+'/assets/'):])
                except KeyError:
                    raise StoreError(404, 'Unknown arcade player asset.') from None
                return send_player_bytes(handler,mime,data,worker_policy(path[len(LOCAL+'/assets/'):]))
            if method == 'GET' and (play := BROWSER_PLAY.fullmatch(path)):
                from workshop_browser_game import player
                shared = store_request('browser_recipe', {'share':play[1]})
                require_visible(shared['recipe'])
                data, policy = player(shared['recipe'],'/flash/kid/#classroom-store')
                return send_player_bytes(handler,'text/html; charset=utf-8',data,policy)
            if method == 'POST' and path == LOCAL + '/share-browser':
                body = read_json(handler,48*1024)
                if isinstance(body.get('recipe'), dict):
                    require_visible(body['recipe'])
                return handler.reply(201, store_request('publish_browser_game',body))
            if method == 'GET' and path == LOCAL + '/candidate':
                candidate, _, _ = checked_release()
                return handler.reply(200, candidate)
            if method == 'GET' and (cart := CART_ROUTE.fullmatch(path)):
                return download(handler, cart[1])
            if method == 'POST' and path == LOCAL + '/share':
                body = read_json(handler, 4096)
                if (set(body) != {'share', 'revision', 'sha256', 'description', 'confirm'}
                        or type(body['revision']) is not int or body['confirm'] is not True):
                    raise ValueError('Confirm the checked game you want to share.')
                description = storage.ascii_text(body['description'], 160, allow_empty=True).strip()
                share = storage.ident(body['share'])
                _, cart, project = checked_release(body['revision'], body['sha256'])
                release = store_request('publish_cartridge', {
                    'share': share, 'project': project, 'job': cart['sha256'][:32],
                    'description': description, 'name': cart['name'], 'sha256': cart['sha256'],
                    'cartridge': base64.b64encode(cart['data']).decode('ascii'),
                })
                return handler.reply(201, release)
            if method == 'POST' and path == LOCAL + '/unshare':
                body = read_json(handler, 256)
                if set(body) != {'share', 'confirm'} or body['confirm'] is not True:
                    raise ValueError('Confirm the release you want to take off the shelf.')
                return handler.reply(200, store_request('unpublish', {'share': storage.ident(body['share'])}))
        raise StoreError(404, 'Unknown classroom store control.')
    except (ValueError, RecursionError) as error:
        return handler.reply(400, {'error': 'Invalid classroom store request.' if isinstance(error, (json.JSONDecodeError, RecursionError)) else str(error)})
    except StoreError as error:
        return handler.reply(error.status, {'error': str(error)})
    except OSError:
        return handler.reply(503, {'error': 'The class shelf is unavailable. Please try again.'})


def validate_lesson_answer(body):
    if (not isinstance(body, dict) or not {'starterId', 'stageId', 'answer'} <= body.keys()
            or body.keys() - {'starterId', 'stageId', 'answer', 'previous'}
            or not isinstance(body['starterId'], str) or not re.fullmatch('[a-z][a-z0-9-]{0,39}', body['starterId'])
            or type(body['stageId']) is not int or not 1 <= body['stageId'] <= 5
            or not isinstance(body['answer'], str) or not 1 <= len(body['answer'].strip()) <= 600
            or (body.get('previous') is not None and (not isinstance(body['previous'], str)
                or not re.fullmatch('[a-zA-Z0-9_-]{1,60}', body['previous'])))):
        raise ValueError('Choose a lesson and a step, then write a short answer.')


def serve_course(handler, *, remote=False, answer_body=None):
    global _paired_course
    try:
        if answer_body is not None:
            validate_lesson_answer(answer_body)
        enabled_here = os.environ.get('P4_WORKSHOP_LESSON') == '1'
        if not remote and not STATION.is_dir() and CONFIG.is_file() and not relay_digest():
            # The paired host controls enrollment. Remember only a public catalog and
            # pairing-file identity so an enrolled station can finish a lesson offline.
            info = CONFIG.stat()
            pairing_key = (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size)
            try:
                if answer_body is None:
                    course = store_request('workshop_course', {})
                    _paired_course = (pairing_key, course.get('lessonTracks')) if course.get('lessonTracks') else None
                    return handler.reply(200, course)
                return handler.reply(200, store_request('workshop_course_answer', answer_body))
            except StoreError as error:
                if error.status in (401, 403, 404):
                    _paired_course = None
                if error.status != 503:
                    raise
                from arcade_course import lesson_tracks
                if not enabled_here and (not _paired_course or _paired_course[0] != pairing_key
                                         or _paired_course[1] != lesson_tracks()):
                    raise
                enabled_here = True
        if not enabled_here:
            if remote or answer_body is not None:
                return handler.reply(404, {'error': 'The arcade course is not enabled.'})
            return handler.reply(200, {'enabled': False})
        if answer_body is None:
            from arcade_course import catalog
            return handler.reply(200, catalog())
        from arcade_course import lesson_tracks
        from arcade_lesson_turn import answer
        if answer_body['starterId'] not in lesson_tracks():
            raise ValueError('Choose a game from the workshop lessons.')
        result = answer(answer_body['starterId'], answer_body['stageId'], answer_body['answer'],
                        previous=answer_body.get('previous'))
        return handler.reply(200, result)
    except StoreError as error:
        return handler.reply(error.status, {'error': str(error)})
    except ValueError as error:
        if answer_body is not None and not isinstance(error, json.JSONDecodeError):
            return handler.reply(400, {'error': str(error)})
        return handler.reply(503, {'error': 'The arcade course is unavailable. Try again soon.'})
    except (OSError, KeyError):
        return handler.reply(503, {'error': 'The arcade course is unavailable. Try again soon.'})
