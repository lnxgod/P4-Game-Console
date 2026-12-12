"""Opt-in lab server. Same authenticated controls, plus owned game preview close."""
import json, os, uuid
import voice_handoff
from http.server import ThreadingHTTPServer
from server import Handler as BaseHandler
import missions
from workshop_preview import Preview

class Handler(BaseHandler):
    def do_GET(self):
        if self.path=='/workshop/activity':
            if not self.authenticated(): return self.reply(401,{'error':'Desktop login required'})
            unavailable={'available':False,'requiresAttention':True}
            try:
                # Playing a saved game does not navigate the native chat. Observe
                # the prepared desktop scope that the fixed status probe authorizes.
                # Its snapshot still includes approvals/errors from every seen chat.
                thread=None
                try:
                    prepared=json.loads(voice_handoff.STATE.read_text()).get('threadId')
                    thread=str(uuid.UUID(prepared))
                except (OSError,ValueError,TypeError,AttributeError): pass
                if not thread: thread=missions.Progress().read().get('threadId')
                if not thread: return self.reply(200,unavailable)
                observations=[]
                for path in voice_handoff.IPC.glob(voice_handoff.PREFIX+'*.sock'):
                    try:
                        value=voice_handoff.exchange(path,{'action':'status','threadId':thread},timeout=2).get('activity')
                        if isinstance(value,dict): observations.append(value)
                    except (OSError,ValueError): continue
                if observations:
                    available=any(v.get('available') is True for v in observations)
                    busy=any(v.get('busy') is True for v in observations)
                    blocking=any(v.get('blockingAttention') is True or (v.get('available') is True and v.get('requiresAttention') is not False) for v in observations)
                    idle=not available and not busy and not blocking and all(v.get('idleDesktop') is True for v in observations)
                    return self.reply(200,{'available':available,'busy':busy,'requiresAttention':not available or blocking,
                                          'blockingAttention':blocking,'idleDesktop':idle})
            except Exception: pass
            return self.reply(200,unavailable)
        if self.path=='/workshop/preview':
            if not self.authenticated(): return self.reply(401,{'error':'Desktop login required'})
            try: return self.reply(200,Preview(missions.Progress()).status())
            except Exception: return self.reply(503,{'error':'Game window status is unavailable.'})
        return super().do_GET()
    def do_POST(self):
        if self.path!='/workshop/close-preview': return super().do_POST()
        expected=self.headers.get('X-Forwarded-Proto','https')+'://'+self.headers.get('Host','')
        if not self.authenticated() or self.headers.get('Origin')!=expected or self.headers.get('X-Codex-Action')!='1':
            return self.reply(403,{'error':'Open this control on your workshop page.'})
        if self.headers.get('Content-Type')!='application/json' or self.headers.get('Content-Length')!='2' or self.rfile.read(2)!=b'{}':
            return self.reply(400,{'error':'This button only closes the workshop game.'})
        try: return self.reply(200,Preview(missions.Progress()).close())
        except ValueError as e: return self.reply(400,{'error':str(e)})
        except Exception: return self.reply(503,{'error':'Use the game window’s Close button, then return to the workshop.'})

if __name__=='__main__':
    if os.environ.get('CODEX_WORKSHOP_LAB')!='true': raise SystemExit('This service is only for the isolated workshop lab.')
    os.umask(0o077)
    from preview_handoff import start_receiver
    import p4_device_api
    p4_device_api.start_service()
    start_receiver()
    ThreadingHTTPServer(('127.0.0.1',8787),Handler).serve_forever()
