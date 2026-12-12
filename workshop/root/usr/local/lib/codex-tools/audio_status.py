"""A user-requested, bounded signal check; raw audio never leaves this process."""
import array
import math
import os
import select
import subprocess
import sys
import threading
import time

LOCK = threading.Lock()
SOURCE = 'SelkiesVirtualMic'


def signal(data):
    samples = array.array('h', data[:len(data) // 2 * 2])
    if sys.byteorder != 'little':
        samples.byteswap()
    rms = math.sqrt(sum(v * v for v in samples) / len(samples)) if samples else 0
    return {'samples': len(samples), 'levelDb': round(20 * math.log10(max(rms, 0.032768) / 32768), 1),
            'signalDetected': rms >= 32}


def check():
    if not LOCK.acquire(blocking=False):
        raise ValueError('A microphone check is already running.')
    try:
        # Explicit source prevents accidentally measuring desktop playback.
        process = subprocess.Popen(['parec', '--device=' + SOURCE, '--format=s16le', '--rate=16000', '--channels=1'],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        data = bytearray()
        try:
            deadline = time.monotonic() + 2
            while len(data) < 16000 and time.monotonic() < deadline:
                if select.select([process.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                    chunk = os.read(process.stdout.fileno(), min(4096, 16000 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
        finally:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=1)
            process.stdout.close()
        result = signal(data)
        if result['samples'] == 0:
            raise ValueError('The desktop microphone is unavailable. Reconnect Mic and try again.')
        return result
    finally:
        LOCK.release()
