"""Opt-in real call setup on an explicit paired Voice visit, never on health.

One background owner opens the existing signed-in RTC with the exact project
context. It sends no microphone or appendText, creates no turn/delivery receipt,
and transfers the call once to that same visit. The original owner handles End,
timeout and every constructor failure through the opening/closing admission barrier.
HTTP holds the ordinary voice lock only while publishing the background owner.
"""
import hashlib
import json
import os
import secrets
import threading
import time

_LOCK=threading.RLock()
_opening=None
_closing=False
_ended={}
CONNECT_SECONDS=25
IDLE_SECONDS=40
HARD_SECONDS=180


def enabled():
    import p4_voice_ingress as ingress
    return ingress.enabled() and os.environ.get('P4_LIVE_CALL_OPEN')=='1'


def _fingerprint(history,context,draft,welcome):
    return hashlib.sha256(json.dumps([history,context,draft,welcome],sort_keys=True,
        separators=(',',':'),ensure_ascii=False).encode()).digest()


def _cancelled_visit(key):
    now=time.monotonic()
    for k,expiry in list(_ended.items()):
        if expiry<=now:del _ended[k]
    return key in _ended


class Opening:
    def __init__(self,api,key,draft,welcome):
        self.api=api;self.key=key;self.draft=draft;self.welcome=welcome
        self.cancelled=threading.Event();self.done=threading.Event()
        self.call=None;self.fingerprint=None;self.hard=time.monotonic()+HARD_SECONDS
        self.error=False;self.cleaned=True;self.timer=None
        self.closed=threading.Event();self.closer=None;self.claimed=False
        self.thread=threading.Thread(target=self.run,name='p4-live-call-open',daemon=True)

    def run(self):
        import p4_voice_ingress as ingress
        import p4_voice_sessions as sessions
        import p4_codex_realtime_input as media
        owner,project,visit=self.key
        try:
            self.api._bind_voice_project(project,owner)
            history,context=self.api._input_context(project,self.draft,self.welcome,owner)
            self.fingerprint=_fingerprint(history,context,self.draft,self.welcome)
            if self.cancelled.is_set():return
            if not ingress.close_retained() or not sessions.close_for_input():
                raise self.api.RequestError(409,'Another live voice turn is active.',code='voice_busy')
            # A retained timer may have claimed an old call after start's
            # admission check. Only this worker may wait for its actual cleanup.
            if not ingress.native_ready(owner,CONNECT_SECONDS,self.cancelled.is_set,opening=False):
                raise self.api.RequestError(409,'Another live call is closing.',code='voice_busy')
            if self.cancelled.is_set():return
            self.cleaned=False
            try:
                self.call=media.Session(project,secrets.token_hex(16),history,context,self.draft,
                    deadline=time.monotonic()+CONNECT_SECONDS,cancelled=self.cancelled.is_set)
            except BaseException as error:
                self.cleaned=getattr(error,'cleanup_verified',False) is True
                raise
            if self.cancelled.is_set():return
            if not self.call.prepared(deadline=time.monotonic()+3,cancelled=self.cancelled.is_set):
                raise self.api.RequestError(503,'The live call did not become ready.')
            with _LOCK:
                if self.cancelled.is_set():return
                self.timer=threading.Timer(IDLE_SECONDS,lambda:_expire(self))
                self.timer.daemon=True;self.timer.start()
        except BaseException:
            self.error=True
        finally:
            if self.cancelled.is_set() or self.error:
                if self.call is not None:
                    call,self.call=self.call,None
                    self.cleaned=ingress._abort(call)
                if not self.cleaned:ingress._cleanup_failed=True
            self.done.set()


def _finish_close(item):
    """Only a background closer may wait for construction or abort its call."""
    global _closing
    import p4_voice_ingress as ingress
    try:
        item.done.wait()
        with _LOCK:
            call,item.call=item.call,None
        if call is not None:item.cleaned=ingress._abort(call)
        if not item.cleaned:ingress._cleanup_failed=True
    except BaseException:
        item.cleaned=False;ingress._cleanup_failed=True
    finally:
        with _LOCK:
            if _closing is item:_closing=False
            item.closed.set()


def _close_locked(item):
    """Publish the cleanup barrier before starting a cleanup worker."""
    global _opening,_closing
    import p4_voice_ingress as ingress
    if _closing:
        return _closing is item
    if _opening is not item:return False
    item.cancelled.set()
    if item.timer:item.timer.cancel()
    _opening=None;_closing=item
    item.closer=threading.Thread(target=_finish_close,args=(item,),
                                 name='p4-live-call-close',daemon=True)
    try:item.closer.start()
    except BaseException:
        # Keep the owner and barrier: no other request may open over this call.
        item.cleaned=False;ingress._cleanup_failed=True
        return False
    return True


def _expire(expected):
    with _LOCK:
        if _opening is expected:_close_locked(expected)


def admit(key,api):
    """Immediate ownership check; this never waits, opens, or closes a call."""
    import p4_voice_ingress as ingress
    with _LOCK:
        if ingress._cleanup_failed:
            raise api.RequestError(503,'The previous live call could not be closed.')
        if _cancelled_visit(key):
            raise api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
        if _closing and _closing.key!=key:
            raise api.RequestError(409,'The previous live call is closing.',code='voice_busy')
        if _opening is not None:
            if _opening.key!=key:
                raise api.RequestError(409,'Another voice visit is connecting.',code='voice_busy')
            if _opening.cancelled.is_set():
                raise api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')


def idle(owner=None):
    """Strict native-admission barrier, including the caller's own cleanup.

    owner is accepted for legacy callers, but never relaxes the resource barrier.
    """
    import p4_voice_ingress as ingress
    with _LOCK:
        return _opening is None and not _closing and not ingress._cleanup_failed


def connecting(key):
    """An explicit call for this exact visit is still making its connection."""
    with _LOCK:
        return (_opening is not None and _opening.key == key and
                not _opening.cancelled.is_set() and not _opening.done.is_set())


def discard(key):
    """Cancel only this prepared visit, asynchronously, without ending it."""
    with _LOCK:
        if _closing:
            return _closing.key!=key or _closing.closer is not None
        item=_opening
        if item is None or item.key!=key:return True
        return _close_locked(item)


def _reply(item):
    if not item.done.is_set():return 202,{'state':'connecting'}
    if item.error or item.cancelled.is_set() or item.call is None:
        raise item.api.RequestError(503,'The live call could not connect. End Voice and try again.',code='voice_retry')
    return 200,{'state':'connected'}


def start(api,owner,project,visit,draft,welcome):
    global _opening
    import p4_voice_ingress as ingress
    import p4_live_voice
    if not enabled():raise api.RequestError(404,'Live call opening is disabled.')
    if p4_live_voice.ready()!='codex-realtime':raise api.RequestError(503,'Live voice is unavailable.')
    if (not isinstance(draft,str) or len(draft.encode())>4096 or '\0' in draft
            or welcome not in (None,'new','returning')):
        raise api.RequestError(400,'Invalid live call context.')
    key=owner,project,visit
    with _LOCK:
        if _closing:raise api.RequestError(409,'The previous live call is closing.',code='voice_busy')
        if _cancelled_visit(key):raise api.RequestError(409,'This voice visit ended.',code='voice_cancelled')
        if ingress._cleanup_failed:raise api.RequestError(503,'The previous live call could not be closed.')
        if _opening is not None:
            if _opening.key!=key:raise api.RequestError(409,'Another voice visit is connecting.',code='voice_busy')
            if _opening.draft!=draft or _opening.welcome!=welcome:
                raise api.RequestError(409,'The voice entry context changed. Start a new visit.')
            return _reply(_opening)
        with ingress._GUARD:
            if ingress._draining:
                raise api.RequestError(409,'The previous live call is closing.',code='voice_busy')
            if ingress._active is not None:
                if ingress._active.key==key:
                    active=ingress._active
                    sender=getattr(active,'sender',None)
                    if sender is not None:
                        try:sender.get_call()
                        except RuntimeError:return 202,{'state':'connecting'}
                    elif getattr(active,'call',None) is None:
                        return 202,{'state':'connecting'}
                    return 200,{'state':'connected'}
                raise api.RequestError(409,'Voice is busy.',code='voice_busy')
            saved=ingress._retained
            if saved is not None and saved['key']==key:return 200,{'state':'connected'}
            if saved is not None and saved['key'][0]!=owner:
                raise api.RequestError(409,'Another workshop owns the live call.',code='voice_busy')
        if not api.VOICE_LOCK.acquire(blocking=False):
            raise api.RequestError(409,'Voice is busy.',code='voice_busy')
        item=Opening(api,key,draft,welcome);_opening=item
        try:item.thread.start()
        except BaseException:
            _opening=None;raise
        finally:
            api.VOICE_LOCK.release()
        return 202,{'state':'connecting'}


def wait(key,api,cancelled):
    """Sender-worker wait for this visit's opening or disposal, never HTTP."""
    deadline=time.monotonic()+CONNECT_SECONDS+4
    while True:
        with _LOCK:
            admit(key,api)
            item=_closing or _opening
            event=item.closed if _closing else (item.done if item else None)
        if cancelled():
            discard(key)
            raise api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
        if item is None:return
        if time.monotonic()>=deadline:
            discard(key)
            raise api.RequestError(503,'The live call is still connecting. Retry voice mode.',code='voice_retry')
        if not event.wait(.05):continue
        with _LOCK:
            admit(key,api)
            if _closing:continue
            if _opening is None:return
            if _opening is not item:continue
            if item.cancelled.is_set():
                raise api.RequestError(409,'Voice was cancelled.',code='voice_cancelled')
            return


def adopt(key,history,context,draft,welcome,api):
    """Transfer exactly once on the sender worker, retaining the resource barrier."""
    global _opening
    import p4_voice_ingress as ingress
    with _LOCK:
        admit(key,api)
        if _closing:
            raise api.RequestError(409,'The previous live call is closing.',code='voice_busy')
        item=_opening
        if item is None:return None
        if not item.done.is_set() or item.claimed:
            raise api.RequestError(409,'The live call is still connecting.',code='voice_busy')
        item.claimed=True
        if item.timer:item.timer.cancel()
        call=item.call
        if call is None:
            _opening=None
            if not item.cleaned:ingress._cleanup_failed=True
            if ingress._cleanup_failed:
                raise api.RequestError(503,'The previous live call could not be closed.')
            return None
    reuse=(not item.cancelled.is_set() and not item.error and item.hard-time.monotonic()>81
           and item.fingerprint==_fingerprint(history,context,draft,welcome))
    if reuse:
        try:reuse=call.prepared(deadline=time.monotonic()+3,cancelled=item.cancelled.is_set)
        except BaseException:reuse=False
    with _LOCK:
        # End/expiry may have claimed cleanup while readiness was checked. Never
        # transfer or abort a call now owned by that closer.
        admit(key,api)
        if _opening is not item or item.call is not call:
            raise api.RequestError(409,'The prepared call is closing.',code='voice_busy')
        if reuse:
            _opening=None;item.call=None
            return call,item.hard
        if not _close_locked(item):
            raise api.RequestError(503,'The prepared call could not be closed.')
    item.closed.wait()
    if not item.cleaned or ingress._cleanup_failed:
        raise api.RequestError(503,'The prepared call could not be closed.')
    return None


def end(owner,project,visit):
    import p4_voice_ingress as ingress
    key=owner,project,visit
    with _LOCK:
        if not enabled() and _opening is None and not _closing:return True
        # Exact-visit tombstones block a late HTTP open after End.
        _cancelled_visit(key)
        if len(_ended)>=32 and key not in _ended:_ended.pop(next(iter(_ended)))
        _ended[key]=time.monotonic()+HARD_SECONDS
        if _closing:
            if _closing.key!=key:return True
            item=_closing
        else:
            item=_opening
            if item is None or item.key!=key:return not ingress._cleanup_failed
            if not _close_locked(item):return False
    if not item.closed.wait(.1):return False
    import p4_voice_ingress as ingress
    return item.cleaned and not ingress._cleanup_failed


def close_for_legacy(owner,asynchronous=False):
    """Cancel same-owner preparation before a noncached legacy turn.

    Async True acknowledges scheduled disposal, not native readiness. Native
    work must still pass idle()/admit(); local factual speech need not wait.
    """
    import p4_voice_ingress as ingress
    with _LOCK:
        if ingress._cleanup_failed:return False
        if _closing:
            return bool(asynchronous and _closing.key[0]==owner)
        item=_opening
        if item is None:return True
        if item.key[0]!=owner:return False
        was_done=item.done.is_set()
        if not _close_locked(item):return False
        if asynchronous:return True
        # Preserve the default nonwaiting refusal during active construction.
        if not was_done:return False
    item.closed.wait()
    return item.cleaned and not ingress._cleanup_failed
