"use strict";
// Private stdio only. Chromium has no debugging port, HTTP listener or real microphone.
const { spawn } = require("node:child_process");
const readline = require("node:readline");
const profile = process.argv[2];
if (!profile || !profile.startsWith("/")) process.exit(2);
const chrome = spawn(
  "/usr/bin/chromium",
  [
    "--headless=new",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--disable-background-networking",
    "--disable-sync",
    "--autoplay-policy=no-user-gesture-required",
    "--remote-debugging-pipe",
    "--user-data-dir=" + profile,
    "about:blank",
  ],
  { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] },
);
let next = 0,
  wire = Buffer.alloc(0),
  session,
  closed = false;
const pending = new Map();
function emit(value) {
  process.stdout.write(JSON.stringify(value) + "\n");
}
function rpc(method, params = {}, sid = session) {
  return new Promise((resolve, reject) => {
    const id = ++next;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(Error("Peer control timed out"));
    }, 12000);
    pending.set(id, { resolve, reject, timer });
    chrome.stdio[3].write(
      JSON.stringify({
        id,
        method,
        params,
        ...(sid ? { sessionId: sid } : {}),
      }) + "\0",
    );
  });
}
chrome.stdio[4].on("data", (chunk) => {
  wire = Buffer.concat([wire, chunk]);
  if (wire.length > 4 * 1024 * 1024) return shutdown();
  let end;
  while ((end = wire.indexOf(0)) >= 0) {
    const raw = wire.subarray(0, end);
    wire = wire.subarray(end + 1);
    let m;
    try {
      m = JSON.parse(raw);
    } catch {
      continue;
    }
    if (pending.has(m.id)) {
      const p = pending.get(m.id);
      pending.delete(m.id);
      clearTimeout(p.timer);
      if (m.error) p.reject(Error("Peer control failed"));
      else p.resolve(m.result);
    } else if (
      m.sessionId === session &&
      m.method === "Runtime.bindingCalled" &&
      m.params.name === "p4Event"
    ) {
      try {
        emit({ event: "media", ...JSON.parse(m.params.payload) });
      } catch {
        shutdown();
      }
    }
  }
});
chrome.on("exit", () => {
  closed = true;
  for (const p of pending.values()) {
    clearTimeout(p.timer);
    p.reject(Error("Peer closed"));
  }
  pending.clear();
  emit({ event: "closed" });
});
async function evaluate(expression) {
  const r = await rpc("Runtime.evaluate", {
    expression,
    awaitPromise: true,
    returnByValue: true,
  });
  if (r.exceptionDetails) throw Error("Peer audio operation failed");
  return r.result?.value;
}
const PAGE = String.raw`<!doctype html><title>Private game voice</title>
<script>
  let pc,
    dc,
    ctx,
    dest,
    source,
    held = [],
    gen = 0,
    active = false,
    bytes = 0,
    last = 0,
    started = 0,
    done = false,
    first = false,
    pre = [],
    answers = 0,
    assistantStarts = 0,
    idleNonquiet = false,
    inputComplete = false,
    inputReadyAt = Infinity,
    streamMode = false,
    streamSealed = false,
    streamBytes = 0,
    streamCursor = 0,
    streamLastSound = 0,
    responseStartedAt = Infinity,
    silenceSource = null,
    inputSources = new Set(),
    inputTimeline = [],
    userDoneAt = null,
    transcriptEvents = 0,
    delegationEvents = 0,
    userTurns = 0;
  function inputReady() {
    return inputComplete || (ctx && ctx.state === "running" && ctx.currentTime >= inputReadyAt);
  }
  function event(v) {
    if (v.kind === "pcm" || v.kind === "caption" || v.kind === "transcript" || v.kind === "input_caption") {
      if (streamMode) {
        // Provisional output goes only to the server quarantine. A final hash
        // and media-clock boundary must be accepted before any client output.
        v.provisional = true;
        v.response_started_at = Number.isFinite(responseStartedAt) ? responseStartedAt : null;
      } else if (!inputReady()) {
        // Do not forward an early/stale answer or let it stop unsent speech.
        active = false;
        v = { kind: "error", gen, cause: "early_response" };
      } else v.input_safe = true;
    }
    p4Event(JSON.stringify(v));
  }
  function pcm64(a) {
    const b = new Uint8Array(a.buffer),
      parts = [];
    for (let i = 0; i < b.length; i += 8192)
      parts.push(String.fromCharCode(...b.subarray(i, i + 8192)));
    return btoa(parts.join(""));
  }
  function onDataMessage(e) {
      let j;
      try {
        j = JSON.parse(e.data);
      } catch {
        return;
      }
      if (j.type === "turn.created" && j.turn?.role === "assistant") assistantStarts++;
      if (j.type === "turn.done" && j.turn?.role === "assistant") answers++;
      if (!active) return;
      if (streamMode && j.type === "delegation.created") {
        delegationEvents++;
        active = false;
        event({ kind: "handoff", gen });
        return;
      }
      if (streamMode && j.type === "output_transcript.added" && typeof j.item?.text === "string") {
        transcriptEvents++;
        if (j.item.text.length > 6000) event({ kind: "error", gen });
        else event({ kind: "transcript", gen, text: j.item.text });
        return;
      }
      if (streamMode && j.type === "turn.created" && j.turn?.role === "assistant")
        responseStartedAt = Math.min(responseStartedAt, ctx.currentTime);
      if (streamMode && j.type === "turn.done" && j.turn?.role === "user") {
        userDoneAt = ctx.currentTime; userTurns++;
        if (typeof j.turn.transcript !== "string" || j.turn.transcript.length > 6000)
          event({ kind: "error", gen });
        else event({ kind: "input_caption", gen, text: j.turn.transcript });
      }
      if (
        j.type === "turn.done" &&
        j.turn?.role === "assistant" &&
        typeof j.turn.transcript === "string"
      ) {
        if (j.turn.transcript.length > 6000) {
          event({ kind: "error", gen });
          return;
        }
        if (streamMode && !Number.isFinite(responseStartedAt)) responseStartedAt = ctx.currentTime;
        done = true;
        event({ kind: "caption", gen, text: j.turn.transcript });
      } else if (j.type === "error") event({ kind: "error", gen });
  }
  async function setup() {
    ctx = new AudioContext({ sampleRate: 16000 });
    await ctx.resume();
    if (ctx.sampleRate !== 16000) throw Error("Unsupported audio rate");
    dest = ctx.createMediaStreamDestination();
    pc = new RTCPeerConnection();
    pc.addTrack(dest.stream.getAudioTracks()[0], dest.stream);
    dc = pc.createDataChannel("oai-events");
    dc.onmessage = onDataMessage;
    pc.onconnectionstatechange = () => {
      if (["failed", "closed"].includes(pc.connectionState))
        event({ kind: "closed", gen });
    };
    pc.ontrack = (e) => {
      if (e.track.kind !== "audio") return;
      const el = document.createElement("audio");
      el.autoplay = true;
      el.muted = true;
      el.srcObject = new MediaStream([e.track]);
      document.body.appendChild(el);
      el.play().catch(() => {});
      const src = ctx.createMediaStreamSource(new MediaStream([e.track])),
        proc = ctx.createScriptProcessor(1024, 1, 1),
        mute = ctx.createGain();
      mute.gain.value = 0;
      held.push(el, src, proc, mute);
      proc.onaudioprocess = (e) => {
        if (!active) {
          for (const sample of e.inputBuffer.getChannelData(0)) if (Math.abs(sample)>64/32768) { idleNonquiet=true; break; }
          return;
        }
        const a = e.inputBuffer.getChannelData(0),
          out = new Int16Array(a.length);
        let peak = 0;
        for (let i = 0; i < a.length; i++) {
          out[i] = Math.max(-32768, Math.min(32767, Math.round(a[i] * 32767)));
          peak = Math.max(peak, Math.abs(out[i]));
        }
        if (peak > 64) {
          last = performance.now();
          if (!first) {
            if (streamMode) responseStartedAt = Math.min(responseStartedAt, ctx.currentTime - a.length / 16000);
            first = true;
            for (const p of pre) {
              bytes += p.byteLength;
              event({ kind: "pcm", gen, data: pcm64(p) });
            }
            pre = [];
          }
        }
        if (!first) {
          pre.push(out);
          if (pre.length > 2) pre.shift();
          return;
        }
        bytes += out.byteLength;
        if (bytes > 768000) {
          active = false;
          event({ kind: "error", gen });
          return;
        }
        event({ kind: "pcm", gen, data: pcm64(out) });
      };
      src.connect(proc);
      proc.connect(mute);
      mute.connect(ctx.destination);
    };
    await pc.setLocalDescription(await pc.createOffer());
    await Promise.race([
      new Promise((r) => {
        if (pc.iceGatheringState === "complete") r();
        else
          pc.onicegatheringstatechange = () => {
            if (pc.iceGatheringState === "complete") r();
          };
      }),
      new Promise((r) => setTimeout(r, 5000)),
    ]);
    return pc.localDescription.sdp;
  }
  async function answer(sdp) {
    await pc.setRemoteDescription({ type: "answer", sdp });
    return true;
  }
  function status() {
    return {
      connection: pc.connectionState,
      channel: dc.readyState,
      context: ctx.state,
      gen,
      first,
      done,
      last,
      now: performance.now(),
      bytes,
      answers,
      assistant_starts: assistantStarts,
      idle_nonquiet: idleNonquiet,
      input_complete: inputComplete,
      input_safe: inputReady(),
      stream_mode: streamMode,
      stream_sealed: streamSealed,
      input_bytes: streamBytes,
      input_clock: ctx.currentTime,
      user_done_at: userDoneAt,
      transcript_events: transcriptEvents,
      delegation_events: delegationEvents,
      user_turns: userTurns,
      input_ready_at: Number.isFinite(inputReadyAt) ? inputReadyAt : null,
      queued_seconds: Math.max(0, streamCursor - ctx.currentTime),
      response_started_at: Number.isFinite(responseStartedAt) ? responseStartedAt : null,
      silence_source_active: Boolean(silenceSource),
      last_chunk_start: inputTimeline.length ? inputTimeline[inputTimeline.length-1].start : null,
      last_chunk_end: inputTimeline.length ? inputTimeline[inputTimeline.length-1].end : null,
      input_consumed_bytes: inputTimeline.reduce((n,c) => n + 2*Math.min(c.samples, Math.max(0, Math.floor((ctx.currentTime-c.start)*16000))), 0),
    };
  }
  function play(data, id) {
    if (
      active ||
      pc.connectionState !== "connected" ||
      dc.readyState !== "open" ||
      ctx.state !== "running"
    )
      throw Error("Peer unavailable");
    const raw = atob(data);
    if (!raw.length || raw.length % 2 || raw.length > 480000)
      throw Error("Invalid microphone turn");
    const out = ctx.createBuffer(1, raw.length / 2, 16000),
      a = out.getChannelData(0);
    for (let i = 0; i < a.length; i++) {
      let x = raw.charCodeAt(i * 2) | (raw.charCodeAt(i * 2 + 1) << 8);
      if (x & 32768) x -= 65536;
      a[i] = x / 32768;
    }
    streamMode = false;
    gen = id;
    active = true;
    bytes = 0;
    last = 0;
    done = false;
    first = false;
    pre = [];
    inputComplete = false;
    let lastSound = 0;
    for (let i = 0; i < a.length; i++)
      if (Math.abs(a[i]) > 64 / 32768) lastSound = i + 1;
    // The only permitted unfinished tail is <=450ms of near-silent PCM.
    inputReadyAt = ctx.currentTime + Math.max(out.duration - 0.45, lastSound / 16000);
    source = ctx.createBufferSource();
    const playing = source;
    source.onended = () => {
      if (source === playing) inputComplete = true;
    };
    source.buffer = out;
    source.connect(dest);
    source.start();
    started = performance.now();
    return { duration: out.duration, started, answers };
  }
  async function streamStats() {
    const result = status();
    result.outbound_audio_packets = result.outbound_audio_bytes = 0;
    result.inbound_audio_packets = result.inbound_audio_bytes = 0;
    for (const r of (await pc.getStats()).values()) {
      if ((r.kind || r.mediaType) !== "audio") continue;
      if (r.type === "outbound-rtp") { result.outbound_audio_packets += r.packetsSent || 0; result.outbound_audio_bytes += r.bytesSent || 0; }
      if (r.type === "inbound-rtp") { result.inbound_audio_packets += r.packetsReceived || 0; result.inbound_audio_bytes += r.bytesReceived || 0; }
      if (r.type === "media-source") { result.mic_sample_duration = r.totalSamplesDuration || 0; result.mic_energy = r.totalAudioEnergy || 0; }
    }
    return result;
  }
  function beginInput(id) {
    if (active || !Number.isSafeInteger(id) || id < 1 || pc.connectionState !== "connected" ||
        dc.readyState !== "open" || ctx.state !== "running") throw Error("Peer unavailable");
    gen = id; active = true; streamMode = true; streamSealed = false;
    inputTimeline = []; userDoneAt = null; transcriptEvents = delegationEvents = userTurns = 0;
    streamBytes = 0; bytes = 0; last = 0; done = false; first = false; pre = [];
    inputComplete = false; inputReadyAt = Infinity; responseStartedAt = Infinity;
    streamCursor = ctx.currentTime + .064; streamLastSound = streamCursor;
    // An ordinary WebRTC mic stays clocked when its current sample is zero.
    // This source carries no child audio and is always stopped on finish/close.
    silenceSource = ctx.createBufferSource();
    silenceSource.buffer = ctx.createBuffer(1, 1600, 16000);
    silenceSource.loop = true; silenceSource.connect(dest); silenceSource.start();
    started = performance.now();
    return status();
  }
  function pushInput(data, offset, id) {
    if (!active || !streamMode || streamSealed || id !== gen ||
        !Number.isSafeInteger(offset) || offset !== streamBytes || ctx.state !== "running")
      throw Error("Invalid input sequence");
    const raw = atob(data);
    if (!raw.length || raw.length % 2 || raw.length > 8192 || streamBytes + raw.length > 480000 || inputTimeline.length >= 1024)
      throw Error("Invalid microphone chunk");
    const out = ctx.createBuffer(1, raw.length / 2, 16000), a = out.getChannelData(0);
    let lastSound = 0;
    for (let i = 0; i < a.length; i++) {
      let x = raw.charCodeAt(2*i) | raw.charCodeAt(2*i+1) << 8;
      if (x & 32768) x -= 65536;
      a[i] = x / 32768;
      if (Math.abs(x) > 64) lastSound = i + 1;
    }
    const when = Math.max(streamCursor, ctx.currentTime + .01), node = ctx.createBufferSource();
    node.buffer = out; node.connect(dest); inputSources.add(node);
    const generation = gen;
    node.onended = () => {
      inputSources.delete(node); node.disconnect();
      if (generation === gen && streamSealed && inputSources.size === 0) inputComplete = true;
    };
    if (lastSound) streamLastSound = when + lastSound / 16000;
    streamCursor = when + out.duration; streamBytes += raw.length;
    inputTimeline.push({start:when,end:streamCursor,samples:a.length});
    node.start(when);
    return status();
  }
  function sealInput(total, id) {
    if (!active || !streamMode || streamSealed || id !== gen ||
        !Number.isSafeInteger(total) || total < 2 || total !== streamBytes)
      throw Error("Invalid input seal");
    streamSealed = true;
    inputReadyAt = Math.max(streamCursor - .45, streamLastSound);
    inputComplete = inputSources.size === 0;
    return status();
  }
  function finish() {
    active = false;
    pre = [];
    for (const node of inputSources) {
      try { node.stop(); } catch {}
      node.disconnect();
    }
    inputSources.clear();
    if (silenceSource) {
      try { silenceSource.stop(); } catch {}
      silenceSource.disconnect(); silenceSource = null;
    }
    streamMode = false;
    if (source) {
      try {
        source.stop();
      } catch {}
      source.disconnect();
      source = null;
    }
    return true;
  }
  function close() {
    finish();
    if (pc) pc.close();
    if (ctx) ctx.close();
    return true;
  }
</script>
`;
async function command(m) {
  switch (m.method) {
    case "open": {
      // This process/profile owns the initial blank page. Wait for browser
      // dispatch, then attach it instead of racing cold default-context creation.
      await rpc("Browser.getVersion", {}, null);
      let t;
      for (let i = 0; i < 100; i++) {
        const { targetInfos } = await rpc("Target.getTargets", {}, null);
        t = targetInfos.find((item) => item.type === "page" && item.url === "about:blank");
        if (t) break;
        await new Promise((resolve) => setTimeout(resolve, 20));
      }
      if (!t) t = await rpc("Target.createTarget", { url: "about:blank" }, null);
      const a = await rpc(
        "Target.attachToTarget",
        { targetId: t.targetId, flatten: true },
        null,
      );
      session = a.sessionId;
      await rpc("Page.enable");
      await rpc("Runtime.enable");
      await rpc("Runtime.addBinding", { name: "p4Event" });
      await rpc("Page.navigate", {
        url: "data:text/html;base64," + Buffer.from(PAGE).toString("base64"),
      });
      for (let i = 0; i < 100; i++) {
        if ((await evaluate("typeof setup")) === "function")
          return evaluate("setup()");
        await new Promise((r) => setTimeout(r, 20));
      }
      throw Error("Peer page unavailable");
    }
    case "answer":
      return evaluate("answer(" + JSON.stringify(m.sdp) + ")");
    case "status":
      return evaluate("status()");
    case "play":
      return evaluate(
        "play(" +
          JSON.stringify(m.data) +
          "," +
          JSON.stringify(m.generation) +
          ")",
      );
    case "stats":
      return evaluate("streamStats()");
    case "beginInput":
      return evaluate("beginInput(" + JSON.stringify(m.generation) + ")");
    case "pushInput":
      return evaluate("pushInput(" + JSON.stringify(m.data) + "," + JSON.stringify(m.offset) + "," + JSON.stringify(m.generation) + ")");
    case "sealInput":
      return evaluate("sealInput(" + JSON.stringify(m.audio_bytes) + "," + JSON.stringify(m.generation) + ")");
    case "finish":
      return evaluate("finish()");
    case "close":
      await evaluate("close()");
      await rpc("Browser.close", {}, null).catch(() => {});
      return true;
    default:
      throw Error("Unknown peer operation");
  }
}
async function shutdown() {
  if (!closed) chrome.kill("SIGTERM");
  setTimeout(() => {
    if (!closed) chrome.kill("SIGKILL");
    process.exit(0);
  }, 1500).unref();
}
const input = readline.createInterface({
  input: process.stdin,
  crlfDelay: Infinity,
});
let chain = Promise.resolve();
input.on("line", (line) => {
  if (line.length > 1000000) return shutdown();
  chain = chain.then(async () => {
    let m;
    try {
      m = JSON.parse(line);
      if (!Number.isSafeInteger(m.id)) throw Error();
      const result = await command(m);
      emit({ id: m.id, result });
    } catch {
      emit({ id: m?.id, error: "The private voice peer is unavailable." });
    }
  });
});
input.on("close", shutdown);
process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);
