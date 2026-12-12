// Full-duplex OpenAI audio for the child's saved Workshop conversation.
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const SETUP_TIMEOUT_MS = 100000;
const route = action => 'native/voice-call/' + action;
let current = null;

export function codexCallActive() { return current !== null; }
export function endCodexCall() { current?.finish(); }

async function playoutSample(peer) {
  const stats = await peer.getStats();
  const rows = Array.from(stats.values());
  const stream = rows.find(row => row.type === 'inbound-rtp' && row.kind === 'audio' && row.packetsReceived > 0);
  if (!stream) return null;
  const output = stats.get(stream.playoutId) || rows.find(row => row.type === 'media-playout' && row.kind === 'audio');
  const rate = stats.get(stream.codecId)?.clockRate;
  const sample = {packetsReceived:stream.packetsReceived};
  function count(name, value) {
    if (Number.isFinite(value) && value >= 0) sample[name] = Math.round(value);
  }
  count('packetsLost', stream.packetsLost);
  count('concealmentEvents', stream.concealmentEvents);
  if (rate > 0) {
    count('concealedMs', 1000 * stream.concealedSamples / rate);
    count('silentConcealedMs', 1000 * stream.silentConcealedSamples / rate);
  }
  count('jitterMs', 1000 * stream.jitter);
  if (stream.jitterBufferEmittedCount > 0) {
    count('meanBufferMs', 1000 * stream.jitterBufferDelay / stream.jitterBufferEmittedCount);
  }
  count('outputStarvationEvents', output?.synthesizedSamplesEvents);
  count('outputStarvationMs', 1000 * output?.synthesizedSamplesDuration);
  return sample;
}

function callPanel() {
  const panel = document.createElement('dialog');
  panel.setAttribute('aria-labelledby', 'codex-call-title');
  const title = document.createElement('h2');
  title.id = 'codex-call-title';
  title.textContent = 'Talk with your game helper';
  const status = document.createElement('p');
  status.setAttribute('role', 'status');
  const mute = document.createElement('button');
  mute.type = 'button';
  mute.textContent = 'Mute my mic';
  mute.setAttribute('aria-pressed', 'false');
  const play = document.createElement('button');
  play.type = 'button';
  play.textContent = 'Turn on helper sound';
  play.hidden = true;
  const end = document.createElement('button');
  end.type = 'button';
  end.textContent = 'Finish talking';
  const audio = document.createElement('audio');
  audio.autoplay = true;
  panel.append(title, status, audio, mute, play, end);
  document.body.append(panel);
  panel.showModal();
  end.focus();
  return {panel, status, mute, play, end, audio};
}

export async function startCodexCall(request, requestId, {allowed, closed}) {
  if (current || !allowed()) throw Error('Open Talk with my helper from your game to start.');
  const callId = crypto.randomUUID();
  const ids = {requestId, callId};
  window.dispatchEvent(new Event('workshop-hosts-codex-call'));
  const ui = callPanel();
  const controller = new AbortController();
  const options = {signal: controller.signal};
  let peer, mic;
  let submitted = false, guided = false, connected = false;
  let muted = false, remoteSpoke = false, negotiating = true, failedMessage;
  let acceptsPlayout = false, nextSample = 0, sampling = false, playout = null;
  let receiver, firstPlayout, buffered = false;
  const heartbeat = () => peer?.connectionState === 'connected' && channel?.readyState === 'open'
    ? {...ids, connected:true} : ids;
  let channel, startupTimer, slowNotice, quietReminder;

  function finish(buildStarted = false) {
    if (controller.signal.aborted) return;
    controller.abort();
    clearTimeout(startupTimer); clearTimeout(slowNotice); clearTimeout(quietReminder);
    mic?.getTracks().forEach(t => t.stop());
    peer?.close();
    ui.audio.pause();
    ui.audio.srcObject = null;
    if (submitted) {
      void fetch('/flash/api/' + route('stop'), {
        method: 'POST', keepalive: true, headers: {'Content-Type':'application/json', 'X-Codex-Action':'1'},
        body: JSON.stringify(ids)
      }).catch(() => {});
    }
    ui.panel.close();
    ui.panel.remove();
    current = null;
    closed(failedMessage);
    if (buildStarted === true) window.dispatchEvent(new Event('workshop-build-via-voice'));
  }
  const alive = () => !controller.signal.aborted && allowed();
  function assertAlive() {
    if (!alive()) throw Error('Voice ended. Your game is saved.');
  }
  async function playRemote() {
    if (!ui.audio.srcObject || !alive()) return;
    try { await ui.audio.play(); ui.play.hidden = true; }
    catch { if (alive()) ui.play.hidden = false; }
  }
  function setMuted(value) {
    muted = value;
    for (const t of mic?.getAudioTracks() || []) t.enabled = !muted;
    ui.mute.textContent = muted ? 'Turn my mic on' : 'Mute my mic';
    ui.mute.setAttribute('aria-pressed', String(muted));
  }
  current = {finish};
  window.addEventListener('pagehide', finish, options);
  window.addEventListener('workshop-design-finished', () => finish(true), options);
  window.addEventListener('workshop-setup-changed', () => { if (!allowed()) finish(); }, options);
  ui.end.onclick = finish;
  ui.panel.oncancel = event => { event.preventDefault(); finish(); };
  ui.mute.onclick = () => setMuted(!muted);
  ui.play.onclick = () => { void playRemote(); };
  ui.status.textContent = 'Connecting to your game helper…';
  const deadline = Date.now() + SETUP_TIMEOUT_MS;
  slowNotice = setTimeout(() => {
    if (alive() && !connected) ui.status.textContent = 'Your game notebook is here. Your helper is still connecting…';
  }, 12000);
  const expired = () => { if (Date.now() >= deadline) throw Error('Your helper took too long. Press Talk with my helper to try again.'); };

  try {
    // A canceled permission prompt may still resolve. Stop that stream on arrival.
    startupTimer = setTimeout(() => {
      failedMessage = 'Your helper took too long. Your game is saved. Press Talk to reconnect.';
      finish();
    }, SETUP_TIMEOUT_MS);
    let cancelOpening;
    const canceled = new Promise((resolve, reject) => { cancelOpening = () => reject(Error('Voice ended.')); });
    controller.signal.addEventListener('abort', cancelOpening, {once:true});
    const getMic = navigator.mediaDevices.getUserMedia({
      video: false, audio: {echoCancellation:true, noiseSuppression:true, autoGainControl:true}
    }).then(stream => {
      if (!alive()) { stream.getTracks().forEach(t => t.stop()); assertAlive(); }
      return stream;
    });
    const stream = await Promise.race([getMic, canceled]);
    controller.signal.removeEventListener('abort', cancelOpening);
    if (!alive()) { stream.getTracks().forEach(t => t.stop()); assertAlive(); }
    mic = stream;
    peer = new RTCPeerConnection();
    const dc = channel = peer.createDataChannel('oai-events');
    let outgoing = mic.getAudioTracks()[0];
    if (!outgoing) throw Error('Choose a laptop microphone and press Talk again.');
    outgoing.onended = () => { failedMessage = 'Your microphone disconnected. Plug it in and press Talk again.'; finish(); };
    // Only genuine microphone audio enters the peer; Codex handles barge-in itself.
    peer.addTrack(outgoing, mic); setMuted(muted);
    const remote = new MediaStream();
    peer.ontrack = event => {
      const {track} = event;
      if (!alive() || track.kind !== 'audio') return;
      if (receiver !== event.receiver) {
        receiver = event.receiver; firstPlayout = null; buffered = false;
      }
      remote.addTrack(track); ui.audio.srcObject = remote; void playRemote();
    };
    dc.onmessage = ({data}) => {
      if (typeof data !== 'string' || data.length > 128000) return;
      let name; try { name = JSON.parse(data).type; } catch { return; }
      if (name === 'response.created' || name === 'output_transcript.added' || name === 'output_audio_buffer.started' || name === 'response.audio.delta' || name === 'response.output_audio.delta') remoteSpoke = true;
    };
    await peer.setLocalDescription(await peer.createOffer());
    // This exchange takes a complete SDP, without a separate trickle ICE endpoint.
    while (peer.iceGatheringState !== 'complete') {
      assertAlive(); expired(); await wait(50);
    }
    assertAlive(); submitted = true;
    let reply;
    try { reply = await request(route('start'), {...ids, sdp:peer.localDescription.sdp}, 15000); }
    catch (startError) {
      // The local handler may have accepted this exact offer before the reply was lost.
      assertAlive();
      try { reply = await request(route('answer'), heartbeat(), 4000); }
      catch { throw startError; }
    }
    let hasAnswer = false;
    async function apply(reply) {
      assertAlive();
      if (reply.phase === 'ended') {
        const building = reply.handoff === 'building';
        if (!connected && !building) failedMessage = 'Your helper could not connect. Your game is saved. Press Talk to try again.';
        finish(building); return;
      }
      if (!['connecting','ready'].includes(reply.phase)) throw Error('The call ended. Press Talk with my helper to reconnect.');
      if (reply.guideAccepted === true) guided = true;
      if (reply.playoutDiagnostics === true) acceptsPlayout = true;
      if (reply.sdp && !hasAnswer) {
        await peer.setRemoteDescription({type:'answer', sdp:reply.sdp}); hasAnswer = true;
      }
    }
    await apply(reply);
    while (alive() && !(guided && dc.readyState === 'open' && peer.connectionState === 'connected')) {
      expired();
      if (peer.connectionState === 'failed') throw Error('Voice could not connect. Press Talk with my helper to try again.');
      await wait(400); assertAlive();
      await apply(await request(route('answer'), heartbeat(), 4000));
    }
    assertAlive(); clearTimeout(startupTimer); clearTimeout(slowNotice); connected = true;
    // Codex Bidi v3 responds when the learner speaks on the live track.
    ui.status.textContent = 'Say hi to your helper, or tell it your game idea. You can jump in anytime.';
    quietReminder = setTimeout(() => {
      if (alive() && !muted && !remoteSpoke) ui.status.textContent = 'Say hi to your helper, then tell it your idea.';
    }, 7500);
    negotiating = false;
    // A heartbeat binds this call to the selected learner and game, and expires the
    // server side if the tab disappears. Never reconnect or unmute automatically.
    void (async () => {
      let lastAck = Date.now();
      while (alive()) {
        await wait(2000); if (!alive()) break;
        // The peer can close just before Workshop publishes why it ended.
        // Stats are optional and may be unavailable on an older browser or station.
        // Never wait for the receiver's stats before renewing the call.
        const canBuffer = receiver && 'jitterBufferTarget' in receiver;
        if ((acceptsPlayout || (canBuffer && !buffered)) && !sampling && Date.now() >= nextSample) {
          nextSample = Date.now() + 5000; sampling = true;
          const observed = receiver;
          void playoutSample(peer).then(value => {
            if (!value || !alive() || observed !== receiver) return;
            // Leave a clean call at its native latency. On the Chromebook a 100 ms
            // receive target reduced audible gaps under intermittent late packets.
            if (canBuffer && !buffered && Number.isFinite(value.concealedMs) &&
                Number.isFinite(value.silentConcealedMs) && Number.isFinite(value.concealmentEvents)) {
              firstPlayout ??= value;
              const gaps = value.concealmentEvents - firstPlayout.concealmentEvents;
              const missedMs = (value.concealedMs - firstPlayout.concealedMs) -
                (value.silentConcealedMs - firstPlayout.silentConcealedMs);
              if (gaps >= 2 && missedMs >= 20) {
                try { receiver.jitterBufferTarget = Math.max(receiver.jitterBufferTarget || 0, 100); buffered = true; }
                catch {} // The browser can continue with its own adaptive buffer.
              }
            }
            if (buffered) value.requestedBufferMs = receiver.jitterBufferTarget;
            if (acceptsPlayout) playout = value;
          }).catch(() => {})
            .finally(() => { sampling = false; });
        }
        const pulse = heartbeat();
        if (playout && pulse.connected) { pulse.playout = playout; playout = null; }
        try { await apply(await request(route('answer'), pulse, 4000)); lastAck = Date.now(); }
        catch { if (Date.now() - lastAck > 15000) break; }
        if (['failed','closed'].includes(peer.connectionState)) break;
      }
      if (!controller.signal.aborted) { failedMessage = 'Voice disconnected. Your game is saved. Press Talk to reconnect.'; finish(); }
    })();
    return true;
  } catch (error) {
    const canceled = controller.signal.aborted;
    if (!canceled) {
      failedMessage = error.name === 'NotAllowedError' ? 'Your microphone needs permission. Ask your instructor to check it, then press Talk.' :
        (error.name === 'NotFoundError' ? 'Plug in a microphone or choose the laptop mic, then press Talk.' : error.message);
      finish();
    }
    if (canceled && negotiating) return false;
    throw Error(failedMessage || 'Your game is saved. Press Talk to try voice again.');
  }
}
