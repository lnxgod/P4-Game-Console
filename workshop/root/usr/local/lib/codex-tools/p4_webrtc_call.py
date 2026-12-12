"""Signalling only for a paired console's direct, full-duplex Cove media."""

import asyncio
import re
import sqlite3
import time
from pathlib import Path

import p4_codex_realtime as rtc
import p4_realtime_memory as memory
from p4_codex_realtime_input import _InputRPC, _existing_game_rule


def sdp_sections(sdp):
    return re.findall(r"^m=([^\r\n]+)", sdp, flags=re.MULTILINE)


def validate_offer(sdp):
    if (
        not isinstance(sdp, str)
        or not 1 <= len(sdp) <= 65536
        or not sdp.startswith("v=0")
        or any(ord(c) < 32 and c not in "\r\n\t" for c in sdp)
        or not sdp.isascii()
    ):
        raise ValueError("Invalid voice offer.")
    media = sdp_sections(sdp)
    if (
        len(media) != 2
        or sum(bool(re.fullmatch(r"audio [1-9]\d* UDP/TLS/RTP/SAVPF? [0-9 ]+", line)) for line in media)
        != 1
        or sum(
            bool(
                re.fullmatch(r"application [1-9]\d* (?:UDP/)?DTLS/SCTP (?:webrtc-datachannel|\d+)", line)
            )
            for line in media
        )
        != 1
        or "a=fingerprint:" not in sdp
        or "a=ice-ufrag:" not in sdp
        or "a=ice-pwd:" not in sdp
    ):
        raise ValueError("Voice needs one secure audio stream and one data channel.")
    return sdp


def available():
    return Path(rtc.CLI).is_file() and Path("/config/.codex/auth.json").is_file()


class Call(rtc.Session):
    def __init__(
        self, project, visit, history, context, draft, offer, *, deadline, cancelled, on_transcript=None
    ):
        self._configure(history, context, draft, offer, on_transcript)
        try:
            super().__init__(
                project, visit, history, context, draft, deadline=deadline, cancelled=cancelled
            )
        except Exception as error:
            if getattr(error, "cleanup_verified", True) is False:
                error.direct_call = self
            raise

    def _configure(self, history, context, draft, offer, on_transcript):
        self.offer = validate_offer(offer)
        self.answer = None
        self.event_names = set()
        self.on_transcript = on_transcript
        self.evidence_valid = True
        self._upstream_ended = False
        self._transcripts = None
        self._recorder = None
        self._saved_design = memory.initial_item(history, context, draft)
        self._edit_rule = _existing_game_rule(context) + (
            " The player can tap Make Game when ready. Only the console can report whether a build, "
            "installation, or update actually happened. Do not claim those operations succeeded in this call."
        )
        if self._saved_design:
            self._edit_rule += " " + memory.RULE
        self._event_reader = None

    @property
    def upstream_closed(self):
        return self._upstream_ended or bool(self._cli and self._cli.failed)

    def _ready(self):
        return available()

    async def _open_peer(self, env):
        return self.offer

    async def _open_cli(self, seed, env):
        await super()._open_cli(seed, env)
        self._cli = _InputRPC(self._cli, self._edit_rule, saved_design=self._saved_design)

    async def _accept_answer(self, answer):
        self.answer = answer
        self._transcripts = asyncio.Queue(maxsize=64)
        self._recorder = asyncio.create_task(self._save_evidence())
        self._event_reader = asyncio.create_task(self._drain())

    async def _drain(self):
        while not self._cli.failed:
            message = await self._cli.events.get()
            method = message.get("method")
            if isinstance(method, str):
                if len(self.event_names) < 64:
                    self.event_names.add(method)
                if (
                    method == "thread/realtime/transcript/done"
                    and self.on_transcript
                    and self.evidence_valid
                ):
                    params = message.get("params") or {}
                    if params.get("threadId") == self._thread_id:
                        try:
                            self._transcripts.put_nowait((params.get("role"), params.get("text")))
                        except asyncio.QueueFull:
                            self.evidence_valid = False
                if method in ("thread/realtime/closed", "thread/realtime/error"):
                    self._upstream_ended = True
                    break

    async def _save_evidence(self):
        # Only final words enter the queue. Native audio and CLI events continue
        # while a filesystem transaction waits for another writer.
        while True:
            role, words = await self._transcripts.get()
            try:
                for attempt in range(3):
                    try:
                        await asyncio.to_thread(self.on_transcript, role, words)
                        break
                    except (sqlite3.Error, OSError):
                        if attempt == 2:
                            # A missing ordinal makes subsequent commands ambiguous.
                            self.evidence_valid = False
                            return
                        await asyncio.sleep(0.05 * (attempt + 1))
            finally:
                self._transcripts.task_done()

    async def _close(self):
        if self._event_reader:
            self._event_reader.cancel()
            await asyncio.gather(self._event_reader, return_exceptions=True)
        if self._recorder:
            if self.evidence_valid:
                try:
                    await asyncio.wait_for(self._transcripts.join(), 1.2)
                except asyncio.TimeoutError:
                    pass
            self._recorder.cancel()
            await asyncio.gather(self._recorder, return_exceptions=True)
        return await super()._close()


class Standby(Call):
    """One empty CLI on its own I/O loop. Never recycle a used interview."""

    def __init__(self, cancelled, requested=lambda: False):
        self._event_reader = self._recorder = None
        self._init_runtime(cancelled)
        try:
            self._run(self._prime(requested), time.monotonic() + 20, cancelled)
        except BaseException:
            self.close()
            raise

    async def _prime(self, requested):
        # The first ephemeral thread loads the CLI's local services. No peer,
        # realtime/start, turn, project data or microphone exists at this point.
        await self._initialize_cli(self._environment(ram=True), timeout=18)
        # If a real offer arrived while the binary was loading, give that
        # interview the first thread directly. Keep the same process and loop.
        if not requested():
            await self._start_thread("Wait for a game design interview.")
            self._thread_id = None

    def activate(
        self, project, visit, history, context, draft, offer, *, deadline, cancelled, on_transcript=None
    ):
        self._cancelled = cancelled
        self._connecting = False
        try:
            self._configure(history, context, draft, offer, on_transcript)
            seed = rtc.instructions(project, history, context, draft)
            self._run(self._join(seed), deadline, cancelled)
            return self
        except BaseException as error:
            clean = self.close()
            if not clean:
                error.direct_call = self
            # A dead spare can be replaced only before sending the actual offer.
            if (not isinstance(error, Exception) or not clean or self._connecting
                    or cancelled() or time.monotonic() >= deadline):
                raise
        return Call(project, visit, history, context, draft, offer, deadline=deadline,
                    cancelled=cancelled, on_transcript=on_transcript)

    async def _join(self, seed):
        if not self._ready() or self._cli.failed:
            raise rtc.voice.VoiceUnavailable(rtc.ERROR)
        # A fresh thread receives the same complete instructions and saved
        # design as cold startup. Never attach the offer to the empty thread.
        await self._start_thread(seed)
        self._cli = _InputRPC(self._cli, self._edit_rule, saved_design=self._saved_design)
        self._connecting = True
        await self._connect(seed, self.offer)
