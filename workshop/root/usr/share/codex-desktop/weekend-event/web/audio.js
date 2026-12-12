// Capture on the guest's browser. Only bounded mono speech goes to the event station.
export async function recordAnswer(onAutomaticStop) {
  let expired=false, timerId;
  const microphone=navigator.mediaDevices.getUserMedia({audio:{channelCount:1,echoCancellation:true,noiseSuppression:true}}).then(stream=>{
    if(expired) stream.getTracks().forEach(track=>track.stop());
    return stream;
  });
  let stream;
  try {
    stream=await Promise.race([microphone,new Promise((_,reject)=>{
      timerId=setTimeout(()=>{
        expired=true;
        reject(Error('You can tap an idea now, or allow the microphone and try Talk again.'));
      },8000);
    })]);
  } finally { clearTimeout(timerId); }
  let recorder;
  try { recorder=new MediaRecorder(stream); }
  catch(error) { stream.getTracks().forEach(t=>t.stop()); throw error; }
  const chunks=[];
  const value=new Promise((resolve,reject)=>{
    recorder.ondataavailable=event=>{if(event.data.size) chunks.push(event.data);};
    recorder.onerror=()=>reject(Error('The microphone stopped. Try again.'));
    recorder.onstop=()=>resolve(new Blob(chunks,{type:recorder.mimeType}));
  });
  try { recorder.start(); }
  catch(error) { stream.getTracks().forEach(t=>t.stop()); throw error; }
  const timer=setTimeout(onAutomaticStop,12000);
  return async function stop() {
    clearTimeout(timer);
    try {
      if (recorder.state!=='inactive') recorder.stop();
      const blob=await value;
      const ctx=new AudioContext();
      try {
        const audio=await ctx.decodeAudioData(await blob.arrayBuffer());
        const out=new OfflineAudioContext(1, Math.max(1,Math.min(15*16000, Math.round(audio.duration*16000))),16000);
        const node=out.createBufferSource(); node.buffer=audio; node.connect(out.destination); node.start();
        const mono=(await out.startRendering()).getChannelData(0);
        const pcm=new ArrayBuffer(mono.length*2), view=new DataView(pcm);
        for (let i=0;i<mono.length;i++) view.setInt16(i*2,Math.round(Math.max(-1,Math.min(1,mono[i]))*32767),true);
        return pcm;
      } finally { await ctx.close(); }
    } finally { stream.getTracks().forEach(t=>t.stop()); }
  };
}
