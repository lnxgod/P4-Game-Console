"""Short, turn-based Workshop speech using the laptop's Pulse devices and local English ASR."""
from array import array
from collections import deque
import io
import math
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import threading
import time
import wave

WHISPER = '/usr/local/bin/p4-whisper'
MODEL = '/usr/share/codex-desktop/p4-voice/base.en-q5_1.bin'
RATE = 16000
FRAME_BYTES = 640  # 20 ms of mono 16-bit PCM
DEVICE_LOCK = threading.Lock()


class AudioError(ValueError):
    pass


class NoSpeech(AudioError):
    pass


class Cancelled(AudioError):
    pass


def _check(stop):
    if (stop() if callable(stop) else stop.is_set()):
        raise Cancelled('Voice is paused.')


def _close(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=0.4)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
    for stream in (process.stdin, process.stdout):
        if stream is not None:
            stream.close()


def _start(command, **kwargs):
    try:
        return subprocess.Popen(command, stderr=subprocess.DEVNULL, **kwargs)
    except OSError as error:
        raise AudioError('The laptop audio tools could not start. Ask your instructor for help.') from error


def _pipe(command, data, stop, timeout, error):
    _check(stop)
    process = _start(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    # A single communicate call owns the pipes. Restarting communicate() after
    # a short timeout can strand its partially written stdin on some Python versions.
    done = threading.Event()
    result = []
    def transfer():
        try:
            result.append(process.communicate(data)[0])
        except (OSError, ValueError):
            pass
        finally:
            done.set()
    worker = threading.Thread(target=transfer, daemon=True)
    worker.start()
    deadline = time.monotonic() + timeout
    try:
        while not done.wait(.1):
            _check(stop)
            if time.monotonic() >= deadline:
                raise AudioError(error)
        _check(stop)
        if process.returncode or not result:
            raise AudioError(error)
        return result[0]
    finally:
        if not done.is_set() and process.poll() is None:
            process.kill()
        worker.join()
        _close(process)


def _capture(source, stop):
    _check(stop)
    process = _start(['/usr/bin/parec', '--raw', '--format=s16le', '--rate=16000',
                      '--channels=1', '--latency-msec=50', '--device='+source,
                      '--client-name=Game Workshop', '--stream-name=Game helper microphone'],
                     stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, bufsize=0)
    # Keep the start of a quiet word when the second frame crosses the voice threshold.
    lead = deque(maxlen=15)
    samples, buffer = bytearray(), bytearray()
    started = False
    voiced = consecutive = quiet = 0
    noise = 35
    deadline = time.monotonic() + 9
    try:
        with selectors.DefaultSelector() as reader:
            reader.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                _check(stop)
                if not reader.select(.1):
                    continue
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    raise AudioError('I could not hear the microphone. Check the laptop mic and try again.')
                buffer.extend(chunk)
                while len(buffer) >= FRAME_BYTES:
                    frame = bytes(buffer[:FRAME_BYTES])
                    del buffer[:FRAME_BYTES]
                    pcm = array('h', frame)
                    if sys.byteorder != 'little':
                        pcm.byteswap()
                    rms = math.sqrt(sum(x*x for x in pcm) / len(pcm))
                    talking = rms >= max(115, noise * 2.8)
                    if not started:
                        lead.append(frame)
                        if not talking:
                            noise = .95 * noise + .05 * min(rms, 240)
                        consecutive = consecutive + 1 if talking else 0
                        if consecutive < 3:
                            continue
                        started = True
                        samples.extend(b''.join(lead))
                        voiced = consecutive
                        deadline = time.monotonic() + 15
                    else:
                        samples.extend(frame)
                        voiced += int(talking)
                    quiet = 0 if talking else quiet + 1
                    if voiced >= 7 and quiet >= 38:
                        return bytes(samples[:-25*FRAME_BYTES])
                    if len(samples) >= 15 * RATE * 2:
                        break
                if len(samples) >= 15 * RATE * 2:
                    break
        if voiced >= 7:
            return bytes(samples)
        raise NoSpeech('I did not hear words. Check the microphone, then try again.')
    finally:
        _close(process)


def _pulse_control(arguments, problem):
    try:
        result = subprocess.run(['/usr/bin/pactl', *arguments], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
                                timeout=2, env={**os.environ, 'LC_ALL':'C'})
        return result.stdout.decode().strip()
    except (OSError, UnicodeError, subprocess.SubprocessError) as error:
        raise AudioError(problem) from error


def _hear_answer(stop):
    _check(stop)
    problem = 'Check the laptop microphone, then try again.'
    source = _pulse_control(['get-default-source'], problem)
    if not source or source.startswith('-') or len(source) > 512:
        raise AudioError('Plug in a microphone or type your answer.')
    if source.endswith('.monitor') or source == 'auto_null':
        # A sink monitor records the computer speaker, including our own reply.
        # A USB headset can be plugged in while the dialog is already open.
        sources = _pulse_control(['list', 'short', 'sources'], problem)
        names = [fields[1] for line in sources.splitlines()
                 if len(fields := line.split()) >= 2 and not fields[1].endswith('.monitor')
                 and fields[1] != 'auto_null' and not fields[1].startswith('-')]
        if not names:
            raise AudioError('Plug in a USB microphone or headset, or type your answer.')
        source = names[0]
    mute = _pulse_control(['get-source-mute', source], problem)
    if mute not in ('Mute: yes', 'Mute: no'):
        raise AudioError('Check the laptop microphone, then try again.')
    try:
        if mute == 'Mute: yes':
            _check(stop)
            _pulse_control(['set-source-mute', source, '0'], problem)
        return _capture(source, stop)
    finally:
        # Return only this recording device to its previous muted state. If
        # the user supplied an already-live source, a later Mute click wins.
        if mute == 'Mute: yes':
            _pulse_control(['set-source-mute', source, '1'], problem)


def listen_once(stop):
    """Capture one answer after an explicit launch. Return its words or raise AudioError."""
    _check(stop)
    if not DEVICE_LOCK.acquire(blocking=False):
        raise AudioError('Your helper is finishing its turn.')
    try:
        if not Path(WHISPER).is_file() or not Path(MODEL).is_file():
            raise AudioError('Ask your instructor to check the offline voice tools.')
        pcm = _hear_answer(stop)
        audio = io.BytesIO()
        with wave.open(audio, 'wb') as out:
            out.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
            out.writeframes(pcm)
        # Encoder steps span 20 ms. Leave two seconds of padding and keep
        # inference at two threads on the Chromebook while its desktop is open.
        context = max(384, min(1000, math.ceil(len(pcm) / (RATE*2) * 50) + 100))
        raw = _pipe([WHISPER, '-m', MODEL, '-l', 'en', '-t', '2', '-ng', '-nt', '-np',
                     '-bs', '1', '-bo', '1', '-ac', str(context), '-otxt', '-of', '-', '-f', '-'],
                    audio.getvalue(), stop, 120, 'I could not understand that answer. Try saying it again.')
        text = ' '.join(raw.decode(errors='replace').split())
        if len(text) > 800 or not any(c.isalnum() for c in text) or text.startswith(('[', '(')) and text.endswith((']', ')')):
            raise NoSpeech('I did not catch the words. Try saying that again.')
        return text
    finally:
        DEVICE_LOCK.release()


def speak(text, stop):
    """Read one reply through the selected speaker. Return once playback has drained."""
    _check(stop)
    if not isinstance(text, str) or not text.strip() or len(text.encode('utf-8')) > 2200:
        raise AudioError('This reply is too long to read aloud.')
    if not DEVICE_LOCK.acquire(blocking=False):
        raise AudioError('Your helper is finishing its turn.')
    try:
        problem = 'Check the laptop speaker or type your answer.'
        sink = _pulse_control(['get-default-sink'], problem)
        if not sink or sink.startswith('-') or len(sink) > 512:
            raise AudioError(problem)
        if sink == 'auto_null':
            raise AudioError('Plug in a USB headset to hear your helper, or type your answer.')
        if _pulse_control(['get-sink-mute', sink], problem) != 'Mute: no':
            raise AudioError('Your speaker is muted. Turn sound on or type your answer.')
        levels = re.findall(r'(\d+)%', _pulse_control(['get-sink-volume', sink], problem))
        if levels and not any(int(level) for level in levels):
            raise AudioError('Turn the volume up to hear your helper, or type your answer.')
        wav = _pipe(['/usr/bin/espeak-ng', '--stdout', '--stdin', '-v', 'en-us', '-s', '165', '-a', '100'],
                    text.encode('utf-8'), stop, 8, 'The laptop could not read this reply.')
        try:
            with wave.open(io.BytesIO(wav)) as sound:
                rate = sound.getframerate()
                if sound.getnchannels() != 1 or sound.getsampwidth() != 2 or not 8000 <= rate <= 48000:
                    raise AudioError('The speaker received an unfamiliar audio format.')
                pcm = sound.readframes(rate * 70 + 1)
        except (wave.Error, EOFError) as error:
            raise AudioError('The laptop could not prepare this reply for the speaker.') from error
        if not pcm or len(pcm) > rate * 2 * 70:
            raise AudioError('This reply is too long to read aloud.')
        _pipe(['/usr/bin/pacat', '--playback', '--raw', '--format=s16le', '--channels=1',
               '--rate='+str(rate), '--device='+sink, '--latency-msec=50',
               '--client-name=Game Workshop', '--stream-name=Game helper voice'],
              pcm, stop, len(pcm) / (rate*2) + 8, 'Check the laptop speaker and try again.')
    finally:
        DEVICE_LOCK.release()
