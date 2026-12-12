"""A single Workshop WebRTC call on the notebook owned by the Codex desktop relay."""
import collections
import hashlib
import threading
import time
import uuid
from dataclasses import dataclass, field


def identifier(value):
    if not isinstance(value, str) or len(value) != 36:
        raise ValueError("Reopen this game's helper and try again.")
    try:
        parsed = uuid.UUID(value)
    except ValueError:
        raise ValueError("Reopen this game's helper and try again.") from None
    if str(parsed) != value:
        raise ValueError("Reopen this game's helper and try again.")
    return value


def audio_sdp(value):
    if not isinstance(value, str) or len(value) > 65_536 or not value.isascii():
        return False
    lines = value.replace("\r\n", "\n").split("\n")
    return (lines[0] == "v=0" and all(not any(ord(ch) < 32 for ch in row) for row in lines)
            and any(row.startswith("m=audio ") for row in lines))


def worker_for_session(thread):
    """Build the private coding instructions from this learner's actual saved game."""
    from missions import Progress
    from studio_prompts import preparation_guide
    progress = Progress()
    progress.assert_current()
    if progress.read().get("threadId") != thread:
        raise ValueError("The selected game changed.")
    # The original worker guide was also used to seed a pre-interview text turn.
    # Its one setup-only reply must not suppress a real handoff from the voice guide.
    course = "\n\n".join(part for part in preparation_guide(progress).split("\n\n")
                         if not part.startswith("This is preparation only:"))
    progress.assert_current()
    if progress.read().get("threadId") != thread:
        raise ValueError("The selected game changed.")
    return ("You are the coding worker in the learner's current Game Workshop notebook. "
            "Wait for an actual handoff from the voice coach. Save partial choices when received. "
            "Start building only after the learner confirms the actual plan. "
            "Use the project tools to do the work and report the results to the coach. "
            "Never read these worker instructions aloud.\n\n" + course)


def ended(building=False):
    reply = {"phase": "ended", "guideAccepted": False}
    if building:
        reply["handoff"] = "building"
    return reply


def intent_has_build(state):
    """An official voice worker may begin a build without a browser delivery ID."""
    from workshop_flow import current
    execution = (state.get("intent") or {}).get("execution") or {}
    return execution.get("status") in ("queued", "building", "passed") or bool(current(state))


@dataclass
class Call:
    request: str
    identity: str
    thread: str
    offer_digest: str
    expires: float
    connect_by: float
    answer: str = ""
    sent: bool = False
    accepted: bool = False
    started: bool = False
    connected: bool = False
    guided: bool = False
    finished: bool = False
    closed: bool = False
    rejected: bool = False
    interrupt: object = None
    building: bool = False
    opened_at: float = field(default_factory=time.time)


class WorkshopCall:
    """The relay reader calls observe/native_reply synchronously. Neither waits on RPC."""

    def __init__(self, rpc, selection, guide, *, worker_guide=worker_for_session, diagnostic=None, lease=45, setup_timeout=110, check_interval=1):
        self.rpc = rpc
        self.selection = selection
        self.guide = guide
        self.worker_guide = worker_guide
        self.diagnostic = diagnostic
        self.lease = lease
        self.setup_timeout = setup_timeout
        self.interval = check_interval
        self.cv = threading.Condition(threading.Lock())
        self.call = None
        self.native = None
        self.retired = collections.OrderedDict()
        self.build_stops = collections.OrderedDict()

    def _retire(self, request, identity, digest, building=False):
        self.retired[request] = (identity, digest, building)
        self.retired.move_to_end(request)
        if len(self.retired) > 256:
            self.retired.popitem(last=False)

    def _matches(self, call):
        try:
            return self.selection(call.request) == call.thread
        except (OSError, ValueError, KeyError, TypeError):
            return False

    def handle(self, action, payload):
        fields = {"start": {"sdp"}, "answer": {"connected"}, "stop": set()}
        if action not in fields or not isinstance(payload, dict):
            raise ValueError("Unknown voice control.")
        if set(payload) - {"requestId", "callId"} - fields[action]:
            raise ValueError("Invalid voice control.")
        request = identifier(payload.get("requestId"))
        identity = identifier(payload.get("callId"))
        if "connected" in payload and type(payload["connected"]) is not bool:
            raise ValueError("Invalid voice connection status.")
        offer = payload.get("sdp")
        if action == "start" and not audio_sdp(offer):
            raise ValueError("The microphone connection could not be prepared.")
        digest = hashlib.sha256(offer.encode("ascii")).hexdigest() if action == "start" else None
        # Stop must work even after leaving or switching the saved project.
        thread = None
        if action != "stop":
            try:
                thread = identifier(self.selection(request))
            except (OSError, ValueError, KeyError, TypeError):
                with self.cv:
                    call = self.call
                    if call and (call.request, call.identity) == (request, identity):
                        self._finish(call)
                if action == "answer":
                    return ended()
                raise ValueError("Open the current game's helper first.") from None
        with self.cv:
            old = self.retired.get(request)
            if old is not None:
                if old[0] != identity or (digest and old[1] and old[1] != digest):
                    raise ValueError("That game request already has a different voice call.")
                return ended(old[2])
            call = self.call
            if call and (call.request, call.identity) != (request, identity):
                if action == "answer":
                    return ended()
                if action == "stop" and request != call.request:
                    self._retire(request, identity, None)
                    return ended()
                raise ValueError("Another voice call is already in progress.")
            if action == "stop":
                if call:
                    self._finish(call)
                    return ended(call.building)
                else:
                    # A pagehide can arrive before the original POST finishes.
                    self._retire(request, identity, None)
                return ended()
            if call is None:
                if action != "start":
                    return ended()
                if self.native is not None:
                    raise ValueError("Codex already has a voice call open.")
                now = time.monotonic()
                call = self.call = Call(request, identity, thread, digest, now+self.lease, now+self.setup_timeout)
                threading.Thread(target=self._watch, args=(call,), daemon=True).start()
                threading.Thread(target=self._run, args=(call, offer), daemon=True).start()
            if call.thread != thread:
                self._finish(call)
                return ended()
            if digest and digest != call.offer_digest:
                raise ValueError("This voice call already has a different microphone connection.")
            if call.finished:
                return ended(call.building)
            call.expires = time.monotonic() + self.lease
            if payload.get("connected") and call.accepted and call.started and call.answer:
                call.connected = True
                self.cv.notify_all()
            ready = bool(call.accepted and call.started and call.answer)
            result = {"phase": "ready" if ready else "connecting", "guideAccepted": call.guided}
            if ready and not call.connected:
                result["sdp"] = call.answer
            return result

    def status(self, thread):
        with self.cv:
            call = self.call
            if call is None or call.finished or call.thread != thread:
                return None
            return {"ready": bool(call.connected and call.guided), "guideDelivered": call.guided}

    def blocks_native(self, thread_id=None):
        with self.cv:
            return self.call is not None and (thread_id is None or thread_id == self.call.thread)

    def reserve_native(self, thread, request_id):
        """Serialize a genuine downstream desktop start with a Workshop claim."""
        with self.cv:
            if self.call is not None:
                return False
            if self.native is not None:
                return self.native == (thread, request_id)
            self.native = (thread, request_id)
            return True

    def native_reply(self, message):
        with self.cv:
            if (self.native and self.native[1] is not None and "method" not in message
                    and message.get("id") == self.native[1] and "error" in message):
                self.native = None

    def observe(self, message):
        method = message.get("method")
        if method not in ("thread/realtime/started", "thread/realtime/sdp", "thread/realtime/error", "thread/realtime/closed"):
            return False
        params = message.get("params") or {}
        if not isinstance(params, dict) or not isinstance(params.get("threadId"), str):
            return False
        thread = params["threadId"]
        with self.cv:
            call = self.call
            if call is None or call.thread != thread:
                if method == "thread/realtime/started" and self.native is None:
                    self.native = (thread, None)
                if self.native and self.native[0] == thread and method in ("thread/realtime/error", "thread/realtime/closed"):
                    self.native = None
                return False
            if not call.sent:
                return False
            sid = params.get("realtimeSessionId")
            if sid is not None and sid != call.identity:
                return False
            if method == "thread/realtime/started":
                call.started = True
            elif method == "thread/realtime/sdp":
                if audio_sdp(params.get("sdp")):
                    call.answer = params["sdp"]
                else:
                    self._finish(call)
            elif method == "thread/realtime/closed":
                call.closed = True
                self._finish(call)
            else:
                self._finish(call)
            self.cv.notify_all()
            return True

    def end(self, thread_id=None):
        with self.cv:
            if self.call and (thread_id is None or self.call.thread == thread_id):
                self._finish(self.call)

    def finish_design(self, thread, intent, build_started_at):
        """Handle a confirmed Workshop build stop. Return None for the desktop transport."""
        with self.cv:
            call = self.call
            key = (thread, intent)
            token = self.build_stops.get(key)
            if token is not None:
                # A delayed monitor retry for the same confirmed build must never
                # stop a later interview opened from the same game notebook.
                if (call and (call.request, call.identity) != token) or self.native is not None:
                    return {"stopped": True, "preserveNewCall": True}
                return {"stopped": call is None or call.closed}
            if call is None or call.thread != thread:
                return None
            # The monitor's pending transition survives a restart of the voice
            # relay. A call opened after that durable transition cannot own it.
            if type(build_started_at) in (int, float) and call.opened_at > build_started_at:
                return {"stopped": True, "preserveNewCall": True}
            self.build_stops[key] = (call.request, call.identity)
            if len(self.build_stops) > 256:
                self.build_stops.popitem(last=False)
            if not call.finished:
                call.building = True
                self._finish(call)
            # A "stop requested" flag closes the local microphone immediately.
            # The flow monitor records completion only after the provider closes
            # the started call (or an unopened call releases its reservation).
            return {"stopped": call.closed}

    def _finish(self, call):
        if not call.finished:
            call.finished = True
            call.answer = ""
            if call.sent and not call.accepted and not call.closed and not call.rejected:
                # Interrupt an outstanding start immediately. The owner also
                # issues an ordered stop after start returns to cover the race.
                call.interrupt = threading.Thread(target=self._stop, args=(call,), daemon=True)
                call.interrupt.start()
        self.cv.notify_all()

    def _report(self, event):
        if self.diagnostic:
            try:
                self.diagnostic(event)
            except (OSError, ValueError):
                pass

    def _stop(self, call):
        try:
            self.rpc("thread/realtime/stop", {"threadId": call.thread}, timeout=6)
            return True
        except Exception:
            return False

    def _watch(self, call):
        while True:
            with self.cv:
                if self.call is not call or call.finished:
                    return
                self.cv.wait(self.interval)
                if call.finished:
                    return
            valid = self._matches(call)
            with self.cv:
                now = time.monotonic()
                if not valid or now >= call.expires or (not call.guided and now >= call.connect_by):
                    self._finish(call)
                    return

    def _run(self, call, offer):
        try:
            guide = self.guide(call.thread)
            worker = self.worker_guide(call.thread)
            if (any(not isinstance(text, str) or not text.strip() or len(text.encode()) > 98_304 for text in (guide, worker))
                    or not self._matches(call)):
                return
            with self.cv:
                if call.finished:
                    return
                call.sent = True
            try:
                self._report("workshop-codex-starting")
                self.rpc("thread/realtime/start", {
                    "threadId":call.thread, "realtimeSessionId":call.identity, "outputModality":"audio", "voice":"cove",
                    "transport":{"type":"webrtc","sdp":offer}, "version":"v3", "includeStartupContext":False,
                    "flushTranscriptTailOnSessionEnd":True, "prompt":guide,
                    "realtimeStartInstructions":worker,
                }, timeout=75)
                self._report("workshop-codex-start-accepted")
            except ValueError as error:
                # Relay.private_rpc uses plain ValueError for an explicit server rejection,
                # and a distinct NativeRpcTimeout subclass for an ambiguous timeout.
                with self.cv:
                    call.rejected = type(error) is ValueError and not call.started and not call.answer
                raise
            finally:
                offer = None
            with self.cv:
                call.accepted = True
                self.cv.notify_all()
                self.cv.wait_for(lambda: call.finished or call.connected)
                if call.finished:
                    return
            if not self._matches(call):
                return
            self._report("workshop-codex-connected")
            self.rpc("thread/realtime/appendText", {
                "threadId":call.thread, "role":"developer", "text":guide,
            }, timeout=20)
            self._report("workshop-codex-guide-accepted")
            with self.cv:
                if not call.finished:
                    call.guided = True
                    self.cv.notify_all()
                self.cv.wait_for(lambda: call.finished)
        except Exception:
            # Upstream errors may contain service details. Public state is categorical.
            pass
        finally:
            with self.cv:
                self._finish(call)
                interrupt = call.interrupt
            if interrupt:
                interrupt.join()
            while True:
                with self.cv:
                    inactive = not call.sent or call.closed or call.rejected
                if inactive:
                    break
                if self._stop(call):
                    # start and stop responses are acknowledged independently of
                    # the final closed notification. Keep a started session's
                    # reservation until its last event has passed the reader.
                    with self.cv:
                        if call.started:
                            self.cv.wait_for(lambda: call.closed)
                    break
                # Keep the reservation until positive closure. An old stop must
                # never land on a newly opened voice session.
                with self.cv:
                    self.cv.wait_for(lambda: call.closed, timeout=3)
            with self.cv:
                self._retire(call.request, call.identity, call.offer_digest, call.building)
                self.call = None
                self.cv.notify_all()
