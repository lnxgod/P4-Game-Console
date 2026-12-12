import {workshopReady,setupPending} from './setup-state.js';
const $=id=>document.getElementById(id);
let state=null,pending=null,shown=false;
const panel=$('welcome-panel');
export const currentSetup=()=>state;
const publish=()=>window.dispatchEvent(new Event('workshop-setup-changed'));
const dismissal=()=>state?.profileId?`workshop-intro:${state.profileId}`:null;
function render(){
  if(!state)return;
  const signed=state.signedIn===true,ready=workshopReady(state);
  $('step-signin').classList.toggle('complete',signed);
  $('setup-account').textContent=signed?(ready?'Signed in. Your game workshop is ready.':'Signed in. Your game helper is opening.'):state.signedIn===false?'An adult signs in with ChatGPT inside the desktop below.':'The desktop is getting ready.';
  $('welcome-start').disabled=state.signedIn!==false&&!ready;
  $('welcome-start').textContent=ready?'Quick build · let’s talk':state.signedIn===false?'Go to sign-in':'Getting ready…';
  $('welcome-type').hidden=!ready;
  $('setup-status').textContent=signed&&!state.projectReady?'Preparing the built-in Tab5 project…':signed&&!state.nativeReady?'Opening your game helper…':state.signedIn===false?'Finish sign-in in the desktop, then come back to Quick build.':'';
  if(state.apiKeyProfile){
    $('setup-account').textContent=signed?'Workshop API key recognized.':state.signedIn===false?'Ask your instructor to check the Workshop API key.':'Checking the Workshop API key…';
    if(state.signedIn===false){
      $('welcome-start').textContent='Instructor help needed';
      $('welcome-start').disabled=true;
      $('setup-status').textContent='Your game is saved. Your instructor can restore API access.';
    }
  }
  if(!shown&&!localStorage.getItem(dismissal())&&!document.querySelector('dialog[open]')){shown=true;panel.showModal();}
}
export async function refreshSetup(){
  if(pending)return pending;
  pending=(async()=>{
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),15000);
    try{
      const r=await fetch('/flash/api/quick-build/status',{cache:'no-store',credentials:'same-origin',signal:controller.signal});
      if(!r.ok)throw Error('The workshop is still starting. Try again in a moment.');
      const value=await r.json();
      if(!value||typeof value!=='object'||Array.isArray(value))throw Error('The workshop is still starting. Try again in a moment.');
      state=value;render();publish();return state;
    }catch(e){state={...state,nativeReady:false};render();publish();$('setup-status').textContent=e.name==='AbortError'?'The workshop took too long to answer. Try again.':e.message;return null;}
    finally{clearTimeout(timer);pending=null;}
  })();
  return pending;
}
export async function ensureProjectReady(){
  let current=await refreshSetup();
  const profile=current?.profileId;
  // A child can return after the signed-in profile's readiness cache expires.
  // Keep the original click while the desktop verifies that same profile.
  const deadline=Date.now()+75000;
  while(profile&&current?.profileId===profile&&current.nativeReady===true&&current.signedIn===null&&Date.now()<deadline){
    $('quick-build-status').hidden=false;
    $('quick-build-status').textContent='Getting your game helper ready…';
    await new Promise(resolve=>setTimeout(resolve,1500));
    current=await refreshSetup();
  }
  if((!profile||current?.profileId===profile)&&workshopReady(current))return true;
  if(!panel.open)panel.showModal();
  return false;
}
$('help-open').onclick=()=>{shown=true;panel.showModal();refreshSetup();};
$('tools-open').onclick=()=>$('tools-panel').showModal();
$('device-tools-open').onclick=()=>{$('tools-panel').close();$('flash-panel').showModal();$('device-advanced').open=true;};
$('welcome-start').onclick=()=>{
  panel.close();
  if(workshopReady(state))$('quick-build').click();
  else $('desktop').focus();
};
$('welcome-type').onclick=()=>{panel.close();$('text-build').click();};
panel.addEventListener('close',()=>{const key=dismissal();if(key)localStorage.setItem(key,'1');});
$('login-panel').addEventListener('close',refreshSetup);
// An instructor can finish enrollment in another window after this dialog closed.
window.addEventListener('focus',refreshSetup);
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refreshSetup();});
// Setup polling is limited to an open setup/sign-in panel. Normal game work is quiet.
setInterval(()=>{if(!document.hidden&&(panel.open||$('login-panel').open||setupPending(state)))refreshSetup();},5000);
refreshSetup();

let accountChannel=null;
function clearVoiceSession(){
  for(const key of ['quick-voice','quick-build-request:voice','quick-build-request:text'])sessionStorage.removeItem(key);
}
// Leave other open workshop tabs when this browser switches accounts.
// Navigation closes their desktop/microphone/serial streams without cancelling builds.
// Label the workstation without reading account identity or changing Codex.
fetch('/flash/instance.json',{cache:'no-store',credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(instance=>{
  if(typeof instance?.name!=='string'||!instance.name||instance.name.length>48)return;
  $('workshop-name').textContent=instance.name;
  $('workshop-signout').hidden=instance.gateway!==true;
  if(instance.gateway===true){
    accountChannel=new BroadcastChannel('workshop-account');
    accountChannel.onmessage=()=>{clearVoiceSession();window.location.replace('/_workshop/login');};
  }
  if(instance.name!=='Game workshop'){
    $('workshop-name').parentElement.dataset.workstation='true';
    document.title=`GameChangers AI · ${instance.name}`;
  }
}).catch(()=>{});

$('workshop-signout').onclick=async()=>{
  $('workshop-signout').disabled=true;
  try{
    const response=await fetch('/_workshop/logout',{method:'POST',headers:{'X-Workshop-Action':'1'},credentials:'same-origin'});
    if(!response.ok)throw Error('Could not sign out. Try again.');
    clearVoiceSession();accountChannel?.postMessage('changed');
    window.location.replace('/_workshop/login');
  }catch(error){$('quick-build-status').hidden=false;$('quick-build-status').textContent=error.message;}
  finally{$('workshop-signout').disabled=false;}
};
