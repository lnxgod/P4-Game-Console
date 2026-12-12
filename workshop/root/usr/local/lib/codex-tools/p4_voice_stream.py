"""Progressive replies on the existing authenticated Tab5 turn connection."""
from array import array
from contextlib import contextmanager
from contextvars import ContextVar
import base64
import hashlib
import json
import math
import queue
import struct
import sys
import threading

import p4_voice_timing as timing

MEDIA_TYPE = 'application/vnd.p4.voice-stream'
RATE = 16000
FRAME_BYTES = 8192
MAX_AUDIO = 24 * RATE * 2
_current = ContextVar('p4_voice_output', default=None)


def emit(data):
    output = _current.get()
    if output is not None and data:
        output.audio(data)


def negotiated():
    return _current.get() is not None


def started():
    output = _current.get()
    return output is not None and output.size > 0


def response_for(handler, result):
    """Representation-only opt-in; durable PCM/action receipts stay unchanged."""
    if handler.headers.get('X-P4-Text-Reply') == '1' and not started():
        import p4_cove_speech
        if p4_cove_speech.is_cue(result.get('audio') or ''):
            return dict(result, audio='', caption_only=True)
    return result


class Reply:
    """One writer per response. A lost client never interrupts the durable turn."""
    def __init__(self, handler):
        self.handler = handler
        self.pending = queue.Queue()
        self.size = 0
        self.digest = hashlib.sha256()
        self.thread = None

    def _write(self):
        h = self.handler
        h.close_connection = True
        try:
            h.connection.settimeout(12)
            h.send_response(200)
            h.send_header('Content-Type', MEDIA_TYPE)
            h.send_header('Cache-Control', 'no-store')
            h.send_header('X-Accel-Buffering', 'no')
            h.send_header('Connection', 'close')
            h.end_headers()
            while True:
                tag, data = self.pending.get()
                h.wfile.write(struct.pack('!cI', tag, len(data)) + data)
                h.wfile.flush()
                if tag != b'A':
                    return
        except OSError:
            return

    def audio(self, data):
        if not data or len(data) % 2 or self.size + len(data) > MAX_AUDIO:
            raise ValueError('Invalid voice output size.')
        self.size += len(data)
        self.digest.update(data)
        if self.thread is None:
            timing.mark('firstAudioEnqueuedAt')
            self.thread = threading.Thread(target=self._write, daemon=True)
            self.thread.start()
        for start in range(0,len(data),FRAME_BYTES):
            self.pending.put((b'A', data[start:start+FRAME_BYTES]))

    def _end(self, tag, body):
        data = json.dumps(body, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        if len(data) > 16384:
            tag = b'E'
            data = b'{"status":503,"error":"Reply metadata too large. Retry the saved turn."}'
        timing.mark('replyTerminalQueuedAt')
        self.pending.put((tag, data))
        self.thread.join()

    def fail(self, status, body):
        # Errors before any audio use the normal HTTP status and JSON.
        if not self.size:
            return self.handler.reply(status,body)
        self._end(b'E', dict(body,status=status))

    def finish(self, result):
        if result.get('caption_only') is True:
            if self.size or result.get('audio') != '':
                return self.fail(503,{'error':'A partial spoken reply cannot become caption-only. Retry the saved turn.'})
            return self.handler.reply(200,result)
        audio = base64.b64decode(result['audio'],validate=True)
        if not self.size and not audio:
            return self.fail(503,{'error':'Reply audio is missing. Retry the saved turn.'})
        if not self.size:
            self.audio(audio)  # Cached receipt, native or offline speech engine.
        digest = self.digest.hexdigest()
        if self.size != len(audio) or digest != hashlib.sha256(audio).hexdigest():
            return self.fail(503,{'error':'Reply audio changed. Retry the saved turn.'})
        info = {key:value for key,value in result.items() if key!='audio'}
        self._end(b'J',dict(info,audio_bytes=len(audio),audio_sha256=digest))


@contextmanager
def output_for(handler, enabled):
    reply = Reply(handler) if enabled else None
    handler.p4_voice_output = reply
    token = _current.set(reply)
    try:
        yield reply
    finally:
        _current.reset(token)


class Resampler:
    """Linear interpolation with the last input sample retained across SSE chunks."""
    def __init__(self, rate, width):
        self.rate = rate
        self.width = width
        self.input = array('h')
        self.rendered = bytearray()

    def append(self, raw, *, last=False):
        values = array('h' if self.width==2 else 'f')
        values.frombytes(raw)
        if sys.byteorder != 'little':
            values.byteswap()
        if self.width==4:
            if not all(math.isfinite(v) for v in values):
                raise ValueError('Non-finite audio samples.')
            values = array('h',(min(32767,max(-32768,round(v*32768))) for v in values))
        self.input.extend(values)
        count = len(self.input)
        end = count * RATE // self.rate
        if count and not last:
            end = min(end, (count-1)*RATE//self.rate+1)
        fresh = array('h')
        for i in range(len(self.rendered)//2,end):
            pos, frac = divmod(i*self.rate,RATE)
            a = self.input[pos]
            b = self.input[min(pos+1,count-1)]
            fresh.append(a+(b-a)*frac//RATE)
        if sys.byteorder!='little':
            fresh.byteswap()
        data = fresh.tobytes()
        self.rendered.extend(data)
        return data
