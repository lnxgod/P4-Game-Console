// Audio travels in both directions on one WebRTC peer for the entire conversation.
export function openCall(draft, {state, complete, openIdea, closed}) {
  const output = document.getElementById('voice-output');
  const play = document.getElementById('play-voice');
  const mute = document.getElementById('mute');
  const finishPlan = document.getElementById('finish-plan');
  const callState = document.getElementById('call-state');
  callState.dataset.connected='false';
  finishPlan.hidden=false; finishPlan.disabled=true; finishPlan.textContent=draft.target==='s3'?'Save my plan':'Build It Now';
  const abort = new AbortController();
  let peer, mic, events, submitted=false, muted=false, live=false;
  let canFinish=false, canConfirmPartial=false, canBuildNow=false, finishing=false, creativeAnswers=0, designComplete=false, lastHint='';
  let askingFirstName=false,askingRemixTitle=false,clarifying=false;
  let openingContext, openingBuffer, openingSource, guestSpoke=false, helperSpoke=false;
  let startup = setTimeout(() => finish('Your helper took too long to connect. Call your helper again.'), 65000);
  const active = () => !abort.signal.aborted;
  const id = {callId:draft.callId};
  const headers = {'Content-Type':'application/json','X-Weekend-Action':'1'};
  const wait = ms => new Promise(resolve=>setTimeout(resolve, ms));

  async function rpc(action, body) {
    const signal = AbortSignal.any([abort.signal, AbortSignal.timeout(action==='start'?48000:8000)]);
    const response = await fetch('/api/call/'+action, {method:'POST',headers,body:JSON.stringify(body),signal});
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'Your helper could not connect. Try again.');
    return data;
  }
  function finish(message, design, unsupported) {
    if (!active()) return;
    abort.abort(); clearTimeout(startup);
    callState.dataset.connected='false';finishPlan.disabled=true;
    if(openingContext && openingContext.state!=='closed') void openingContext.close().catch(()=>{});
    mic?.getTracks().forEach(track=>track.stop());
    peer?.close();
    output.pause(); output.srcObject=null;
    play.hidden=true; play.onclick=null;
    window.removeEventListener('pagehide', leave);
    if (submitted && !design && !unsupported) {
      void fetch('/api/call/end',{method:'POST',headers,body:JSON.stringify(id),keepalive:true}).catch(()=>{});
    }
    if(unsupported)openIdea(unsupported,{buildNow:finishing});else if(design)complete(design,{buildNow:finishing});else closed(message);
  }
  const leave = () => finish('Call ended.');
  window.addEventListener('pagehide', leave);
  async function playSound(){
    if (!active() || !output.srcObject) return;
    try { await output.play(); if(active()) play.hidden=true; }
    catch { if(active()) play.hidden=false; }
  }
  function showInterviewProgress() {
    if(!live || !active()) return;
    finishPlan.disabled=(!canFinish && !canConfirmPartial && !canBuildNow) || finishing;
    finishPlan.textContent=draft.target==='s3'?'Save my plan':'Build It Now';
    let hint;
    if(muted) hint='Your mic is muted. Choose Turn mic on to talk.';
    else if(askingFirstName) hint='Tell Cody just your first name for the game credit, or say “skip.”';
    else if(askingRemixTitle) hint='Give your remix a new title, or say “you choose.”';
    else if(canFinish) hint='Your helper has your plan.';
    else if(canConfirmPartial) hint='Your helper heard your last answer. Keep talking, or choose Build It Now to use that answer.';
    else if(draft.remix || draft.parent) hint='Your mic is on. Tell your helper what you’d like to change.';
    else if(designComplete) hint='Your idea is ready. Pick a game title or say “you choose.”';
    else if(clarifying) hint=canBuildNow?'Take your time. Tell Cody a little more, or say “you choose” for the rest.':'Take your time. What would you love to play?';
    else if(creativeAnswers>=5) hint='Talk through one more detail to make the game yours.';
    else if(creativeAnswers>0) hint=`${creativeAnswers} detail${creativeAnswers===1?'':'s'} saved. Keep talking to add details.`;
    else if(canBuildNow) hint='Your idea is saved. Keep talking to add details.';
    else hint='Your mic is on. Tell your helper what you’d like to make.';
    if(hint!==lastHint){ lastHint=hint;state(hint); }
  }
  function updateMute() {
    mic?.getAudioTracks().forEach(track=>{track.enabled=!muted;});
    if(muted && openingSource) openingSource.stop();
    mute.setAttribute('aria-pressed', String(muted));
    mute.textContent=muted?'Turn mic on':'Mute mic';
    showInterviewProgress();
  }
  // Bidi starts a spoken response to incoming audio. Keep the real mic in the
  // WebRTC track throughout this one neutral greeting and yield to either speaker.
  async function openConversation(sender){
    const ctx=openingContext, buffer=await openingBuffer;
    if(!buffer || !active() || muted || guestSpoke || helperSpoke || ctx.state!=='running') return;
    const input=ctx.createMediaStreamSource(mic), meter=ctx.createAnalyser();
    meter.fftSize=1024; input.connect(meter);
    const samples=new Float32Array(meter.fftSize);
    const speaking=()=>{
      meter.getFloatTimeDomainData(samples);
      let energy=0; for(const value of samples) energy+=value*value;
      return energy/samples.length>.00045;
    };
    const mixed=ctx.createMediaStreamDestination();
    let clip;
    try {
      for(let i=0;i<4;i++) {
        await wait(40);
        if(!active() || muted || guestSpoke || helperSpoke || speaking()) return;
      }
      input.connect(mixed);
      await sender.replaceTrack(mixed.stream.getAudioTracks()[0]);
      if(!active() || muted || guestSpoke || helperSpoke || speaking()) return;
      clip=ctx.createBufferSource();clip.buffer=buffer;clip.connect(mixed);openingSource=clip;
      let ended=false;clip.onended=()=>{ended=true;};clip.start();
      while(!ended && active() && !muted && !helperSpoke && !speaking()) await wait(25);
    } finally {
      if(clip) {clip.stop();clip.disconnect();}
      openingSource=null;
      if(active()) await sender.replaceTrack(mic.getAudioTracks()[0]);
      input.disconnect();meter.disconnect();mixed.stream.getTracks().forEach(track=>track.stop());
    }
  }
  async function connect(){
    state('Connecting you to your game helper…'); play.hidden=true; play.onclick=playSound; updateMute();
    if(!['127.0.0.1','localhost'].includes(location.hostname) || !navigator.mediaDevices?.getUserMedia || !window.RTCPeerConnection)
      throw Error('Open Weekend Arcade in Chromium on the workshop laptop to use its microphone.');
    if(window.AudioContext){
      openingContext=new AudioContext({latencyHint:'interactive'});
      void openingContext.resume().catch(()=>{});
      openingBuffer=fetch('/opening.wav',{signal:abort.signal}).then(async response=>
        response.ok ? openingContext.decodeAudioData(await response.arrayBuffer()) : null).catch(()=>null);
    }
    const stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
    if(!active()){stream.getTracks().forEach(track=>track.stop());return;}
    mic=stream;updateMute();
    peer=new RTCPeerConnection();
    peer.ontrack=event=>{
      if(active() && event.track.kind==='audio'){
        output.srcObject=event.streams[0] || new MediaStream([event.track]); void playSound();
      }
    };
    events=peer.createDataChannel('oai-events');
    events.onmessage=({data})=>{
      if(typeof data!=='string' || data.length>32768) return;
      let event;try {event=JSON.parse(data);} catch{return;}
      const type=event?.type;
      if(type==='input_audio_buffer.speech_started' || type==='input_transcript.added' ||
          (type==='turn.done' && event.turn?.role==='user' && typeof event.turn.transcript==='string' && event.turn.transcript.trim())) guestSpoke=true;
      if(type==='output_audio_buffer.started' || type==='response.audio.delta' || type==='response.output_audio.delta' ||
          type==='output_transcript.added' || (type==='turn.created' && event.turn?.role==='assistant')) helperSpoke=true;
    };
    const sender=peer.addTrack(mic.getAudioTracks()[0],mic);
    await peer.setLocalDescription(await peer.createOffer());
    // The native Codex client takes one SDP offer. Allow time for local ICE candidates.
    const gatherUntil=Date.now()+2000;
    while(active() && peer.iceGatheringState!=='complete' && Date.now()<gatherUntil) await wait(50);
    if(!active()) return;
    submitted=true;
    let reply=await rpc('start',{...draft,sdp:peer.localDescription.sdp});
    let lastAck=Date.now();
    while(active()){
      if(reply.phase==='complete' || reply.phase==='open-idea'){
        const unsupported=reply.phase==='open-idea';
        const design=unsupported?reply.openIdea:reply.design;
        if(!design || !['idea','twist'].every(k=>typeof design[k]==='string' && design[k].trim() && design[k].length<=220))
          throw Error('I missed part of your game idea. Call again and tell your helper the idea.');
        if(design.title!==undefined && (typeof design.title!=='string' || design.title.length>80))
          throw Error('I missed the game title. Call your helper again.');
        if(unsupported)finish('',null,design);else finish('',design);
        return;
      }
      if(reply.phase==='failed' || reply.phase==='ended') throw Error(reply.message || 'The call ended. Call your helper again.');
      if(typeof reply.canBuildNow==='boolean') canBuildNow=reply.canBuildNow;
      if(reply.sdp && !peer.remoteDescription) await peer.setRemoteDescription({type:'answer',sdp:reply.sdp});
      const connected=peer.connectionState==='connected' && events.readyState==='open';
      if(connected && (reply.phase==='connected' || reply.guideAccepted===true) && !live){
        live=true;clearTimeout(startup);callState.dataset.connected='true';
        void openConversation(sender).catch(()=>{}).finally(()=>{
          if(openingContext && openingContext.state!=='closed') void openingContext.close().catch(()=>{});
        });
      }
      if(typeof reply.canFinish==='boolean') canFinish=reply.canFinish;
      if(reply.phase==='connected'){
        askingFirstName=reply.askingFirstName===true;
        askingRemixTitle=reply.askingRemixTitle===true;
        clarifying=reply.clarifying===true;
      }
      if(typeof reply.canConfirmPartial==='boolean') canConfirmPartial=reply.canConfirmPartial;
      if(Number.isInteger(reply.creativeAnswers)) creativeAnswers=Math.max(0,reply.creativeAnswers);
      if(typeof reply.designComplete==='boolean') designComplete=reply.designComplete;
      showInterviewProgress();
      if(peer.connectionState==='failed') throw Error('The connection dropped. Call your helper again.');
      await wait(live?800:350);
      if(!active()) return;
      try {reply=await rpc('status',{...id,connected});lastAck=Date.now();}
      catch(error){if(!active())return;if(Date.now()-lastAck>10000)throw error;reply={};}
    }
  }
  void connect().catch(error=>{
    if(active()) finish(error.name==='NotAllowedError'?'Allow microphone access in Chromium, then call your helper again.':
      error.name==='NotFoundError'?'Your laptop microphone is unavailable. Ask your instructor to connect a microphone, then call again.':
      error.message || 'Your helper could not connect. Call your helper again.');
  });
  return {
    end:leave,
    toggleMute(){muted=!muted;updateMute();},
    async finishPlan(){
      if(!live || !active() || (!canFinish && !canConfirmPartial && !canBuildNow) || finishing) return;
      finishing=true;finishPlan.disabled=true;
      try {
        const result=await rpc('finish',{...id,buildNow:true});
        finishing=result.phase==='complete' || result.phase==='open-idea';
        if(active() && result.canFinish===false) canFinish=false;
        if(active() && result.canConfirmPartial===false) canConfirmPartial=false;
      } catch(error){finishing=false;if(active()) state(error.message);}
      finally {showInterviewProgress();}
    }
  };
}
