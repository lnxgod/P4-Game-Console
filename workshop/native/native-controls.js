import {ensureProjectReady,currentSetup} from './onboarding.js';
import {workshopReady} from './setup-state.js';
const $=id=>document.getElementById(id);
let audio=null,busy=false,voice=sessionStorage.getItem('quick-voice')==='1';
let volumePending=null,volumeSending=false,volumeTimer=null,audioRevision=0;
let voiceRecovery=null,recoveryTimer=null,micChoice=0;
let audioQueue=Promise.resolve(),micDesired;
const volumeControls=[$('volume'),$('kid-volume')].filter(Boolean);
const MAX_VOLUME=110;
const notice=(text,error=false)=>{const el=$('quick-build-status');el.hidden=false;el.textContent=text;el.classList.toggle('error',error);};
async function request(path,body,timeout=10000){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
 const options={cache:'no-store',signal:controller.signal};
 if(body!==undefined)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)});
 if(path==='quick-build/start')options.headers.Prefer='respond-async';
 try{
  const response=await fetch('/flash/api/'+path,options);
  let value;
  try{value=await response.json();}
  catch(e){if(e.name==='AbortError')throw e;throw Error('The helper could not confirm the connection. Please try again.');}
  if(!value||typeof value!=='object'||Array.isArray(value))throw Error('The helper could not confirm the connection. Please try again.');
  if(!response.ok)throw Error(value.error||'The helper could not confirm the connection. Please try again.');return value;
 }catch(e){if(e.name==='AbortError')throw Error('The helper took too long to answer. Please try again.');throw e;}
 finally{clearTimeout(timer);}
}
function setVoice(active){
 voice=active;
 if(voice)sessionStorage.setItem('quick-voice','1');else sessionStorage.removeItem('quick-voice');
 $('quick-build-stop').hidden=!voice;
}
function renderAudio(value){
 audio=value;
 if(!busy&&value.voice?.known===true)setVoice(value.voice.active===true);
 if(Number.isFinite(value.volume)&&!volumeSending&&volumePending===null){
  for(const input of volumeControls){input.value=String(Math.min(MAX_VOLUME,value.volume));input.disabled=false;}
  if($('kid-volume-value'))$('kid-volume-value').textContent=value.volume+'%';
 }
 for(const [id,key,label] of [['mic-toggle','mic','Mic'],['sound-toggle','sound','Sound']]){
  $(id).textContent=label+(value[key]?' on':' off');$(id).setAttribute('aria-pressed',String(value[key]));
 }
 $('mic-toggle').classList.toggle('live',value.mic);
 for(const [id,list,key] of [['mic-device','sources','source'],['sound-device','sinks','sink']]){
  $(id).replaceChildren(...value[list].map(d=>new Option(d.label,d.id,false,d.name===value[key])));
 }
 $('audio-status').textContent=value.mic?'Laptop microphone on. Use Mute mic to pause capture.':'Laptop microphone muted. Turn Mic on when you want to talk.';
}
function cancelVoiceRecovery(){voiceRecovery=null;clearTimeout(recoveryTimer);}
window.addEventListener('workshop-design-finished',()=>{cancelVoiceRecovery();});
function watchVoiceRecovery(requestId,source){
 cancelVoiceRecovery();voiceRecovery={requestId,source,checking:false};
 // Only continue the child's original request, and only for a bounded period.
 // Any explicit mute, device change, End, or new launch revokes this consent.
 recoveryTimer=setTimeout(cancelVoiceRecovery,120000);
}
async function recoverVoice(){
 const pending=voiceRecovery;
 if(!pending||pending.checking||busy)return;
 if(audio?.source!==pending.source){cancelVoiceRecovery();return;}
 pending.checking=true;
 try{
  const actual=await request('native/voice-status',{requestId:pending.requestId},3000);
  if(voiceRecovery!==pending||busy||!actual.known||!actual.active||!actual.guideDelivered)return;
  // Recheck consent after the probe; a child's Mute/End click always wins.
  if(!audio?.mic){cancelVoiceRecovery();return;}
  if(voiceRecovery!==pending)return;
  cancelVoiceRecovery();
  setVoice(true);sessionStorage.removeItem('quick-build-request:voice');
  window.dispatchEvent(new Event('mission-opened'));notice('Your helper is ready. Listen, then tell it your idea.');
 }catch(e){$('audio-status').textContent=e.message;}
 finally{pending.checking=false;}
}
async function refreshAudio(){const revision=audioRevision;try{const value=await request('native/status');if(revision===audioRevision){renderAudio(value);await recoverVoice();}}catch(e){$('audio-status').textContent=e.message;}}
function setAudio(body,allowed=()=>true){
 const revision=++audioRevision;
 if(body.action==='mic')micDesired=body.enabled;
 if(body.action==='source')micDesired=undefined;
 // Preserve the child's action order even when a previous device request is slow.
 // End/mute/device changes must finish after an already-started recovery unmute.
 const result=audioQueue.catch(()=>{}).then(async()=>{
  if(!allowed())return;
  const value=await request('native/audio',body);
  if(revision===audioRevision)renderAudio(value);
 }).finally(()=>{if(audioQueue===result)micDesired=undefined;});
 audioQueue=result;return result;
}
const deviceSignIn=document.createElement('button'),signInNote=document.createElement('p');
deviceSignIn.id='login-device-code';deviceSignIn.textContent='Use an instructor device code';deviceSignIn.hidden=true;
signInNote.id='login-device-note';signInNote.hidden=true;signInNote.setAttribute('role','status');
$('login-start').after(deviceSignIn);$('login-desktop').parentElement.after(signInNote);
function signInMessage(text){signInNote.textContent=text;signInNote.hidden=!text;}
deviceSignIn.onclick=async()=>{
 if(deviceSignIn.disabled)return;
 deviceSignIn.disabled=true;signInMessage('Opening instructor sign-in…');
 try{
  // Let any single outstanding window activation settle before opening a
  // different app. No further focus polling can overtake the new terminal.
  await cancelHelperFocus();
  const result=await request('native/instructor/device-signin',{});
  if(!result.launched)throw Error('Choose Go to desktop sign-in.');
  signInMessage('Follow the official instructions in the Instructor sign-in window. Then return to the Workshop.');
 }catch(e){signInMessage(e.message);}
 finally{deviceSignIn.disabled=false;}
};
function controls(){
 deviceSignIn.hidden=currentSetup()?.instructorDeviceSignIn!==true||currentSetup()?.signedIn===true;
 $('quick-build').dataset.launching=String(busy);
 const blocked=busy||!workshopReady(currentSetup());$('quick-build').disabled=blocked;$('text-build').disabled=blocked;}
window.addEventListener('workshop-setup-changed',controls);controls();
$('quick-build-stop').hidden=!voice;
$('sound-toggle').onclick=async()=>{try{await setAudio({action:'sound',enabled:!audio?.sound});}catch(e){notice(e.message,true);}};
$('mic-toggle').onclick=async()=>{micChoice++;cancelVoiceRecovery();try{await setAudio({action:'mic',enabled:!(micDesired??audio?.mic)});}catch(e){notice(e.message,true);}};
$('audio-open').onclick=()=>{$('tools-panel').close();$('audio-panel').showModal();refreshAudio();};
$('audio-refresh').onclick=refreshAudio;
for(const [id,action] of [['mic-device','source'],['sound-device','sink']])$(id).onchange=async()=>{
 micChoice++;cancelVoiceRecovery();
 try{await setAudio({action,id:$(id).value});}catch(e){notice(e.message,true);}
};
async function flushVolume(){
 if(volumeSending)return;
 volumeSending=true;
 try{while(volumePending!==null){const percent=volumePending;volumePending=null;await setAudio({action:'volume',percent});}}
 catch(e){volumePending=null;notice(e.message,true);}
 finally{volumeSending=false;if(audio)renderAudio(audio);}
}
for(const input of volumeControls){
 input.max=String(MAX_VOLUME);
 input.disabled=true;
 input.oninput=()=>{
  volumePending=Number(input.value);audioRevision++;
  for(const other of volumeControls)other.value=input.value;
  if($('kid-volume-value'))$('kid-volume-value').textContent=input.value+'%';
  clearTimeout(volumeTimer);volumeTimer=setTimeout(flushVolume,100);
 };
 input.onchange=()=>{clearTimeout(volumeTimer);flushVolume();};
}
$('display-open').onclick=()=>{$('tools-panel').close();notice('This workshop uses your laptop’s screen resolution. An instructor can adjust it in Linux display settings.');};
$('audio-test').onclick=async()=>{
 if(!audio?.mic){$('audio-test-status').textContent='Turn the microphone on, then speak while testing.';return;}
 $('audio-test').disabled=true;
 try{const value=await request('audio/check',{});$('audio-test-status').textContent=value.signalDetected?'Your microphone is receiving sound.':'No clear sound yet. Check the microphone and try speaking again.';}
 catch(e){$('audio-test-status').textContent=e.message;}finally{$('audio-test').disabled=false;}
};
let focusingHelper=null,focusGeneration=0;
function cancelHelperFocus(){
 focusGeneration++;
 const old=focusingHelper;focusingHelper=null;
 return old;
}
async function raiseHelper(generation,signIn){
 const instructorView=$('kid-shell')?.hidden===true,until=Date.now()+(signIn?90000:30000);
 const manual='Open Codex from the panel at the bottom of the screen. You can choose Sign in with ChatGPT there.';
 notice('Opening Codex. Its window may take a moment.');
 try{
  for(let attempt=0;attempt<(signIn?60:15)&&Date.now()<until;attempt++){
   if(generation!==focusGeneration)return null;
   if(instructorView&&$('kid-shell')?.hidden===false){notice('');return null;}
   const result=await request('native/focus',{},Math.max(1,Math.min(7000,until-Date.now())));
   if(generation!==focusGeneration)return null;
   if(result.opened===true){notice('Codex is open.');return true;}
   if(result.pending!==true)break;
   await new Promise(resolve=>setTimeout(resolve,1500));
  }
 }catch{}
 if(generation!==focusGeneration)return null;
 notice(manual,true);return false;
}
function focusHelper(signIn=false){
 if(!focusingHelper){
  const pending=raiseHelper(focusGeneration,signIn).finally(()=>{if(focusingHelper===pending)focusingHelper=null;});
  focusingHelper=pending;
 }
 return focusingHelper;
}
$('login-panel').addEventListener('close',cancelHelperFocus);
$('login-desktop').onclick=()=>{
 const panel=$('login-panel');
 signInMessage(deviceSignIn.hidden?'Opening Codex…':'Opening Codex… You can also use an instructor device code here.');
 const pending=focusHelper(true);
 pending.then(opened=>{
  if(opened===true){if(panel.open)panel.close();return;}
  if(opened!==false||deviceSignIn.hidden||!$('kid-shell')?.hidden)return;
  if(!panel.open)panel.showModal();
  signInMessage('The Codex window is still opening. You can try desktop sign-in again or use an instructor device code.');
 });
 return pending;
};
$('welcome-start').addEventListener('click',()=>{if(currentSetup()?.signedIn===false)focusHelper();});
$('kid-view').addEventListener('click',()=>queueMicrotask(()=>{if($('kid-shell').hidden)focusHelper();}));
async function openHelper(requestId,mode){
 const body={requestId,mode};
 let job;
 try{job=await request('quick-build/start',body,12000);}
 catch(error){
  // The POST may have reached the laptop. Only read its status from here.
  job=await request('native/chat-status',body,4000).catch(()=>null);
  if(!job?.launchState||job.launchState==='unknown')throw error;
 }
 // Older native handlers finish the request synchronously.
 if(!job.launchState)return;
 const started=Date.now();
 while(true){
  if(job.requestId!==requestId||job.mode!==mode)throw Error('Open the helper from your saved game.');
  if(job.launchState==='ready')return;
  if(job.launchState==='failed'){
   sessionStorage.removeItem('quick-build-request:'+mode);
   throw Error(job.message||'Your helper could not open. Your game idea is saved.');
  }
  if(job.launchState!=='opening')throw Error('Your saved game is here. Open the helper to reconnect.');
  if(Date.now()-started>=240000)throw Error('Your helper is taking longer. Your game is saved. Check back in a moment.');
  notice(Date.now()-started<15000?'Opening your game notebook…':'Your game helper is still opening. You can keep this screen open.');
  await new Promise(resolve=>setTimeout(resolve,1500));
  // A lost poll cannot launch another chat. Keep checking the same request.
  try{job=await request('native/chat-status',body,4000);}catch{}
 }
}
async function start(mode){
 if(busy)return;busy=true;controls();$('quick-build-stop').disabled=true;
 cancelVoiceRecovery();
 const choice=micChoice,key='quick-build-request:'+mode;
 let requestId=null;
 try{
  if(!await ensureProjectReady())return;
  if(mode==='voice'){
   const current=await request('native/status');
   if(!current.mic)throw Error('Turn on Mic in Workshop and check your microphone switch, then try Talk again.');
   await setAudio({action:'sound',enabled:true});
  }else{
   if(voice)await request('quick-build/stop',{});
   setVoice(false);
  }
  $('quick-loading').hidden=mode!=='voice';notice('Opening your game helper…');
  requestId=sessionStorage.getItem(key);if(!requestId){requestId=crypto.randomUUID();sessionStorage.setItem(key,requestId);}
  await openHelper(requestId,mode);sessionStorage.removeItem(key);
  setVoice(mode==='voice');window.dispatchEvent(new Event('mission-opened'));
  notice(voice?'Your helper is ready. Listen, then tell it your idea.':'Your game chat is open. Use Game Workshop below to return.');
 }catch(e){
  const actual=mode==='voice'&&requestId?await request('native/voice-status',{requestId},3000).catch(()=>null):null;
  if(actual?.known===true&&actual.active===true){
   setVoice(true);window.dispatchEvent(new Event('mission-opened'));
   if(actual.guideDelivered===true){sessionStorage.removeItem(key);notice('Your helper is ready. Listen, then tell it your idea.');}
   else notice('Voice connected, but your game instructions have not confirmed. Try Talk again or end voice.',true);
  }else{
   if(actual?.known===true)setVoice(false);
   if(mode==='voice'&&requestId&&micChoice===choice)watchVoiceRecovery(requestId,audio?.source);
   notice(e.message,true);
  }
 }finally{busy=false;controls();$('quick-loading').hidden=true;$('quick-build-stop').disabled=false;}
}
$('quick-build').onclick=()=>start('voice');$('text-build').onclick=()=>start('text');
$('quick-build-stop').onclick=async()=>{
 if(busy)return;busy=true;controls();cancelVoiceRecovery();$('quick-build-stop').disabled=true;
 try{
  await request('quick-build/stop',{});
  setVoice(false);sessionStorage.removeItem('quick-build-request:voice');
  notice('Voice ended. Your game is saved.');
 }catch(error){notice(error.message,true);}
 finally{busy=false;controls();$('quick-build-stop').disabled=false;}
};
refreshAudio();setInterval(()=>{if(!document.hidden)refreshAudio();},5000);
window.addEventListener('focus',refreshAudio);
