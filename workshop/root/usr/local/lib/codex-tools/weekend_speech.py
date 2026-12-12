"""Transcribe one booth answer with the laptop's bundled, CPU-only Whisper."""
from array import array
from pathlib import Path
import subprocess
import sys
import wave


RUNTIME = Path(__file__).resolve().parent.parent / 'voice'
RATE = 16000


class VoiceUnavailable(RuntimeError):
    pass


class NoSpeech(VoiceUnavailable):
    pass


def transcribe(pcm, directory):
    samples = array('h')
    samples.frombytes(pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    if max(map(abs, samples), default=0) < 64:
        raise NoSpeech('Try the microphone again.')
    with wave.open(str(directory / 'answer.wav'), 'wb') as recording:
        recording.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        recording.writeframes(pcm)
    # Match the short-input greedy settings used by the native Workshop on the HP.
    context = min(1000, max(384, (len(samples) + 319) // 320 + 100))
    command = [str(RUNTIME / 'p4-whisper'), '-m', str(RUNTIME / 'base.en-q5_1.bin'),
               '-l', 'en', '-t', '2', '-ng', '-nt', '-np', '-bs', '1', '-bo', '1',
               '-ac', str(context), '-otxt', '-of', 'transcript', '-f', 'answer.wav']
    try:
        subprocess.run(command, cwd=directory, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=28, check=True)
        heard = ' '.join((directory / 'transcript.txt').read_text(encoding='utf-8').split())
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise VoiceUnavailable('The local speech helper could not read this turn.') from error
    if not any(c.isalnum() for c in heard) or (heard.startswith(('[', '(')) and heard.endswith((']', ')'))):
        raise NoSpeech('Try saying a few words.')
    return heard
