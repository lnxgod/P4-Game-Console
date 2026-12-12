"""Private, preloaded Whisper worker for Tab5 microphone audio."""
import http.client
import io
import json
import secrets
from urllib.parse import urlsplit
import wave


class Unavailable(Exception):
    """The stateless local decoder can be retried using the installed CLI."""


def transcribe(url, pcm, rate):
    try:
        target = urlsplit(url)
        host = target.hostname
        port = target.port or 80
    except ValueError as error:
        raise Unavailable('Invalid local speech worker URL.') from error
    # This worker is a private container alias. Never follow redirects or send
    # recordings to an arbitrary Internet host supplied in a misconfigured URL.
    if (target.scheme != 'http' or host not in ('tab5-asr', 'localhost', '127.0.0.1', '::1')
            or target.username is not None or target.password is not None
            or target.path not in ('', '/') or target.query or target.fragment):
        raise Unavailable('Invalid local speech worker URL.')

    buffer = io.BytesIO()
    with wave.open(buffer, 'wb') as wav:
        wav.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        wav.writeframes(pcm)
    boundary = 'p4-' + secrets.token_hex(16)
    form = (f'--{boundary}\r\nContent-Disposition: form-data; name="language"\r\n\r\nen\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="turn.wav"\r\n'
            'Content-Type: audio/wav\r\n\r\n').encode() + buffer.getvalue() + f'\r\n--{boundary}--\r\n'.encode()
    # Longer utterances get more decoding time. A wedged process should not
    # hold up a short spoken turn when the same weights are available locally.
    timeout = min(6.0, 2.0 + len(pcm) / (2 * rate) * 0.25)
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request('POST', '/inference', form, {'Content-Type': 'multipart/form-data; boundary=' + boundary})
        response = conn.getresponse()
        if response.status != 200:
            raise Unavailable('Local speech worker did not accept the turn.')
        raw = response.read(16385)
        if len(raw) > 16384:
            raise Unavailable('Invalid local speech worker response.')
        reply = json.loads(raw)
        if not isinstance(reply, dict) or not isinstance(reply.get('text'), str):
            raise Unavailable('Invalid local speech worker response.')
        return reply['text']
    except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
        raise Unavailable('Local speech worker is temporarily unavailable.') from error
    finally:
        conn.close()
