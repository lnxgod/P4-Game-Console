"""Bounded, read-only native protocol observation for the opt-in workshop cover.

Stores booleans/request IDs in memory only. Never logs contents, answers requests,
alters permissions, injects commands, or changes forwarded app-server bytes.
"""
import os
from pathlib import Path
import time

SIGN_IN_REQUIRED = Path('/config/.local/state/codex-desktop/provider-sign-in-required')
OPEN_RECEIPT_SECONDS = 90


def provider_rejected(error):
    if not isinstance(error, dict):
        return False
    info = error.get('codexErrorInfo')
    if info == 'unauthorized':
        return True
    if not isinstance(info, dict) or len(info) != 1:
        return False
    kind, detail = next(iter(info.items()))
    return (kind in ('httpConnectionFailed', 'responseStreamConnectionFailed',
                     'responseStreamDisconnected', 'responseTooManyFailedAttempts')
            and isinstance(detail, dict) and detail.get('httpStatusCode') == 401)


def observe_native_sign_in(method, params):
    """Remember only a terminal, typed provider rejection. Never retain error text."""
    if method not in ('error', 'turn/completed', 'account/login/completed'):
        return False
    turn = params.get('turn') or {}
    failed = (method == 'error' and params.get('willRetry') is False and provider_rejected(params.get('error'))
              or method == 'turn/completed' and turn.get('status') == 'failed' and provider_rejected(turn.get('error')))
    try:
        if failed:
            SIGN_IN_REQUIRED.touch(mode=0o600)
            return True
        if method == 'account/login/completed' and params.get('success') is True:
            SIGN_IN_REQUIRED.unlink(missing_ok=True)
        elif (method == 'turn/completed' and turn.get('status') == 'completed'
              and type(turn.get('startedAt')) in (int, float)
              and any(isinstance(item, dict) and item.get('type') == 'agentMessage'
                      for item in (turn.get('items') or []))):
            # A worker that was already in flight at rejection cannot prove recovery.
            if turn['startedAt'] > SIGN_IN_REQUIRED.stat().st_mtime:
                SIGN_IN_REQUIRED.unlink(missing_ok=True)
    except OSError:
        pass  # Preserve ordinary error/approval handling if profile storage is unavailable.
    return False


def request_key(value):
    return type(value).__name__ + ':' + str(value)


class Activity:
    def __init__(self):
        self.threads={}
        self.opened_thread=None
        self.opened_until=0.0
        self.expected_thread=None
        self.expected_until=0.0
        self.calls={}
        self.questions={}
        self.voice_errors=set()
        self.global_attention=False
        self.native = os.environ.get('CODEX_NATIVE') == 'true'

    def expect_open(self, thread):
        """Begin a fresh observation for the selected game. None resets the observer."""
        self.expected_thread = thread
        self.expected_until = time.monotonic() + OPEN_RECEIPT_SECONDS if thread else 0.0
        self.opened_thread = None
        self.opened_until = 0.0

    def downstream(self,message):
        identity=message.get('id')
        if 'method' not in message and identity is not None:
            self.questions.pop(request_key(identity),None)
        method=message.get('method','')
        params=message.get('params') or {}
        if method == 'initialize':
            self.expect_open(None)
        # Electron can fetch a former conversation's history after opening the
        # selected game. Only a matching fresh history request grants its receipt.
        thread = params.get('threadId')
        if method == 'thread/turns/list' and isinstance(thread, str):
            now = time.monotonic()
            if self.expected_thread is None or (thread == self.expected_thread and now < self.expected_until):
                self.opened_thread = thread
                self.opened_until = self.expected_until if self.expected_thread else now + OPEN_RECEIPT_SECONDS
        if method in ('thread/read','thread/resume','thread/start') and identity is not None:
            if len(self.calls)>=64: self.calls.clear()
            self.calls[str(identity)]=params.get('threadId')
    def status(self,thread,status,*,read=False):
        if not isinstance(thread,str) or not isinstance(status,dict): return
        if len(self.threads)>=64 and thread not in self.threads: self.threads.clear()
        kind=status.get('type')
        if kind not in ('idle','active','notLoaded','systemError'): return
        flags=status.get('activeFlags') or []
        self.threads[thread]={'seen':kind!='notLoaded','busy':kind=='active','attention':kind=='systemError' or bool(flags),
                              'attentionFlags':list(flags)[:16] if isinstance(flags,list) else ['unknown'],
                              'systemError':kind=='systemError',
                              'savedIdle':read and kind=='notLoaded'}
    def upstream(self,message):
        params=message.get('params') or {};method=message.get('method','');identity=message.get('id')
        auth_error = self.native and observe_native_sign_in(method, params)
        if identity is not None and 'method' not in message and str(identity) in self.calls:
            thread=self.calls.pop(str(identity))
            result=message.get('result') or {}
            data=result.get('thread') or {}
            self.status(data.get('id',thread),data.get('status'),read=True)
        if method=='thread/started':
            data=params.get('thread') or {};self.status(data.get('id'),data.get('status'))
        elif method=='thread/status/changed': self.status(params.get('threadId'),params.get('status'))
        elif method=='turn/started': self.status(params.get('threadId'),{'type':'active','activeFlags':[]})
        elif method=='turn/completed':
            failed=(params.get('turn') or {}).get('status') in ('failed','interrupted')
            self.status(params.get('threadId'),{'type':'systemError' if failed and not auth_error else 'idle'})
        elif method=='thread/realtime/error':
            thread=params.get('threadId')
            if thread:
                if len(self.voice_errors)<64:self.voice_errors.add(thread)
                else:self.global_attention=True
            else:self.global_attention=True
        elif method=='thread/realtime/started':
            self.voice_errors.discard(params.get('threadId'))
        elif method=='error':
            thread=params.get('threadId')
            if thread: self.status(thread,{'type':'idle' if auth_error else 'systemError'})
            else: self.global_attention=True
        elif method in ('thread/closed','thread/deleted'):
            thread = params.get('threadId')
            self.threads.pop(thread,None)
            self.voice_errors.discard(thread)
            if thread is not None and thread in (self.expected_thread, self.opened_thread):
                self.expect_open(None)
        elif method == 'serverRequest/resolved':
            key = request_key(params.get('requestId'))
            if self.questions.get(key) == params.get('threadId'):
                self.questions.pop(key, None)
        # Native human questions/approvals must never be hidden. Unknown requests
        # also fail open; the known service-only methods below are handled by Codex.
        automatic={'item/tool/call','account/chatgptAuthTokens/refresh','attestation/generate','currentTime/read'}
        if method and identity is not None and method not in automatic:
            if len(self.questions)>=64: self.global_attention=True
            else: self.questions[request_key(identity)]=params.get('threadId')
    def snapshot(self,thread):
        state=self.threads.get(thread,{})
        native_blocking=bool(self.questions) or self.global_attention or any(s.get('attention',False) for s in self.threads.values())
        blocking=native_blocking or bool(self.voice_errors)
        desktop_busy=any(s.get('busy',False) for s in self.threads.values())
        seen=state.get('seen',False)
        result={'available':seen,'busy':state.get('busy',False),'desktopBusy':desktop_busy,
                'requiresAttention':not seen or blocking,'blockingAttention':blocking,
                'idleDesktop':not seen and not desktop_busy and not blocking}
        if state.get('savedIdle'):
            result['savedThreadIdle']=True
            if self.opened_thread==thread and time.monotonic() < self.opened_until:
                result['openedSavedThread']=True
        # A failed call may be retried; it must not erase a worker error, build
        # or approval, nor permanently disable the button that reconnects it.
        if seen and self.voice_errors=={thread} and not native_blocking and not desktop_busy:
            result['voiceRecoveryAvailable']=True
        return result


def can_prepare(state):
    if state.get('openedSavedThread') and state.get('savedThreadIdle') and state.get('idleDesktop'):
        return not state.get('blockingAttention') and not state.get('busy') and not state.get('desktopBusy')
    if not state.get('available') or state.get('busy') or state.get('desktopBusy'):
        return False
    return (not state.get('requiresAttention') and not state.get('blockingAttention')
            or state.get('voiceRecoveryAvailable') is True)
