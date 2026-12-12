"""The optional browser transport may warm independently of native voice and games."""

import logging
import threading
import time

import p4_codex_realtime
import p4_live_voice
import p4_voice

RETRY_SECONDS = 12
_guard = threading.Lock()
_browser = None


class Browser:
    def __init__(self, probe, *, native_cli_finished=None):
        self.probe = probe
        self.native_cli_finished = native_cli_finished
        self.lock = threading.Lock()
        self.state = "warming"
        self.active = False
        self.next_attempt = 0.0

    def status(self, *, retry=False):
        with self.lock:
            if (
                retry
                and not self.active
                and self.state != "ready"
                and time.monotonic() >= self.next_attempt
            ):
                self.active = True
                self.state = "warming"
                worker = threading.Thread(
                    target=self._measure, name="p4-legacy-browser-ready", daemon=True
                )
                try:
                    worker.start()
                except RuntimeError:
                    self.active = False
                    self.state = "unavailable"
                    self.next_attempt = time.monotonic() + RETRY_SECONDS
            return self.state

    def _measure(self):
        result = {}
        try:
            if self.native_cli_finished is not None and not self.native_cli_finished.wait(28):
                # A stalled native initialization must not start a second cold process.
                # No browser was launched, so a later request can safely retry.
                result = {"available": False, "cleanup_verified": True}
                return
            result = self.probe() or {}
        except (OSError, RuntimeError, ValueError):
            pass
        finally:
            with self.lock:
                self.active = False
                self.state = (
                    "ready"
                    if result.get("available") and result.get("cleanup_verified")
                    else "unavailable"
                )
                # The previous local browser must actually exit before a retry is safe.
                self.next_attempt = (
                    time.monotonic() + RETRY_SECONDS if result.get("cleanup_verified") else float("inf")
                )
                logging.info("P4 legacy Cove transport %s.", self.state)


def verify():
    # Allow a cold local Chromium to warm first. Use the ordinary local SDP
    # deadline before telling an older console that it can start a visit.
    try:
        if p4_live_voice.ready() != "codex-realtime":
            return {"available": False, "cleanup_verified": True}
    except p4_voice.VoiceUnavailable:
        return {"available": False, "cleanup_verified": True}
    cold = p4_codex_realtime.peer_preflight(timeout=40, warmup=True)
    if not (cold.get("available") and cold.get("cleanup_verified")):
        return cold
    return p4_codex_realtime.peer_preflight()


def start(cli_finished):
    global _browser
    with _guard:
        if _browser is None:
            _browser = Browser(verify, native_cli_finished=cli_finished)
        browser = _browser
    browser.status(retry=True)


def status(*, retry=False):
    with _guard:
        browser = _browser
    return browser.status(retry=retry) if browser else None


def require(api):
    state = status(retry=True)
    if state == "warming":
        raise api.RequestError(503, "Voice is getting ready. Try again shortly.", code="voice_warming")
    if state == "unavailable":
        raise api.RequestError(
            503, "Voice is unavailable. You can still make or play a game.", code="voice_retry"
        )


def unavailable():
    with _guard:
        browser = _browser
    if browser:
        with browser.lock:
            if browser.state == "ready":
                browser.state = "unavailable"
                browser.next_attempt = time.monotonic() + RETRY_SECONDS
