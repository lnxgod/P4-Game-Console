"""Keep microphone forwarding responsive after capture/scheduling stalls."""
import os


def _milliseconds(name, default, lower, upper):
    try:
        value = int(os.environ.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(lower, min(upper, value))


def tune_microphone(settings):
    """Bound decoded S16 PCM, not compressed Opus packet bytes.

    pcmflux 2.1.0 otherwise retains up to two seconds of old microphone audio.
    The library drops oldest packets when this queue fills. A bounded queue
    favors current speech over replaying a stall; it never changes mic consent.
    """
    latency = _milliseconds('CODEX_MIC_LATENCY_MS', 20, 10, 100)
    queue = max(2 * latency, _milliseconds('CODEX_MIC_MAX_QUEUE_MS', 120, 80, 2000))
    settings.latency_ms = latency
    settings.max_buffer_bytes = settings.sample_rate * settings.channels * 2 * queue // 1000
