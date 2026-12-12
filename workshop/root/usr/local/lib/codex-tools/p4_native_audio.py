"""Relay one tablet utterance through the leased desktop's private PulseAudio server."""
from array import array
from collections import deque
from contextlib import ExitStack
import json
import os
import select
import subprocess
import sys
import tempfile
import time

import p4_native_runtime as runtime
import p4_voice_stream as stream
from p4_voice import MAX_INPUT_BYTES, MAX_REPLY_SECONDS, RATE, VoiceUnavailable


ERROR = 'The workshop could not verify its voice audio. Please retry.'
MIC_LEAD_SAMPLES = 450 * RATE // 1000
MIC_TARGET_PEAK = 10000
MAX_MIC_GAIN = 4
FORMAT = ['--raw', '--format=s16le', '--rate=16000', '--channels=1', '--latency-msec=40']


def microphone_input(pcm):
    """Give the connected native mic time to settle and raise quiet tablet speech."""
    samples = array('h')
    samples.frombytes(pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    peak = max(map(abs, samples), default=0)
    if 0 < peak < MIC_TARGET_PEAK:
        # Require 60 ms of changing signal. Leave a DC offset, silence and an
        # isolated handling click alone, even when their peak is substantial.
        frame_samples = RATE // 50
        active = 0
        lowest = None
        highest = 0
        for start in range(0, len(samples) - frame_samples + 1, frame_samples):
            frame = samples[start:start + frame_samples]
            centered_energy = frame_samples * sum(x*x for x in frame) - sum(frame)**2
            if centered_energy >= (160 * frame_samples)**2:
                active += 1
                lowest = centered_energy if lowest is None else min(lowest, centered_energy)
                highest = max(highest, centered_energy)
            # An unchanging fan or tone also has RMS energy. Raise only a
            # modulated signal; 1.2x amplitude gives a 1.44x energy ratio.
            if active >= 3 and highest * 100 >= lowest * 144:
                gain = min(MAX_MIC_GAIN, MIC_TARGET_PEAK / peak)
                amplified = array('h', (round(x * gain) for x in samples))
                if sys.byteorder != 'little':
                    amplified.byteswap()
                pcm = amplified.tobytes()
                break
    return bytes(MIC_LEAD_SAMPLES * 2) + pcm


def inventory(session, kind, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise VoiceUnavailable(ERROR)
    raw = subprocess.check_output(['pactl', '-f', 'json', 'list', kind], env=session.env,
                                  stderr=subprocess.DEVNULL, timeout=min(2, remaining))
    return json.loads(raw)


def _index(entries, name):
    ids = [int(entry['index']) for entry in entries if entry['name'] == name]
    if len(ids) != 1:
        raise VoiceUnavailable(ERROR)
    return ids[0]


def _remap_owner(sources, session, modules):
    # Some pactl versions omit module indices from their JSON output. Its
    # short listing and the source's published owner both carry that index.
    microphone = [source for source in sources if source['name'] == session.mic_source]
    if len(microphone) != 1 or not str(microphone[0].get('owner_module')).isdecimal():
        raise VoiceUnavailable(ERROR)
    owner = int(microphone[0]['owner_module'])
    for line in modules.splitlines():
        fields = line.split(None, 2)
        if len(fields) != 3 or fields[:2] != [str(owner), 'module-remap-source']:
            continue
        args = fields[2].split()
        if ('source_name=' + session.mic_source in args and
                'master=' + session.tx_sink + '.monitor' in args):
            return owner
    raise VoiceUnavailable(ERROR)


def _pid(stream):
    value = str(stream.get('properties', {}).get('application.process.id', ''))
    return int(value) if value.isdecimal() else None


def _owned(stream, session):
    props = stream.get('properties', {})
    pid = _pid(stream)
    return (pid is not None and props.get('application.process.binary') == 'ChatGPT'
            and runtime.owns_desktop_process(pid, session))


def routes(session, indexes, deadline, *, player=None, recorder=None):
    tx, rx, mic, tx_monitor, rx_monitor, remap = indexes
    playback, recording = [], []
    for stream in inventory(session, 'sink-inputs', deadline):
        sink = int(stream['sink'])
        if sink == rx:
            if not _owned(stream, session):
                raise VoiceUnavailable(ERROR)
            # Chromium can retain a dormant stream after hangup. parec monitors
            # only the selected running stream. If another stream uncorks, the
            # active set below becomes ambiguous and the in-flight turn aborts.
            if not stream.get('corked'):
                playback.append(int(stream['index']))
        elif not (sink == tx and player is not None and _pid(stream) == player):
            raise VoiceUnavailable(ERROR)
    for stream in inventory(session, 'source-outputs', deadline):
        source = int(stream['source'])
        if source == mic and _owned(stream, session) and not stream.get('corked'):
            recording.append(int(stream['index']))
        elif (source == tx_monitor and str(stream.get('owner_module')) == str(remap)
              and _pid(stream) is None):
            continue
        elif not (source == rx_monitor and recorder is not None and _pid(stream) == recorder):
            raise VoiceUnavailable(ERROR)
    if len(playback) > 1 or len(recording) > 1:
        raise VoiceUnavailable(ERROR)
    return (playback[0], recording[0]) if playback and recording else None


class Reply:
    """Keep a short lead-in, trim trailing quiet, and reject unbounded or silent output."""
    def __init__(self):
        self.lead = deque(maxlen=10)
        self.data = bytearray()
        self.last_voiced = self.voiced = self.emitted = 0

    def frame(self, block):
        samples = array('h')
        samples.frombytes(block)
        if sys.byteorder != 'little':
            samples.byteswap()
        loud = sum(x*x for x in samples) > len(samples) * 160**2
        if not self.data:
            if not loud:
                self.lead.append(block)
                return False
            self.data.extend(b''.join(self.lead))
        self.data.extend(block)
        if loud:
            self.voiced += len(block)
            self.last_voiced = len(self.data)
        if len(self.data) > (MAX_REPLY_SECONDS + 2) * RATE * 2:
            raise VoiceUnavailable('The voice reply is too long. Ask for a shorter answer.')
        return self.voiced >= RATE * 2 // 4 and len(self.data) - self.last_voiced >= RATE * 2 * 1.5

    def emit_verified(self, *, final=False):
        # Called only after exchange rechecks the pinned playback/microphone.
        # Quiet after the last voiced frame is provisional: a later word may
        # keep it, but the completed result trims it. Send only stable bytes.
        if not stream.negotiated() or self.voiced < RATE * 2 // 4:
            return
        end = len(self.result()) if final else self.last_voiced
        if end > MAX_REPLY_SECONDS * RATE * 2:
            raise VoiceUnavailable('The voice reply is too long. Ask for a shorter answer.')
        if end > self.emitted:
            stream.emit(bytes(self.data[self.emitted:end]))
            self.emitted = end

    def result(self):
        audio = self.data[:self.last_voiced + RATE * 2 // 5]
        if self.voiced < RATE * 2 // 4 or len(audio) > MAX_REPLY_SECONDS * RATE * 2:
            raise VoiceUnavailable(ERROR)
        return bytes(audio)


def _stop(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=1)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=2)


def exchange(session, pcm, *, deadline, before_audio=None):
    if not isinstance(pcm, bytes) or not (2 <= len(pcm) <= MAX_INPUT_BYTES) or len(pcm) % 2:
        raise ValueError('Invalid tablet microphone recording.')
    try:
        sinks = inventory(session, 'sinks', deadline)
        sources = inventory(session, 'sources', deadline)
        modules = subprocess.check_output(['pactl', 'list', 'short', 'modules'], env=session.env, text=True,
                                          stderr=subprocess.DEVNULL, timeout=max(.1, min(2, deadline-time.monotonic())))
        remap = _remap_owner(sources, session, modules)
        indexes = (_index(sinks, session.tx_sink), _index(sinks, session.rx_sink),
                   _index(sources, session.mic_source), _index(sources, session.tx_sink + '.monitor'),
                   _index(sources, session.rx_sink + '.monitor'), remap)
        startup = min(deadline, time.monotonic() + 7)
        binding = routes(session, indexes, startup)
        while binding is None and time.monotonic() < startup:
            time.sleep(.12)
            binding = routes(session, indexes, startup)
        if binding is None:
            raise VoiceUnavailable(ERROR)
        time.sleep(.22)
        if routes(session, indexes, deadline) != binding:
            raise VoiceUnavailable(ERROR)
        with ExitStack() as stack:
            # The player's input is finite; the virtual mic remains silent afterwards.
            source = stack.enter_context(tempfile.TemporaryFile())
            microphone = microphone_input(pcm)
            source.write(microphone)
            source.seek(0)
            captured = subprocess.Popen(['parec', *FORMAT, '--device=' + session.rx_sink + '.monitor',
                                         '--monitor-stream=' + str(binding[0])], env=session.env,
                                        stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stack.callback(captured.stdout.close)
            stack.callback(_stop, captured)
            # Commit the idempotency receipt before a byte can enter the microphone.
            if before_audio is not None:
                before_audio()
            player = subprocess.Popen(['paplay', *FORMAT, '--device=' + session.tx_sink], env=session.env,
                                      stdin=source, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            stack.callback(_stop, player)
            start = time.monotonic()
            accept_after = start + max(0, len(microphone) / (2 * RATE) - .15)
            finish = min(deadline, accept_after + 36)
            check_at = start
            reply, pending = Reply(), bytearray()
            while time.monotonic() < finish:
                now = time.monotonic()
                if captured.poll() is not None or player.poll() not in (None, 0):
                    raise VoiceUnavailable(ERROR)
                if now >= check_at:
                    if routes(session, indexes, finish, player=player.pid, recorder=captured.pid) != binding:
                        raise VoiceUnavailable(ERROR)
                    reply.emit_verified()
                    check_at = now + .75
                if not select.select([captured.stdout], [], [], min(.20, max(0, finish-now)))[0]:
                    continue
                block = os.read(captured.stdout.fileno(), 8192)
                if not block:
                    raise VoiceUnavailable(ERROR)
                if time.monotonic() < accept_after:
                    continue
                pending.extend(block)
                while len(pending) >= 640:
                    done = reply.frame(pending[:640])
                    del pending[:640]
                    if done:
                        if player.poll() != 0 or routes(session, indexes, finish, player=player.pid,
                                                        recorder=captured.pid) != binding:
                            raise VoiceUnavailable(ERROR)
                        reply.emit_verified(final=True)
                        return reply.result()
            raise VoiceUnavailable('The native voice reply timed out. Please try again.')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise VoiceUnavailable(ERROR) from error
