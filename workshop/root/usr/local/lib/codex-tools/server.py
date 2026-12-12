#!/usr/bin/env python3
"""Private controls for desktop app OAuth and its persistent keyring."""
import json, os
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import app_login, desktop_keyring, quick_build, audio_status
import p4_device_api
import workshop_store
from missions import Progress

def status():
    try: app_login.refresh_completion(lambda: quick_build.readiness().get('signedIn'))
    except Exception: pass
    return {'flow':app_login.status(), 'keyring':desktop_keyring.status()}

def tutorial_status():
    # Selection can happen while source hashes are read. Return one active lesson.
    for _ in range(3):
        result = Progress().status()
        course = result.get('course') or {}
        if result.get('tutorialId') == course.get('activeTutorial') and (
                result.get('tutorialId') != 1 or course.get('activeChapter') is None or
                result.get('guidedChapter', 1) == course.get('activeChapter')) and (
                result.get('tutorialId') != 5 or result.get('studioCreationId') == course.get('activeStudioCreation')):
            return result
    raise ValueError('Your tutorial changed while loading. Refresh to continue.')

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args): pass
    def reply(self, code, value):
        data = json.dumps(value).encode()
        self.send_response(code)
        self.send_header('Content-Type','application/json')
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        self.wfile.write(data)
    def authenticated(self): return bool(self.headers.get('X-Codex-Authenticated'))
    def do_GET(self):
        if self.path == workshop_store.REMOTE:
            return workshop_store.serve_remote(self, 'GET')
        if workshop_store.local_route(self.path):
            return workshop_store.serve_local(self, 'GET')
        if self.path.startswith(p4_device_api.PREFIX):
            return p4_device_api.dispatch(self, 'GET')
        if not self.authenticated(): return self.reply(401, {'error':'Desktop login required'})
        if self.path == '/auth/status': return self.reply(200,status())
        if self.path == '/arcade/status':
            try:
                from arcade import Arcade
                return self.reply(200, Arcade(Progress()).status())
            except Exception: return self.reply(503, {'error': 'The arcade is still loading. Your game is saved.'})
        if self.path in ('/mission/status', '/tutorials', '/studio/creations'):
            try: return self.reply(200, tutorial_status())
            except Exception: return self.reply(503, {'error': 'Your mission is still loading. Try again.'})
        if self.path == '/quick-build/status':
            try: return self.reply(200, quick_build.readiness())
            except Exception: return self.reply(503, {'error': 'The workshop is still starting.'})
        return self.reply(404, {'error':'Not found'})
    def do_POST(self):
        if self.path == workshop_store.REMOTE:
            return workshop_store.serve_remote(self, 'POST')
        if workshop_store.local_route(self.path):
            return workshop_store.serve_local(self, 'POST')
        if self.path.startswith(p4_device_api.PREFIX):
            return p4_device_api.dispatch(self, 'POST')
        expected = self.headers.get('X-Forwarded-Proto','https')+'://'+self.headers.get('Host','')
        if not self.authenticated() or self.headers.get('Origin') != expected or self.headers.get('X-Codex-Action') != '1':
            return self.reply(403, {'error':'Open this control on your Unraid desktop page.'})
        try:
            size = int(self.headers.get('Content-Length','0'))
            if not 0 < size <= (12288 if self.path == '/tutorial/intent' else 4096) or self.headers.get('Content-Type') != 'application/json': raise ValueError()
            body = json.loads(self.rfile.read(size))
            if not isinstance(body,dict): raise ValueError()
        except (ValueError,json.JSONDecodeError): return self.reply(400, {'error':'Invalid request'})
        if self.path == '/tutorial/restore':
            try:
                if set(body)!={'revision'} or type(body['revision']) is not int or body['revision']<0:
                    raise ValueError('Refresh your saved game before restoring it.')
                # Match selection lock order, then release the short control gate.
                # The build lock protects source and selection throughout recheck;
                # status and unrelated controls remain available to other threads.
                with ExitStack() as held:
                    with quick_build.LOCK:
                        progress=Progress()
                        held.enter_context(progress.build_lock())
                        quick_build.assert_selection_idle(progress.read())
                    result=progress.restore_and_check(body['revision'],_locked=True)
                return self.reply(200,{'ok':True,'restored':True,'status':result})
            except ValueError as error: return self.reply(409,{'error':str(error)})
            except Exception: return self.reply(503,{'error':'Your files were preserved. Refresh the recovery status before trying again.'})
        if self.path in ('/arcade/play', '/arcade/close'):
            try:
                from arcade import Arcade
                arcade = Arcade(Progress())
                if self.path.endswith('/play'):
                    if set(body) != {'id'}: raise ValueError('Choose a game from the arcade.')
                    arcade.open(body['id'])
                else:
                    if body: raise ValueError('This control only closes the arcade game.')
                    arcade.close()
                return self.reply(200, {'ok': True, 'status': arcade.status()})
            except ValueError as error: return self.reply(400, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'The arcade could not open or close. Your game is saved.'})
        if self.path == '/audio/check':
            try: return self.reply(200, audio_status.check())
            except ValueError as error: return self.reply(400, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'Could not test the desktop microphone.'})
        if self.path in ('/mission/played','/mission/reflect','/mission/preview','/mission/destination'):
            try:
                progress = Progress()
                if self.path.endswith('/preview'): result = progress.preview()
                else:
                    revision = body.get('revision')
                    if type(revision) is not int or revision < 0: raise ValueError('Refresh your mission before saving.')
                    if self.path.endswith('/played'): result = progress.played(revision)
                    elif self.path.endswith('/destination'): result = progress.destination(body.get('value'),revision)
                    else: result = progress.reflect(body.get('answer'), revision)
                return self.reply(200, result)
            except ValueError as error: return self.reply(400, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'Could not save your mission. Your previous progress is still saved.'})
        if self.path in ('/studio/new', '/studio/select', '/studio/remix'):
            try:
                remix = self.path.endswith('/remix')
                field = 'creationId' if self.path.endswith('/select') else 'requestId'
                expected_fields = {field, 'revision'} | ({'foundationId'} if remix else set())
                if set(body) != expected_fields or type(body.get('revision')) is not int or body['revision'] < 0:
                    raise ValueError('Refresh your saved creations before continuing.')
                if remix:
                    from arcade import Arcade
                    if Arcade(Progress()).status()['open']:
                        raise ValueError('Close the arcade game before making your remix.')
                    result = quick_build.studio_action('new', body[field], body['revision'], body['foundationId'])
                else:
                    result = quick_build.studio_action(self.path.rsplit('/', 1)[1], body[field], body['revision'])
                return self.reply(200, {'ok': True, 'status': result})
            except ValueError as error:
                return self.reply(400, {'error': str(error)})
            except Exception:
                return self.reply(503, {'error': 'Your creations are saved. Refresh before trying again.'})
        if self.path == '/tutorial/helper-mode':
            try:
                if set(body) != {'mode', 'revision'} or type(body.get('revision')) is not int:
                    raise ValueError('Refresh your workshop before choosing a helper.')
                with quick_build.LOCK:
                    progress = Progress()
                    quick_build.assert_selection_idle(progress.read())
                    result = progress.set_helper_mode(body['mode'], body['revision'])
                return self.reply(200, {'ok': True, 'status': result})
            except ValueError as error: return self.reply(409, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'Your helper setting could not be saved. Try again.'})
        if self.path in ('/tutorial/select', '/tutorial/chapter', '/tutorial/intent', '/tutorial/confirm', '/tutorial/build'):
            try:
                revision = body.get('revision')
                if type(revision) is not int or revision < 0:
                    raise ValueError('Refresh your tutorial before saving.')
                if self.path.endswith('/build'):
                    return self.reply(200, quick_build.launch_build(body.get('requestId'), body.get('intentId'), revision))
                if self.path.endswith('/select'):
                    result = quick_build.select_tutorial(body.get('tutorialId'), revision)
                elif self.path.endswith('/chapter'):
                    result = quick_build.select_chapter(body.get('chapter'), revision)
                elif self.path.endswith('/intent'):
                    with quick_build.LOCK:
                        saved = Progress().read()
                        quick_build.assert_selection_idle(saved)
                        result = Progress().save_intent(body.get('description'), body.get('category', 'custom'),
                            body.get('exampleId'), revision, body.get('intentId'))
                else:
                    with quick_build.LOCK:
                        result = Progress().confirm_intent(body.get('intentId'), revision)
                return self.reply(200, {'ok': True, 'status': result})
            except ValueError as error: return self.reply(400, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'Your saved game is safe. The tutorial control could not finish; refresh and try again.'})
        if self.path in ('/quick-build/start', '/quick-build/stop'):
            try:
                result = quick_build.start(body.get('requestId'), body.get('mode', 'voice')) if self.path.endswith('/start') else quick_build.stop()
                return self.reply(200, result)
            except ValueError as error: return self.reply(400, {'error': str(error)})
            except Exception: return self.reply(503, {'error': 'Could not open voice. Check that Codex is open and signed in, then try again.'})
        if self.path == '/auth/open':
            try:
                app_login.open_pending()
                return self.reply(200,status())
            except (OSError, ValueError) as error: return self.reply(400, {'error':str(error)})
        if self.path == '/auth/callback':
            try:
                app_login.return_callback(body.get('url'))
                return self.reply(200,status())
            except ValueError as error: return self.reply(400, {'error':str(error)})
            except Exception: return self.reply(503, {'error':'Could not return sign-in to the app. Check the desktop and try again.'})
        if self.path == '/auth/unlock':
            try:
                desktop_keyring.unlock(body.get('password'), body.get('remember') is True)
                return self.reply(200,status())
            except ValueError as error: return self.reply(400, {'error':str(error)})
            except Exception: return self.reply(400, {'error':'Could not unlock the keyring. Check the existing keyring password.'})
        return self.reply(404, {'error':'Not found'})

if __name__ == '__main__':
    os.umask(0o077)
    from preview_handoff import start_receiver
    p4_device_api.start_service()
    start_receiver()
    ThreadingHTTPServer(('127.0.0.1',8787),Handler).serve_forever()
