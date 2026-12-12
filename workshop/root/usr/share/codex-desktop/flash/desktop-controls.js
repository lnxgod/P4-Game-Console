import { ensureProjectReady,currentSetup } from './onboarding.js';
import {workshopReady} from './setup-state.js';
const $=id=>document.getElementById(id),frame=$('desktop');
let sound=false,mic=false,ready=false,initialized=false,quickVoice=sessionStorage.getItem('quick-voice')==='1';
try{const saved=JSON.parse(localStorage.getItem('codex-display')||'null');if(saved){$('resolution').value=saved.resolution;$('desktop-zoom').value=String(saved.zoom);}}catch{}
const post=value=>frame.contentWindow?.postMessage(value,location.origin);
function message(event){
  if(event.origin!==location.origin || ![window,frame.contentWindow].includes(event.source))return;
  const value=event.data;if(!value||typeof value!=='object')return;
  if(!initialized&&['serverSettings','sidebarButtonStatusUpdate','pipelineStatusUpdate'].includes(value.type)){
    initialized=true;ready=true;refreshDevices().then(applyAudioDevices);setTimeout(applyDisplay,100);
  }
  if(['sidebarButtonStatusUpdate','pipelineStatusUpdate'].includes(value.type)){
    if(typeof value.audio==='boolean')sound=value.audio;
    if(typeof value.microphone==='boolean')mic=value.microphone;
    $('sound-toggle').textContent=sound?'Sound on':'Sound off';$('sound-toggle').setAttribute('aria-pressed',String(sound));
    $('mic-toggle').textContent=mic?'Mic on':'Mic off';$('mic-toggle').setAttribute('aria-pressed',String(mic));
    $('mic-toggle').classList.toggle('live',mic);
    if(quickVoice&&!quickBusy){if(!mic)quickStatus('Microphone is off. Click Mic off to turn it on and talk. Your game build can keep running.',true);else if($('quick-build-status').classList.contains('error'))quickStatus('Microphone connected. You can talk now.');}
    $('audio-status').textContent=mic?'Microphone connected. Use Test microphone to check that your desktop hears you.':sound?'Desktop sound is playing through this browser.':'Sound and microphone controls apply to this browser.';
  }
}
function connect(){
  try{frame.contentWindow.addEventListener('message',message);}catch{}
}
frame.addEventListener('load',()=>{initialized=false;ready=false;mic=false;sound=false;appliedAudio={};connect();});
// Module loading can finish after the iframe's load event. Listen in both cases.
connect();
function applyDisplay(){
  const resolution=$('resolution').value,zoom=Number($('desktop-zoom').value);
  // Resolve the remote canvas to logical pixels, so a Retina browser doesn't
  // silently double the desktop resolution and shrink all app controls.
  post({type:'setUseCssScaling',value:true});post({type:'setScaleLocally',value:true});
  let width,height;
  if(resolution==='auto'){width=frame.clientWidth;height=frame.clientHeight;}
  else [width,height]=resolution.split('x').map(Number);
  width/=zoom/100;height/=zoom/100;
  // The app has a 900px minimum window height at the configured UI scale.
  // Include window chrome and the taskbar, and preserve the browser aspect ratio.
  const minimumScale=Math.max(1,960/width,1000/height);
  width=Math.ceil(width*minimumScale/2)*2;height=Math.ceil(height*minimumScale/2)*2;
  post({type:'setManualResolution',width,height});
  localStorage.setItem('codex-display',JSON.stringify({resolution,zoom}));
  $('display-status').textContent=`Desktop ${width} × ${height} · ${zoom}% zoom${minimumScale>1?' · limited to keep the whole app visible':''}`;
  $('display-open').textContent=zoom===100?'Display':`Display ${zoom}%`;
}
$('display-open').onclick=()=>{$('tools-panel').close();$('display-panel').showModal();};
$('display-apply').onclick=applyDisplay;
$('display-reset').onclick=()=>{$('resolution').value='auto';$('desktop-zoom').value='100';applyDisplay();};
let resize;new ResizeObserver(()=>{clearTimeout(resize);resize=setTimeout(()=>{if(ready&&$('resolution').value==='auto')applyDisplay();},250);}).observe(frame);
$('sound-toggle').onclick=()=>{post({type:'pipelineControl',pipeline:'audio',enabled:!sound});post({type:'setMute',value:false});};
$('mic-toggle').onclick=async()=>{
  if(mic){post({type:'pipelineControl',pipeline:'microphone',enabled:false});return;}
  try{await connectMic();if(quickVoice)quickStatus('Microphone connected. You can talk now.');}
  catch(error){quickStatus(microphoneError(error),true);$('audio-status').textContent=microphoneError(error);}
};
$('audio-open').onclick=()=>{$('tools-panel').close();$('audio-panel').showModal();};
const volumeControls=[$('volume'),$('kid-volume')].filter(Boolean);
for(const input of volumeControls){
 input.disabled=false;
 input.oninput=()=>{
  for(const other of volumeControls)other.value=input.value;
  if($('kid-volume-value'))$('kid-volume-value').textContent=input.value+'%';
  post({type:'setVolume',value:Number(input.value)/100});
 };
}
if($('kid-volume-value'))$('kid-volume-value').textContent=$('volume').value+'%';
const AUDIO_KEY='codex-audio-v1';
let audioPreferences={input:'default',output:'default'},devicesKnown=false;
let appliedAudio={};
try{audioPreferences={...audioPreferences,...JSON.parse(localStorage.getItem(AUDIO_KEY)||'{}')};}catch{}
function applyAudioDevices(){
  for(const [context,id] of [['input','mic-device'],['output','sound-device']]){
    const deviceId=$(id).value;if(appliedAudio[context]===deviceId)continue;
    post({type:'audioDeviceSelected',context,deviceId});appliedAudio[context]=deviceId;
  }
}
async function refreshDevices(){
  try{
    const devices=await navigator.mediaDevices.enumerateDevices();
    for(const [id,kind,key] of [['mic-device','audioinput','input'],['sound-device','audiooutput','output']]){
      const selected=devicesKnown?$(id).value:audioPreferences[key];
      $(id).replaceChildren(new Option('System default','default'));
      devices.filter(d=>d.kind===kind&&d.deviceId&&d.deviceId!=='default').forEach((d,i)=>$(id).add(new Option(d.label||`Device ${i+1}`,d.deviceId)));
      if([...$(id).options].some(x=>x.value===selected))$(id).value=selected;
      else if(selected!=='default'){
        $('audio-status').textContent='Your saved audio device is unavailable. Choose a connected microphone before talking.';
        if(key==='input'&&mic){post({type:'pipelineControl',pipeline:'microphone',enabled:false});quickStatus('Your microphone disconnected. Choose an input in Grown-up tools → Sound & microphone.',true);}
      }
    }
    devicesKnown=devices.some(d=>d.deviceId&&d.deviceId!=='default');
  }catch(e){$('audio-status').textContent=e.message;}
}
$('audio-refresh').onclick=refreshDevices;
$('audio-open').addEventListener('click',refreshDevices);
for(const [id,key] of [['mic-device','input'],['sound-device','output']])$(id).onchange=()=>{
  audioPreferences[key]=$(id).value;localStorage.setItem(AUDIO_KEY,JSON.stringify(audioPreferences));
  applyAudioDevices();
};
navigator.mediaDevices?.addEventListener('devicechange',refreshDevices);
const microphoneError=error=>error.name==='NotAllowedError'?'Microphone access is blocked. Allow it in Chrome’s site settings, or choose Use keyboard instead.':error.name==='NotFoundError'||error.name==='OverconstrainedError'?'The selected microphone is unavailable. Choose another in Grown-up tools → Sound & microphone.':error.message;
async function connectMic(){
  if(!navigator.mediaDevices?.getUserMedia)throw new Error('Microphone access needs HTTPS and a supported browser.');
  await refreshDevices();
  if(mic){post({type:'setMute',value:false});post({type:'pipelineControl',pipeline:'audio',enabled:true});await waitForMic();return;}
  const device=$('mic-device').value;
  const permission=await navigator.mediaDevices.getUserMedia({audio:device==='default'?true:{deviceId:{exact:device}}});
  permission.getTracks().forEach(track=>track.stop());
  await refreshDevices();applyAudioDevices();
  post({type:'setMute',value:false});post({type:'pipelineControl',pipeline:'audio',enabled:true});
  post({type:'pipelineControl',pipeline:'microphone',enabled:true});
  await waitForMic();
}
$('audio-test').onclick=async()=>{
  if(!mic){$('audio-test-status').textContent='Turn Mic on first, then speak while testing.';return;}
  $('audio-test').disabled=true;$('audio-test-status').textContent='Speak now… checking sound inside your desktop.';
  try{
    let heard=false,level=-120;
    for(let i=0;i<4;i++){
      const response=await fetch('/flash/api/audio/check',{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:'{}'});
      const value=await response.json();if(!response.ok)throw new Error(value.error);
      heard ||= value.signalDetected;level=Math.max(level,value.levelDb);
      $('audio-test-status').textContent=heard?'Your desktop is receiving sound. Keep speaking…':'Listening… speak into your selected microphone.';
    }
    $('audio-test-status').textContent=heard?`Sound received by your desktop (${level} dB). You’re ready for voice chat.`:'No clear sound reached your desktop. Check the selected microphone, its mute switch, and Chrome’s microphone permission.';
  }catch(e){$('audio-test-status').textContent=e.message;}
  finally{$('audio-test').disabled=false;}
};

// A user click is the only entry point: never connect the microphone on load.
let quickBusy=false;
function syncQuickControls(){const blocked=quickBusy||!workshopReady(currentSetup());$('text-build').disabled=blocked;$('quick-build').disabled=blocked;}
window.addEventListener('workshop-setup-changed',syncQuickControls);
syncQuickControls();
$('quick-build-stop').hidden=!quickVoice;
let quickNoticeTimer;
const quickStatus=(text,error=false)=>{clearTimeout(quickNoticeTimer);const el=$('quick-build-status');el.hidden=false;el.textContent=text;el.classList.toggle('error',error);if(!error)quickNoticeTimer=setTimeout(()=>{el.hidden=true;},10000);};
const quickRequest=async(action,body={})=>{
  const response=await fetch(`/flash/api/quick-build/${action}`,{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)});
  const value=await response.json();if(!response.ok)throw new Error(value.error||'Could not open voice. Please try again.');return value;
};
function waitForMic(){return new Promise((resolve,reject)=>{
  const started=Date.now();const timer=setInterval(()=>{
    if(mic&&sound){clearInterval(timer);resolve();}
    else if(Date.now()-started>20000){clearInterval(timer);reject(new Error('Allow microphone access for this desktop, then try Quick build again.'));}
  },100);
});}
async function launchQuickBuild(mode='voice'){
  if(quickBusy)return;
  if(!ready){quickStatus('The desktop is still connecting. Try again in a moment.',true);return;}
  quickBusy=true;$('text-build').disabled=true;$('quick-build').disabled=true;$('quick-build-stop').disabled=true;
  $('quick-build').textContent='Opening…';
  const hadMic=mic;
  try{
    if(!await ensureProjectReady())return;
    if(mode==='voice'){
    quickStatus('Connecting your microphone… Allow access if your browser asks.');
    await connectMic();
    }else{
      quickVoice=false;sessionStorage.removeItem('quick-voice');
      post({type:'pipelineControl',pipeline:'microphone',enabled:false});
    }
    $('quick-loading').hidden=mode!=='voice';
    $('desktop').setAttribute('aria-busy','true');
    quickStatus(mode==='voice'?'Getting your game helper ready…':'Opening your game chat…');
    const requestKey=`quick-build-request:${mode}`;
    let requestId=sessionStorage.getItem(requestKey);
    if(!requestId){requestId=crypto.randomUUID();sessionStorage.setItem(requestKey,requestId);}
    const started=await quickRequest('start',{requestId,mode});
    sessionStorage.removeItem(requestKey);
    window.dispatchEvent(new Event('mission-opened'));
    const keyboardFallback=mode==='voice' && started?.voiceUnavailable===true && started.mode==='text' && started.phase==='opened';
    if(mode==='text'||keyboardFallback){
      quickVoice=false;sessionStorage.removeItem('quick-voice');
      if(keyboardFallback&&!hadMic)post({type:'pipelineControl',pipeline:'microphone',enabled:false});
      $('quick-build-stop').hidden=true;
      quickStatus(keyboardFallback?'Your helper has your idea. Type in this chat to keep going.':'Your game chat is ready. Type your answer in the box below.');return;
    }
    quickVoice=true;sessionStorage.setItem('quick-voice','1');$('quick-build-stop').hidden=false;
    if(mic)quickStatus('Your game helper is ready. Listen for your question, then answer.');
    else quickStatus('Microphone is off. Click Mic off to turn it on and talk. Your game build can keep running.',true);
  }catch(error){
    quickVoice=false;sessionStorage.removeItem('quick-voice');
    if(!hadMic)post({type:'pipelineControl',pipeline:'microphone',enabled:false});
    const message=error.name==='NotAllowedError'?'Microphone access is blocked. Allow it in your browser’s site settings, or choose Use keyboard instead.':error.name==='NotFoundError'?'No microphone was found. Connect one, or choose Use keyboard instead.':error.message;
    quickStatus(message,true);
  }finally{$('quick-loading').hidden=true;$('desktop').removeAttribute('aria-busy');quickBusy=false;syncQuickControls();$('quick-build-stop').disabled=false;$('quick-build').textContent='Quick build';}
}
$('quick-build').onclick=()=>launchQuickBuild('voice');
$('text-build').onclick=()=>launchQuickBuild('text');
$('quick-build-stop').onclick=async()=>{
  quickVoice=false;sessionStorage.removeItem('quick-voice');
  post({type:'pipelineControl',pipeline:'microphone',enabled:false});
  $('quick-build-stop').disabled=true;
  try{await quickRequest('stop');$('quick-build-stop').hidden=true;quickStatus('Voice ended. Your game chat is saved in P4-Game-Console.');}
  catch(error){quickStatus('Microphone disconnected. End the voice call inside Codex if it is still open.',true);}
  finally{$('quick-build-stop').disabled=false;}
};
