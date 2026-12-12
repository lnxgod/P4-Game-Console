"""Bounded, pitch-preserving private microphone tempo; durable PCM stays original."""
from array import array
import ctypes
from functools import lru_cache
import math
import os
import struct
import sys

RATE = 16000
MIN_BYTES = 3 * RATE * 2
MAX_BYTES = 15 * RATE * 2
SONIC = '/usr/lib/x86_64-linux-gnu/libsonic.so.0'


@lru_cache(maxsize=1)
def _load_library():
    """The pinned Debian library is already part of the production speech stack."""
    library = ctypes.CDLL(SONIC)
    pointer, integer, number = ctypes.c_void_p, ctypes.c_int, ctypes.c_float
    samples = ctypes.POINTER(ctypes.c_int16)
    signatures = {
        'sonicCreateStream': ([integer, integer], pointer),
        'sonicDestroyStream': ([pointer], None),
        'sonicSetSpeed': ([pointer, number], None),
        'sonicSetPitch': ([pointer, number], None),
        'sonicSetRate': ([pointer, number], None),
        'sonicSetVolume': ([pointer, number], None),
        'sonicSetQuality': ([pointer, integer], None),
        'sonicWriteShortToStream': ([pointer, samples, integer], integer),
        'sonicFlushStream': ([pointer], integer),
        'sonicSamplesAvailable': ([pointer], integer),
        'sonicReadShortFromStream': ([pointer, samples, integer], integer),
    }
    for name, (arguments, result) in signatures.items():
        function = getattr(library, name)
        function.argtypes, function.restype = arguments, result
    return library


def _native_samples(pcm):
    samples = array('h')
    if samples.itemsize != 2:
        raise ValueError('Unsupported native sample size')
    samples.frombytes(pcm)
    if sys.byteorder != 'little':
        samples.byteswap()
    # A ctypes-owned buffer supplies native int16 alignment and remains alive
    # through the synchronous write. Input is always wire-format little endian.
    return (ctypes.c_int16 * len(samples)).from_buffer_copy(samples)


def _little_endian(samples):
    raw = bytes(samples)
    if sys.byteorder != 'little':
        words = array('h')
        words.frombytes(raw)
        words.byteswap()
        raw = words.tobytes()
    return raw


def _transform(pcm):
    """One fresh native stream, no subprocess, device, file or shared turn state.

    Work is bounded by at most 240,000 mono samples and one fixed 1.5x speed.
    The measured 6.2s fixture takes about 7ms on one production CPU. A short,
    zero-progress or implausibly sized read fails instead of looping in C.
    """
    if not isinstance(pcm, bytes) or not 2 <= len(pcm) <= MAX_BYTES or len(pcm) % 2:
        return None
    try:
        library = _load_library()
        stream = library.sonicCreateStream(RATE, 1)
        if not stream:
            return None
        try:
            library.sonicSetSpeed(stream, 1.5)
            library.sonicSetPitch(stream, 1.0)
            library.sonicSetRate(stream, 1.0)
            library.sonicSetVolume(stream, 1.0)
            library.sonicSetQuality(stream, 1)
            source = _native_samples(pcm)
            if library.sonicWriteShortToStream(stream, source, len(source)) != 1:
                return None
            if library.sonicFlushStream(stream) != 1:
                return None
            count = library.sonicSamplesAvailable(stream)
            expected = round(len(source) / 1.5)
            if not 0 < count <= len(source) or abs(count - expected) > RATE // 10:
                return None
            output = (ctypes.c_int16 * count)()
            if library.sonicReadShortFromStream(stream, output, count) != count:
                return None
            if library.sonicSamplesAvailable(stream) != 0:
                return None
            return _little_endian(output)
        finally:
            library.sonicDestroyStream(stream)
    except Exception:
        # Local allocation, loader, symbol or API failure cannot consume a turn.
        # The caller retains the exact original PCM and its immutable receipt.
        return None


def warmup():
    """Optional startup-only generated tone, using the same lightweight path."""
    if os.environ.get('P4_REALTIME_INPUT_TEMPO', '1').strip() != '1.5':
        return False
    samples = [round(2000 * math.sin(2 * math.pi * 440 * i / RATE))
               for i in range(RATE // 2)]
    return _transform(struct.pack('<' + 'h' * len(samples), *samples)) is not None


def compress(pcm):
    """Opt-in 1.5x; short/invalid/failed transformations keep exact original bytes."""
    if (os.environ.get('P4_REALTIME_INPUT_TEMPO', '1').strip() != '1.5' or
            not isinstance(pcm, bytes) or not MIN_BYTES <= len(pcm) <= MAX_BYTES or len(pcm) % 2):
        return pcm
    output = _transform(pcm)
    return pcm if output is None else output
