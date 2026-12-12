"""Opt-in, single-turn elapsed-time receipt. Never accepts speech or HTTP headers."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import json
import hashlib
import re
import os
from pathlib import Path
import tempfile
import time


_ACTIVE = ContextVar('p4_voice_timing', default=None)


def mark(name):
    record = _ACTIVE.get()
    if record is not None and not record.get('_closed'):
        record['milliseconds'].setdefault(name, round((time.monotonic() - record['_start']) * 1000))


@contextmanager
def stage(name, *, clock=None):
    record = _ACTIVE.get()
    if record is None:
        yield
        return
    clock = time.monotonic if clock is None else clock
    started = clock()
    try:
        yield
    finally:
        record['milliseconds'][name] = round((clock() - started) * 1000)


@contextmanager
def accumulated(name):
    """Fixed-name bounded numeric totals for repeated upload/peer stages."""
    record=_ACTIVE.get()
    if record is None:
        yield
        return
    started=time.monotonic()
    try:yield
    finally:
        elapsed=max(0,round((time.monotonic()-started)*1000))
        values=record['milliseconds']
        values[name+'Count']=values.get(name+'Count',0)+1
        values[name+'TotalMs']=values.get(name+'TotalMs',0)+elapsed
        values[name+'MaxMs']=max(values.get(name+'MaxMs',0),elapsed)


def audio_sizes(input_bytes, output_bytes):
    record = _ACTIVE.get()
    if record is None:
        return
    # The device protocol transports 16 kHz mono 16-bit PCM as base64.
    record.update(inputBytes=input_bytes, outputBytes=output_bytes,
                  inputSeconds=round(input_bytes / 32000, 3), outputSeconds=round(output_bytes / 32000, 3))


def input_size(byte_count):
    record=_ACTIVE.get()
    if record is not None and type(byte_count) is int and 0<=byte_count<=480000:
        record.update(inputBytes=byte_count,inputSeconds=round(byte_count/32000,3))


def upstream_audio(byte_count, transform_seconds):
    """Numeric private-RTP diagnostics; never accepts captions or request IDs."""
    record = _ACTIVE.get()
    if record is not None:
        record.update(upstreamMicBytes=byte_count,
                      upstreamMicSeconds=round(byte_count / 32000, 3),
                      upstreamTransformMs=round(transform_seconds * 1000, 3))


def _failure(error):
    """Fixed categories and code positions only, never exception messages."""
    result = {'category': 'other'}
    categories = {'RequestError':'request', 'VoiceUnavailable':'native_unavailable',
                  'RetryWithCoach':'native_retry', 'RetryLiveConnection':'connect_retry',
                  'TimeoutError':'timeout', 'BrokenPipeError':'disconnected',
                  'ConnectionResetError':'disconnected', 'NoSpeech':'no_speech'}
    allowed_codes = {'voice_retry','voice_busy','voice_cancelled','no_speech','brief_full'}
    allowed_modules = {'p4_codex_realtime_input','p4_codex_realtime','p4_voice_ingress',
                       'p4_voice_call_open','p4_live_voice','p4_device_api','p4_voice_stream'}
    chain=[];seen=set()
    while error is not None and id(error) not in seen and len(chain)<6:
        seen.add(id(error));entry={'category':categories.get(type(error).__name__,'other')}
        status=getattr(error,'status',None);code=getattr(error,'code',None)
        if type(status) is int and 400<=status<=599:entry['status']=status
        if isinstance(code,str) and code in allowed_codes:entry['code']=code
        trace=error.__traceback__
        while trace is not None:
            module=Path(trace.tb_frame.f_code.co_filename).stem
            if module in allowed_modules:entry['origin']={'module':module,'line':trace.tb_lineno}
            trace=trace.tb_next
        chain.append(entry)
        error=error.__cause__ or error.__context__
    if chain:result=chain[0];result['causes']=chain[1:]
    return result


def _request_key(request):
    if not isinstance(request,tuple) or len(request)!=3:return None
    project,turn,kind=request
    if (kind not in ('input','turn','retry') or
            any(not isinstance(value,str) or not re.fullmatch('[0-9a-f]{32}',value) for value in (project,turn))):
        return None
    return hashlib.sha256((project+':'+turn).encode()).hexdigest()[:24],kind


@contextmanager
def capture(directory, *, request=None, output=None):
    # The optional keyed archive is enabled only by the paired phone route.
    # Hashes correlate a known turn without retaining project IDs or speech.
    key = _request_key(request)
    marker = directory / 'voice-timing-once'
    marked=False
    try:
        marker.unlink();marked=True
    except OSError:
        pass
    if not marked and key is None:
        yield
        return
    started = time.monotonic()
    record = {'_start': started, 'ingressUtc': datetime.now(timezone.utc).isoformat(), 'milliseconds': {}, 'completed': False}
    if key:record.update(requestKey=key[0],requestKind=key[1])
    token = _ACTIVE.set(record)
    try:
        yield
        record['completed'] = True
    except BaseException as error:
        record['failure']=_failure(error)
        raise
    finally:
        _ACTIVE.reset(token)
        # Resource workers inherit this context and may finish teardown later.
        # Freeze a snapshot without removing their clock or mutating the receipt.
        record['_closed']=True
        record={k:v for k,v in record.items() if not k.startswith('_')}
        record['milliseconds']=dict(record['milliseconds'])
        size=getattr(output,'size',None)
        if type(size) is int and 0<=size<=768000:record['streamedOutputBytes']=size
        record['milliseconds']['total'] = round((time.monotonic() - started) * 1000)
        # Failures and retries have separate bounded receipts. Optional writes
        # cannot change a voice result or its durable exactly-once records.
        paths=[directory/'voice-timing-last.json']
        if key:paths.append(directory/('voice-timing-turn-'+key[0]+'-'+key[1]+'-'+str(time.time_ns())+'.json'))
        for target in paths:
            temp=None
            try:
                with tempfile.NamedTemporaryFile(mode='w', dir=directory, prefix='.voice-timing-', delete=False) as receipt:
                    temp=Path(receipt.name);json.dump(record,receipt)
                os.replace(temp,target)
            except OSError:
                if temp is not None:
                    try:temp.unlink(missing_ok=True)
                    except OSError:pass
        if key:
            try:
                retained=sorted(directory.glob('voice-timing-turn-*.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
                for old in retained[64:]:old.unlink(missing_ok=True)
            except OSError:pass
