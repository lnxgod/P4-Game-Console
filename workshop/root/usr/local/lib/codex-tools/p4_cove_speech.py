"""Exact verified Cove system clips, with a non-voice caption-ready cue.

No model calls, voice conversion, generated project facts or dynamic-text cache.
Only approved fixed text can select a clip; unknown text stays visible verbatim.
"""
import base64
from functools import lru_cache
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import wave

VOICE = 'cove'
ROOT = Path('/usr/share/codex-desktop/p4-coach-cove')
MAX_AUDIO = 768000
# One reviewed brand-name spelling equivalence, for this exact fixed opening
# only. Preserve the independent recognizer's original text in the manifest.
_NEW_WELCOME = "Hi, I'm Codey! What do you want to do in your game? You could race, explore, or invent something new."
# A quiet, smoothly enveloped180ms tone signals that the exact caption is ready.
# It conveys no spoken content and does not claim that a game action succeeded.
_CUE_PCM = b''.join(struct.pack('<h', round(900 * min(1, i/320, (2879-i)/320) *
    math.sin(2*math.pi*660*i/16000))) for i in range(2880))
CUE_AUDIO = base64.b64encode(_CUE_PCM).decode('ascii')


def is_cue(audio):
    return isinstance(audio,str) and audio == CUE_AUDIO


def _words(text):
    if not isinstance(text,str):return []
    return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?",text.casefold().replace('’',"'"))


def _transcripts_match(text, native, independent):
    expected = _words(text)
    if _words(native) != expected:
        return False
    if _words(independent) == expected:
        return True
    # The alias never applies to a changed native transcript, another line or
    # another proper name; every other independently recognized word is exact.
    return (text == _NEW_WELCOME and native == text and
            _words(independent) == _words(_NEW_WELCOME.replace('Codey', 'Cody', 1)))


def _read(path,limit):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as source:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=limit:
            raise ValueError('Invalid fixed voice resource.')
        raw=source.read(limit+1)
        if len(raw)!=info.st_size:raise ValueError('Incomplete fixed voice resource.')
        return raw


@lru_cache(maxsize=1)
def _manifest():
    value=json.loads(_read(ROOT/'manifest.json',262144))
    if (not isinstance(value,dict) or value.get('version')!=1 or value.get('voice')!=VOICE or
            value.get('provider')!='codex-realtime' or not isinstance(value.get('clips'),dict)):
        raise ValueError('Unverified fixed voice manifest.')
    return value['clips']


@lru_cache(maxsize=64)
def _clip(filename,sha,pcm_sha):
    if re.fullmatch(r'[a-f0-9]{64}\.wav',filename) is None:
        raise ValueError('Invalid fixed voice filename.')
    raw=_read(ROOT/filename,MAX_AUDIO+65536)
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('Fixed voice file changed.')
    with wave.open(io.BytesIO(raw),'rb') as wav:
        if (wav.getnchannels(),wav.getsampwidth(),wav.getframerate(),wav.getcomptype())!=(1,2,16000,'NONE'):
            raise ValueError('Invalid fixed voice format.')
        pcm=wav.readframes(MAX_AUDIO//2+1)
        if len(pcm)!=wav.getnframes()*2 or not 0<len(pcm)<=MAX_AUDIO:
            raise ValueError('Invalid fixed voice duration.')
    if hashlib.sha256(pcm).hexdigest()!=pcm_sha:raise ValueError('Fixed voice PCM changed.')
    if max(abs(n[0]) for n in struct.iter_unpack('<h',pcm))<=64:
        raise ValueError('Fixed voice was silent.')
    return base64.b64encode(pcm).decode('ascii')


def render(text):
    """Return a verified exact fixed clip, otherwise a neutral caption-ready cue."""
    if not isinstance(text,str) or not text:return CUE_AUDIO
    try:
        key=hashlib.sha256(text.encode('utf-8')).hexdigest()
        item=_manifest().get(key)
        if (not isinstance(item,dict) or item.get('text')!=text or
                item.get('voice')!=VOICE or item.get('text_sha256')!=key or
                item.get('verified') is not True or
                not _transcripts_match(text, item.get('native_transcript',''),
                                       item.get('independent_asr',''))):
            return CUE_AUDIO
        return _clip(item['file'],item['sha256'],item['pcm_sha256'])
    except (OSError,ValueError,KeyError,TypeError,wave.Error,EOFError):
        return CUE_AUDIO
