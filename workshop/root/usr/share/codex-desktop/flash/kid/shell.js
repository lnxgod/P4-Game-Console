import {workshopReady,setupPending} from '../setup-state.js';
import {workshopView,shouldRevealDesktop,canReturnToWorkshop,childDescription} from './view-model.js';
import {createStudio} from './studio.js';
import {workshopFlow} from './flow-model.js';
import {studioLocked,nextTutorial,createMissionState,lessonLabel,currentIntent,creationSwitchLocked,guidedSteps,currentGuidedStep} from './studio-model.js';
import {createArcade} from './arcade.js';
import {createQuestions} from './questions.js';
import {createSystemControls} from './system.js';
import {initDeviceSetup} from './device-setup.js';
import {createWorkshopVoice} from './workshop-voice.js';
import {createDeviceTest} from './device-test.js';
const $=id=>document.getElementById(id),shell=$('kid-shell'),desktop=$('desktop');
let mission=null,setup=null,child=true,busy=false,poll=null,openingIntent=false,previewIntent=false,activityAvailable=false;
let activity=null,activityTimer=null,setupTimer=null,studio=null,selectingTutorial=false,activitySequence=0;
const initialFrame=desktop,missionState=createMissionState();
let refreshController=null,newCreationRequestId=null;
const creationButtons=new Map();
let previewOpen=false,previewTimer=null,previewChecking=false,previewReturning=false,previewSequence=0;
let handoffSeen=null,arcade=null,questions=null,recoveryIntent=false;
let setupSequence=0, savingHelperMode=false;
let deviceTest=null;
const workshopVoice=createWorkshopVoice(document,workshopRequest,()=>mission,()=>refresh());
async function workshopRequest(path,{body,controller=new AbortController(),timeoutMs=8000}={}){
 const timer=setTimeout(function abortWorkshopRead(){controller.abort();},timeoutMs);
 try{
  const response=await fetch('/flash/api/'+path,{cache:'no-store',credentials:'same-origin',signal:controller.signal,...(body!==undefined?{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)}:{})});
  const value=await response.json();if(!response.ok)throw Object.assign(Error(value.error||'The workshop needs another try. Your work is saved.'),{status:response.status});return value;
 }finally{clearTimeout(timer);}
}
const breakPanel=$('kid-break');
function renderBreak(){
 const flow=workshopFlow(mission);
 breakPanel.hidden=Boolean(!flow||flow.handoff!=='done'||flow.observedPlayHash||flow.released&&!flow.failed&&!flow.previewError);
 if(breakPanel.hidden)return;
 $('kid-break-heading').textContent=flow.heading;$('kid-break-message').textContent=flow.message;
 $('kid-break-clock').textContent=flow.seconds&&!flow.failed&&!flow.previewError?flow.clock:'';
 $('kid-break-extend').hidden=flow.minutes===15||flow.failed||flow.previewError||!flow.seconds;
 $('kid-break-return').hidden=flow.failed||flow.previewError||!flow.seconds;
}
async function breakAction(action){
 const flow=workshopFlow(mission);if(!flow)return;
 try{const value=await workshopRequest('native/workflow',{body:{id:flow.id,action},timeoutMs:20000});acceptMutation(value);
 }catch(e){notice(e.name==='AbortError'?'Checking your break status…':e.message,true);refresh();}
}
$('kid-break-extend').onclick=()=>breakAction('extend');$('kid-break-return').onclick=()=>breakAction('return');
let breakTicks=0;
const breakTimer=setInterval(()=>{
 if(document.hidden)return;
 const flow=workshopFlow(mission);
 if(!flow||flow.released&&(previewOpen||arcade?.isOpen()))return;
 renderBreak();
 if(++breakTicks%3===0)refresh();
},1000);
function notice(text,error=false,source='operation'){$('kid-notice').dataset.source=source;if($('kid-notice').textContent!==(text||''))$('kid-notice').textContent=text||'';$('kid-notice').hidden=!text;$('kid-notice').dataset.error=String(error);}
function runtime(){
 const button=$('quick-build');
 // Native controls also disable this button while signed out. Only an actual
 // launch should block the instructor sign-in action. Older web controls still
 // signal a launch by disabling their button.
 const opening=button.dataset.launching===undefined?button.disabled:button.dataset.launching==='true';
 return {changingTutorial:selectingTutorial||recoveryIntent,opening,voice:!$('quick-build-stop').hidden,preview:previewOpen||arcade?.isOpen()===true,learnerPreview:previewOpen,arcade:arcade?.isOpen()===true,activityAvailable,requiresAttention:activity?.requiresAttention===true,busy:activity?.busy===true};}
function setView(kid,{focus=true}={}){
 child=kid;shell.hidden=!kid;$('kid-view').textContent=kid?'Instructor view ↗':'← Back to workshop';
 // The actual iframe stays mounted, at its original size, with its src and media untouched.
 for(const el of [$('desktop'),document.querySelector('body > header'),$('start-hint'),$('quick-build-status'),$('quick-loading')]){
  if(kid)el.setAttribute('aria-hidden','true');else el.removeAttribute('aria-hidden');
 }
 if(focus){if(kid&&studio?.isOpen())studio.focus();else(kid?$('kid-start'):$('kid-view')).focus();}
 if(kid){refresh();refreshSetup();render();}
 refreshPreview();
 if(kid)refreshActivity();
}
function legacy(id){const el=$(id);if(!el||el.disabled)return false;el.click();return true;}
function showDialog(id){legacy(id);}
function render(){
 if(recoveryIntent&&!$('mission-preview').disabled){recoveryIntent=false;const feedback=$('mission-feedback');notice(feedback.textContent,feedback.classList.contains('error'));}
 const rt=runtime(),view=workshopView(mission,setup,rt);
 const designLocked=selectingTutorial||studio?.isBusy()||arcade?.isBusy()||studioLocked(mission,rt)||rt.arcade||!view.ready;
 const picker=$('kid-helper-mode');
 const astraOption=$('kid-helper-astra');
 if(astraOption)astraOption.hidden=astraOption.disabled=mission?.astraUnlocked!==true;
 if(!savingHelperMode)picker.value=mission?.helperMode||'smarter';
 picker.disabled=!mission||savingHelperMode||selectingTutorial||rt.busy||rt.voice||openingIntent||studioLocked(mission,{...rt,opening:false});
 const nickname=mission?.choices?.nickname; $('kid-user').textContent=nickname&&nickname.toLowerCase()!=='skip'?`Hi, ${nickname}`:'My workshop';
 $('kid-headline').textContent=view.heading;$('kid-lead').textContent=view.lead;
 $('kid-start-label').textContent=recoveryIntent?'Checking your working game…':view.action;$('kid-start').disabled=sendingSavedPlan||savingHelperMode||recoveryIntent||view.disabled||rt.arcade||arcade?.isBusy()||(view.primary==='play'&&$('mission-preview').disabled);
 $('kid-start-icon').textContent=view.primary==='play'?'▶':view.primary==='voice'?'✦':'→';
 $('kid-talk').hidden=!view.ready||view.primary!=='play';$('kid-talk').disabled=savingHelperMode||$('quick-build').disabled||selectingTutorial||rt.arcade||arcade?.isBusy();
 $('kid-talk').textContent=view.primary==='play'?'Talk about my game':'Talk it through with voice';
 $('kid-own').hidden=!view.ready||view.primary==='chat';$('kid-own').disabled=designLocked;$('kid-own').textContent='Write my idea';
 $('kid-remix').hidden=!view.ready||view.primary==='chat';$('kid-remix').disabled=designLocked;
 $('kid-remix').textContent=view.playable?'Show me remix ideas':'Show me ideas';
 deviceTest?.render();
 renderTutorials(designLocked);
 renderCreations();
 arcade?.render();
 $('kid-type').textContent=view.playable?'Change it with the keyboard':'Use keyboard instead';
 $('kid-mic-hint').textContent=view.primary==='play'?'Voice starts only when you choose to talk. Your game is saved.':'Talking turns on your mic. You can mute or finish talking anytime.';
 $('kid-type').disabled=savingHelperMode||$('text-build').disabled||view.disabled||setup?.signedIn!==true||rt.arcade||arcade?.isBusy();
 $('kid-play').hidden=(!view.savedPlayable&&!view.restoreAvailable)||view.primary==='play';$('kid-play').textContent=view.restoreAvailable?'Back to my working game':view.playable?'Try my game ▶':'Play my working game ▶';$('kid-play').disabled=$('mission-preview').disabled||rt.arcade||arcade?.isBusy()||rt.voice||rt.busy;
 $('kid-recipe').hidden=!view.showRecipe;$('kid-game-name').textContent=mission?.choices?.title||'A game of your own';
 $('kid-treasure').textContent=view.treasure;$('kid-world').textContent=view.world;
 $('kid-first-recipe').hidden=view.tutorial.id!==1||(mission?.guidedChapter||1)!==1||Boolean(currentIntent(mission)?.description);
 $('kid-intent-description').hidden=!currentIntent(mission)?.description;$('kid-intent-description').textContent=currentIntent(mission)?.description||'';
 $('kid-game-label').textContent=lessonLabel(mission);
 $('kid-return-actions').hidden=!view.playable;
 $('kid-review-play').hidden=true;$('kid-keep-creating').disabled=designLocked;
 const next=nextTutorial(mission);$('kid-next-tutorial').hidden=!next;$('kid-next-tutorial').disabled=designLocked;
 $('kid-next-tutorial').textContent=next?(next.kind==='chapter'?'Next: '+next.title+' →':next.id===5?'Create my own →':'Next: '+next.title+' →'):'Next chapter →';
 $('kid-return-prompt').textContent=view.played&&mission?.guidedChapter===3&&view.tutorial.kind==='chapter'?'Show your game. What changed when you tried your rule?':view.played?'Your progress is saved. Keep creating!':'Play with the controls for a little while. Your workshop saves your progress automatically.';
 $('kid-progress').textContent='My progress';
 $('mission-panel').dataset.played=String(view.played);
 $('kid-shelf-title').textContent=view.saved?'My game':view.tutorial.id===5?'My own creation':'My first game';$('kid-saved-title').textContent=view.title;
 $('kid-game-description').textContent=view.building?'Building and checking your game…':view.playable?'Your checked game is ready to play.':view.saved?'Your game idea is saved. Keep creating together.':view.tutorial.description;
 $('kid-stages').hidden=Boolean(currentGuidedStep(mission));
 for(const item of $('kid-stages').children){
  const order=['choose','build','play','improve'],index=order.indexOf(item.dataset.stage),at=order.indexOf(view.stage);
  item.dataset.done=String(index<at);if(item.dataset.stage===view.stage)item.setAttribute('aria-current','step');else item.removeAttribute('aria-current');
 }
 const mic=$('mic-toggle').getAttribute('aria-pressed')==='true',sound=$('sound-toggle').getAttribute('aria-pressed')==='true';
 $('kid-mic-label').textContent=mic?'Mute mic':'Turn mic on';$('kid-mic').setAttribute('aria-pressed',String(mic));
 $('kid-mic').setAttribute('aria-label',mic?'Microphone on. Mute microphone':'Microphone off. Turn microphone on');
 $('kid-sound').textContent=sound?'Mute sound':'Turn sound on';$('kid-sound').setAttribute('aria-label',sound?'Sound on. Mute sound':'Sound off. Turn sound on');$('kid-sound').setAttribute('aria-pressed',String(sound));
 $('kid-end').hidden=!rt.voice;$('kid-end').disabled=$('quick-build-stop').disabled;
 const status=$('quick-build-status');
 if(!status.hidden&&status.classList.contains('error'))notice(status.textContent.startsWith('Microphone is off.')?'Your mic is paused. Tap Turn mic on when you’re ready to talk. Your game can keep building.':status.textContent,true,'legacy');
 else if($('kid-notice').dataset.source==='legacy')notice('');
 else if(openingIntent&&rt.opening)notice('Your helper is getting ready. We’ll open your game chat when it’s ready.');
 if(openingIntent&&!rt.opening){
  openingIntent=false;
  // Until a verified native attention feed is connected, fail open to Codex.
  // Never conceal an approval/sign-in/error behind a decorative screen.
  if(!rt.voice)setView(false);
  else refreshActivity();
 }
 if(previewIntent&&!$('mission-preview').disabled){
  previewIntent=false;
  const feedback=$('mission-feedback');
  if(feedback.classList.contains('error'))notice(feedback.textContent,true);
  else if(feedback.dataset.preview==='deferred'){notice(feedback.textContent);refresh();}
  else if(feedback.dataset.preview==='opened'){notice('');setView(false);}
 }
 if(studio)studio.render();
 renderBreak();
 clearTimeout(poll);if((view.pollMission||recoveryIntent)&&!document.hidden)poll=setTimeout(refresh,5000);
}
function invalidateMissionReads(){
 missionState.invalidate();
 refreshController?.abort();refreshController=null;busy=false;
}
function acceptMission(value,ticket=null){
 if(!missionState.accept(value,ticket))return false;
 const previous=mission;
 mission=missionState.current();
 const flow=workshopFlow(mission);
 if(flow?.handoff==='done'&&handoffSeen!==flow.id){
  handoffSeen=flow.id;
  const witnessed=previous?.threadId===mission.threadId&&previous?.learnerId===mission.learnerId&&
   (!previous.workshopFlow||previous.workshopFlow.id!==flow.id||previous.workshopFlow.handoff!=='done');
  if(witnessed||Date.now()/1000-flow.handedOffAt<20){
   window.dispatchEvent(new Event('workshop-design-finished'));
   if(activity?.blockingAttention!==true){
    setView(true,{focus:false});
    if(!breakPanel.hidden&&!previewOpen&&!arcade?.isOpen())breakPanel.scrollIntoView({block:'start'});
   }
  }
 }
 return true;
}
function acceptMutation(value){
 invalidateMissionReads();
 if(!acceptMission(value))throw Error('Your workshop changed while saving. Refreshing the current tutorial.');
 render();
}
async function refresh(){
 if(busy||selectingTutorial)return;
 busy=true;const controller=new AbortController(),ticket=missionState.ticket();refreshController=controller;
 let retry=false;
 try{
  const value=await workshopRequest('tutorials',{controller});
  if(refreshController!==controller)return;
  if(acceptMission(value,ticket)){if($('kid-notice').dataset.source==='network')notice('');}
  else retry=true;
 }catch(e){if(refreshController===controller){retry=true;notice(e.name==='AbortError'?'Reconnecting to your saved game… Your work is safe.':e.message,true,'network');}}
 finally{
  // A late old request must not clear the ownership/busy flag of a newer request.
  if(refreshController===controller){refreshController=null;busy=false;render();if(retry&&!document.hidden){clearTimeout(poll);poll=setTimeout(refresh,750);}}
 }
}
async function refreshActivity({timeoutMs=5000}={}){
 clearTimeout(activityTimer);const sequence=++activitySequence,wasBusy=activity?.busy===true;
 const controller=timeoutMs?new AbortController():null;
 const timeout=controller?setTimeout(function abortActivityRead(){controller.abort();},timeoutMs):null;
 try{const response=await fetch('/flash/api/workshop/activity',{cache:'no-store',...(controller?{signal:controller.signal}:{})});if(!response.ok)throw Error();const value=await response.json();if(sequence!==activitySequence)return;activity=value;activityAvailable=activity.available===true;}catch{if(sequence!==activitySequence)return;activity=null;activityAvailable=false;}finally{if(timeout!==null)clearTimeout(timeout);}
 if(activity?.providerSignInRequired===true&&setup?.providerSignInRequired!==true){
  ++setupSequence;clearTimeout(setupTimer);
  setup={...setup,signedIn:false,providerSignInRequired:true};
 }else if(activity?.providerSignInRequired===false&&setup?.providerSignInRequired===true){
  await refreshSetup();
  if(sequence!==activitySequence)return;
 }
 await questions?.refresh({autoOpen:()=>sequence===activitySequence&&child&&!runtime().voice&&!document.hidden,timeoutMs:timeoutMs||5000});
 if(sequence!==activitySequence)return;
 if(child&&shouldRevealDesktop(runtime(),activity,wasBusy)&&!questions?.handlesAttention()){notice('Your helper needs an instructor in the game chat.');setView(false);}
 if(wasBusy||activity?.busy)refresh();
 if(!document.hidden&&((child&&mission?.threadId)||runtime().voice||runtime().opening||activity?.busy||['queued','building','checking'].includes(mission?.intent?.execution?.status||mission?.build?.status)))activityTimer=setTimeout(refreshActivity,2000);
 render();
}
async function returnFromPreview(){
 // A confirmed close supersedes a delayed completion of the original Play request.
 previewIntent=false;
 if(previewReturning)return;previewReturning=true;
 try{
  // Leave the real app visible while a short-lived missing feed settles. Each
  // read is bounded; an approval or active voice/work must never be covered.
  for(let attempt=0;attempt<3;attempt++){
   await refreshActivity({timeoutMs:1000});
   if(previewOpen)return;
   const rt=runtime();
   if(rt.voice||rt.opening||rt.busy||activity?.blockingAttention===true){setView(false);notice('Your helper needs something in the game chat.');return;}
   if(canReturnToWorkshop(activity,rt)){notice('');setView(true);return;}
   const unknown=activity?.available!==true&&activity?.blockingAttention!==true&&!rt.voice&&!rt.opening&&!rt.busy;
   if(!unknown||attempt===2){setView(false);notice('Your helper needs something in the game chat.');return;}
   notice('Returning to your workshop…');
   await new Promise(resolve=>setTimeout(function retryPreviewReturn(){resolve();},200));
  }
 }finally{previewReturning=false;}
}
async function refreshPreview(){
 if(previewChecking)return;previewChecking=true;const sequence=previewSequence;
 clearTimeout(previewTimer);
 try{
  const value=await workshopRequest('workshop/preview');if(sequence!==previewSequence||typeof value.open!=='boolean')return;
  const opened=!previewOpen&&value.open===true,closed=previewOpen&&value.open===false;
  previewOpen=value.open===true;$('kid-close-game').hidden=!previewOpen;
  // A worker can open the native simulator without a browser Play click.
  // Reveal it once; later polls must not pull a child out of the workshop.
  if(opened&&child){notice('');setView(false);desktop.focus();}
  // The native X, the game's Home action, and the browser button share the same return path.
  if(closed)await returnFromPreview();
  if(opened||closed)render();
 }catch{}
 finally{
  previewChecking=false;
  if(!document.hidden)previewTimer=setTimeout(refreshPreview,previewOpen?500:2000);
 }
}
$('kid-close-game').onclick=async()=>{
 $('kid-close-game').disabled=true;
 try{
   await workshopRequest('workshop/close-preview',{body:{},timeoutMs:20000});
  previewSequence+=1;previewOpen=false;$('kid-close-game').hidden=true;
  await returnFromPreview();
 }catch(e){notice(e.name==='AbortError'?'The game has not confirmed closing. Use its Close button or wait for its status.':e.message,true);refreshPreview();}
 finally{$('kid-close-game').disabled=false;}
};
async function refreshSetup(){
 clearTimeout(setupTimer);const sequence=++setupSequence;
 try{const value=await workshopRequest('quick-build/status');if(sequence!==setupSequence)return;setup=value;if($('kid-notice').dataset.source==='readiness')notice('');}
 catch(e){if(sequence!==setupSequence)return;setup={...setup,nativeReady:false};notice(e.name==='AbortError'?'Your helper is reconnecting. Your work is saved.':e.message,true,'readiness');}
 finally{if(sequence===setupSequence){render();if(!document.hidden&&setupPending(setup))setupTimer=setTimeout(refreshSetup,2000);}}
}
$('kid-view').onclick=()=>setView(!child);
$('kid-bar').querySelector('a').onclick=e=>{e.preventDefault();setView(true);};
function startVoice(){
 if(recoveryIntent){notice('Your working game is being checked. One little moment.');return;}
 if(arcade?.isOpen()||arcade?.isBusy()){notice('Close the arcade game before talking with your helper.');setView(false);return;}
 if(setup?.signedIn===false){setView(false);showDialog('login-open');return;}
 if(!workshopReady(setup)){refreshSetup();return;}
 if(runtime().voice||activity?.busy||['queued','building','checking'].includes(mission?.intent?.execution?.status||mission?.build?.status)){setView(false);return;}
 if(setup?.workshopGameVoice===true){workshopVoice.open('voice');return;}
 notice('');openingIntent=true;
 // Close only our duplicate wrapper introduction. Never dismiss auth or approvals.
 if($('welcome-panel').open)$('welcome-panel').close();
 setView(false);
 if(!legacy('quick-build'))openingIntent=false;
 refreshActivity();
 render();
};
let sendingSavedPlan=false;
async function buildSavedPlan(){
 const view=workshopView(mission,setup,runtime());
 if(sendingSavedPlan||view.primary!=='saved-build')return;
 const idea=currentIntent(mission);
 sendingSavedPlan=true;
 $('kid-start').disabled=true;
 notice('Sending your saved idea to your game helper…');
 try{
  const result=await workshopRequest('tutorial/build',{body:{intentId:idea.id,revision:mission.revision,requestId:crypto.randomUUID()},timeoutMs:30000});
  if(currentIntent(mission)?.id===idea.id){
   acceptMutation(result.status);
   notice('Your game helper has your saved plan.');
  }
 }catch(error){notice(error.name==='AbortError'?'Checking whether your helper received your plan…':error.message,true);}
 finally{sendingSavedPlan=false;await refresh();await refreshActivity();}
}
$('kid-start').onclick=()=>{const view=workshopView(mission,setup,runtime());if(view.primary==='saved-build'){void buildSavedPlan();return;}if(view.primary==='play')startPreview();else if(view.primary==='chat')setView(false);else startVoice();};
$('kid-talk').onclick=startVoice;
$('kid-helper-mode').onchange=async event=>{
 if(!mission||savingHelperMode)return;
 const mode=event.target.value;
 savingHelperMode=true;render();
 try{
  const result=await workshopRequest('tutorial/helper-mode',{body:{mode,revision:mission.revision}});
  acceptMutation(result.status);
 }catch(error){
  notice(error.message,true);refresh();
 }finally{savingHelperMode=false;render();}
};
function startText(){if(arcade?.isOpen()||arcade?.isBusy()){notice('Close the arcade game before talking with your helper.');setView(false);return;}if(!workshopReady(setup)){refreshSetup();return;}if(setup?.workshopGameVoice===true){workshopVoice.open('text');return;}if($('welcome-panel').open)$('welcome-panel').close();setView(false);legacy('text-build');}
$('kid-type').onclick=startText;
$('kid-own').onclick=()=>studio.open('own');$('kid-remix').onclick=()=>studio.open('ideas');
$('kid-keep-creating').onclick=startVoice;
$('kid-new-creation').onclick=()=>changeCreation('new');
$('kid-another-creation').onclick=()=>changeCreation('new');
$('kid-review-play').onclick=()=>showDialog('mission-open');
$('kid-next-tutorial').onclick=()=>{const next=nextTutorial(mission);if(next)next.kind==='chapter'?selectChapter(next.id):selectTutorial(next.id);};
$('kid-mic').onclick=()=>legacy('mic-toggle');$('kid-sound').onclick=()=>legacy('sound-toggle');$('kid-end').onclick=()=>legacy('quick-build-stop');
$('kid-connect').onclick=()=>showDialog('map-open');$('kid-progress').onclick=()=>showDialog('mission-open');
function startPreview(){const view=workshopView(mission,setup);if(arcade?.isOpen()||arcade?.isBusy()||(!view.savedPlayable&&!view.restoreAvailable)||$('mission-preview').disabled)return;recoveryIntent=view.restoreAvailable;previewIntent=!recoveryIntent;notice(recoveryIntent?'Bringing back your working game and checking it…':'Opening your game…');if(!legacy('mission-preview')){previewIntent=false;recoveryIntent=false;}render();}
$('kid-play').onclick=startPreview;
// Coexist with the existing wrapper. Its real dialogs stay in the browser top layer.
const introObserver=new MutationObserver(()=>{if(child&&$('welcome-panel').open){$('welcome-panel').close();refreshSetup();}});
introObserver.observe($('welcome-panel'),{attributes:true,attributeFilter:['open']});
let renderQueued=false;const observer=new MutationObserver(()=>{if(!renderQueued){renderQueued=true;queueMicrotask(()=>{renderQueued=false;render();});}});
for(const id of ['quick-build','quick-build-stop','quick-build-status','mic-toggle','sound-toggle','mission-feedback','mission-preview'])observer.observe($(id),{attributes:true,childList:true,subtree:true});
window.addEventListener('mission-opened',()=>{refresh();refreshSetup();});
window.addEventListener('workshop-build-via-voice',()=>{
 if(activity?.blockingAttention!==true)setView(true,{focus:false});
 notice('Your helper started building your game. Watch here for Play my game.');
 void refreshActivity();
});
window.addEventListener('focus',()=>{refresh();refreshSetup();refreshPreview();refreshActivity();arcade?.refresh();});
document.addEventListener('visibilitychange',()=>{if(document.hidden){clearTimeout(poll);clearTimeout(activityTimer);clearTimeout(previewTimer);clearTimeout(setupTimer);arcade?.pause();}else{refresh();refreshSetup();refreshActivity();refreshPreview();arcade?.refresh();}});
window.addEventListener('keydown',event=>{
 if(event.key!=='Tab'||!child||document.querySelector('dialog[open]'))return;
 const controls=[...document.querySelectorAll('#kid-bar a,#kid-bar button,#kid-shell button,#kid-shell textarea,#kid-shell input,#kid-shell select,#kid-shell summary')].filter(el=>!el.disabled&&el.getClientRects().length);
 const first=controls[0],last=controls.at(-1);
 if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
 else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
});
// Label the wrapper's close buttons without changing native Codex or its dialogs.
for(const button of document.querySelectorAll('body > dialog button.close'))button.textContent='× Close';
$('mission-panel').addEventListener('close',refresh);
$('mission-panel').querySelector(':scope > p').textContent='Try your game. Then choose what you’d like to do next.';
$('mission-keep').textContent='Keep working on my game';
const missionNewCreation=document.createElement('button');missionNewCreation.id='mission-new-creation';missionNewCreation.type='button';missionNewCreation.textContent='Make another creation';missionNewCreation.hidden=true;
missionNewCreation.onclick=()=>changeCreation('new');$('mission-next-actions').querySelector('.actions').append(missionNewCreation);
const note=document.createElement('details'),noteTitle=document.createElement('summary');
note.id='kid-note';noteTitle.textContent='Save an idea for later (optional)';
$('mission-reflection').before(note);note.append(noteTitle,$('mission-reflection'));

function selectSessionStep(id){
 const step=guidedSteps(mission).find(item=>item.id===id);
 if(!step?.unlocked)return;
 if(step.chapterId!==mission.guidedChapter)return selectChapter(step.chapterId);
 const target=step.id===1 && step.completed && !$('kid-recipe').hidden ? $('kid-recipe') : $('kid-start');
 target.scrollIntoView({block:'center'});
 if(target===$('kid-start'))target.focus({preventScroll:true});
}
function renderCourseButtons(target,items,{locked,kind}){
 const host=$(target),valid=new Set(items.map(item=>String(item.id)));
 for(const old of host.querySelectorAll('button'))if(!valid.has(old.dataset.entry))old.remove();
 for(const item of items){
  let button=host.querySelector('[data-entry="'+item.id+'"]');
  if(!button){button=document.createElement('button');button.type='button';button.dataset.entry=String(item.id);const strong=document.createElement('strong'),text=document.createElement('span');button.append(strong,text);button.onclick=()=>kind==='step'?selectSessionStep(item.id):kind==='chapter'?selectChapter(item.id):selectTutorial(item.id);host.append(button);}
  const name=kind==='step'?'Step '+item.id+' · '+item.minutes.join('–')+' min':kind==='chapter'?'Chapter '+item.id:kind==='legacy'?'Saved game':item.id===1?'My first game':item.id===5?'Create my own':'Tutorial '+item.id;
  button.querySelector('strong').textContent=(item.completed?'✓ ':!item.unlocked?'Locked · ':'')+name;
  button.querySelector('span').textContent=kind==='experience'?(item.id===1?'Make one game in five steps':item.unlocked?'Your ideas. Games or apps.':'Finish your five steps to unlock'):item.title;
  button.disabled=locked||!item.unlocked;
  button.title=kind==='step'?item.minutes.join('–')+' min · '+item.description:item.unlocked?childDescription(item):'Finish the earlier step to unlock this one.';
  if(item.active)button.setAttribute('aria-current','step');else button.removeAttribute('aria-current');
 }
}
function renderTutorials(locked){
 const course=mission?.course;if(!course)return;
 const modern=course.schemaVersion===2,chapters=course.guidedChapters||[],older=course.savedAdventures||[];
 const steps=guidedSteps(mission),current=steps.find(step=>step.active);
 $('kid-course-progress').textContent=steps.length && mission.tutorialId===1 ? steps.filter(step=>step.completed).length+' of 5 steps complete · 60–90 minutes' : course.completedCount+' checkpoints complete';
 $('kid-tutorial-lock-note').hidden=!locked||!workshopView(mission,setup,runtime()).ready;
 renderCourseButtons('kid-tutorial-list',course.tutorials,{locked,kind:modern?'experience':'tutorial'});
 $('kid-guided-chapters').hidden=!modern||mission.tutorialId!==1;
 $('kid-chapter-note').hidden=!current || $('kid-lead').textContent===current.description;
 if(modern)renderCourseButtons('kid-guided-chapters',steps.length?steps:chapters,{locked,kind:steps.length?'step':'chapter'});
 if(current)$('kid-chapter-note').textContent=current.description;
 $('kid-saved-adventures').hidden=!older.length;
 renderCourseButtons('kid-saved-list',older,{locked,kind:'legacy'});
}
function creationsLocked({ignoreArcadeAction=false}={}){return selectingTutorial||studio?.isBusy()||(!ignoreArcadeAction&&arcade?.isBusy())||!workshopReady(setup)||creationSwitchLocked(mission,runtime());}
function renderCreations(){
 const course=mission?.course,items=course?.studioCreations;
 const supported=Array.isArray(items)&&course.tutorials?.find(item=>item.id===5)?.unlocked===true;
 const locked=creationsLocked();
 $('kid-creations').hidden=!supported;
 $('kid-new-creation').disabled=locked;
 $('kid-another-creation').hidden=!supported||mission?.tutorialId!==5;
 $('kid-another-creation').disabled=locked;
 missionNewCreation.hidden=!supported||mission?.tutorialId!==5;missionNewCreation.disabled=locked;
 if(!supported)return;
 $('kid-creations-note').textContent=items.length?'Open something you made, or start a new idea. Your other creations stay saved.':'Your first game stays saved. What would you like to make next?';
 $('kid-creation-lock-note').hidden=!locked||!workshopReady(setup);
 const host=$('kid-creation-list'),ids=new Set(items.map(item=>item.id));
 for(const [id,button] of creationButtons){if(!ids.has(id)){button.remove();creationButtons.delete(id);}}
 for(const item of items){
  let button=creationButtons.get(item.id);
  if(!button){button=document.createElement('button');button.type='button';const name=document.createElement('strong'),detail=document.createElement('span');button.append(name,detail);button.onclick=()=>changeCreation('select',item.id);host.append(button);creationButtons.set(item.id,button);}
  button.querySelector('strong').textContent=item.title||'My Creation';
  button.querySelector('span').textContent=item.active?'Open now':item.completed?'Played · keep creating':item.hasGame?'Saved creation':'Idea in progress';
  button.disabled=locked||item.active===true;
  if(item.active)button.setAttribute('aria-current','true');else button.removeAttribute('aria-current');
 }
}
async function changeCreation(action,creationId=null,remixRequestId=null){
 if(creationsLocked({ignoreArcadeAction:action==='remix'})||!Array.isArray(mission?.course?.studioCreations))return false;
 if(action==='select'&&!mission.course.studioCreations.some(item=>item.id===creationId&&!item.active))return false;
 selectingTutorial=true;activitySequence+=1;invalidateMissionReads();render();
 if(action==='new')newCreationRequestId||=crypto.randomUUID();
 try{
  const body=action==='new'?{requestId:newCreationRequestId}:action==='remix'?{foundationId:creationId,requestId:remixRequestId}:{creationId};
  const value=await workshopRequest('studio/'+action,{body:{...body,revision:mission.revision},timeoutMs:30000});
  acceptMutation(value.status);studio.close();
  if(action==='new')newCreationRequestId=null;
  if($('mission-panel').open)$('mission-panel').close();
  const receipt=value.status.studioRequest;
  const selected=action==='select'||receipt?.selected===true&&value.status.tutorialId===5&&value.status.studioCreationId===receipt.creationId;
  notice(selected?'':'That creation is already saved. Choose it from My creations when you’re ready.');
  window.dispatchEvent(new Event('mission-opened'));
  selectingTutorial=false;render();
  // Choosing a creation never opens the mic. Its next explicit action starts
  // the guided helper; the idea form remains an optional secondary action.
  $('kid-start').focus({preventScroll:true});
  return true;
 }catch(e){const message=e.name==='AbortError'?'Checking which creation is open… Your work is saved.':e.message;notice(message,true);if($('mission-panel').open)$('mission-feedback').textContent=message;}
 finally{selectingTutorial=false;render();await refresh();await refreshActivity();}
}
async function selectCourse(action,body){
 if(selectingTutorial||studio?.isBusy()||arcade?.isBusy()||arcade?.isOpen()||studioLocked(mission,runtime()))return;
 selectingTutorial=true;activitySequence+=1;invalidateMissionReads();render();
 try{
  const value=await workshopRequest('tutorial/'+action,{body:{...body,revision:mission?.revision},timeoutMs:30000});
  acceptMutation(value.status);studio.close();notice('');window.dispatchEvent(new Event('mission-opened'));
  $('kid-start').focus({preventScroll:true});
 }catch(e){notice(e.name==='AbortError'?'Checking your current chapter… Your work is saved.':e.message,true);}
 finally{selectingTutorial=false;render();await refresh();await refreshActivity();}
}
function selectTutorial(tutorialId){if(tutorialId!==mission?.tutorialId)return selectCourse('select',{tutorialId});}
function selectChapter(chapter){if(chapter!==mission?.guidedChapter)return selectCourse('chapter',{chapter});}
studio=createStudio({mission:()=>mission,runtime,setup:()=>setup,update:acceptMutation,refresh,notice,startVoice,startText,onChange:()=>{},onBuild:(_result,{pauseMic}={})=>{if(pauseMic&&$('mic-toggle').getAttribute('aria-pressed')==='true'){legacy('mic-toggle');notice('Your plan is saved and building. Your mic is paused for your movement break. Turn it on whenever you want to talk again.');}refreshActivity();refresh();}});
async function returnFromArcade(){
 // The helper may replace a demo with the child's checked game. Never cover it.
 try{const value=await workshopRequest('workshop/preview');if(value.open!==false){setView(false);refreshPreview();return;}}
 catch{setView(false);return;}
 await refreshActivity({timeoutMs:1000});
 const rt=runtime();
 if(previewOpen||rt.voice||rt.opening||activity?.blockingAttention===true||!canReturnToWorkshop(activity,rt)){setView(false);return;}
 notice('');setView(true);
}
let remixStorage=null;try{remixStorage=window.sessionStorage;}catch{}
arcade=createArcade({document,fetch,schedule:setTimeout,cancel:clearTimeout,storage:remixStorage,
 getContext:()=>({ready:workshopReady(setup),runtime:runtime(),creationLocked:creationsLocked()}),
 onOpen:()=>{setView(false);desktop.focus();},onClose:returnFromArcade,
 onRemix:(id,requestId)=>changeCreation('remix',id,requestId),notice,onChange:render});
$('kid-user').textContent='My workshop';
questions=createQuestions({document,fetch,onInstructor:()=>{setView(false);legacy('login-desktop');},onChange:()=>{}});
const systemControls=createSystemControls({document,fetch});
let deviceSetup=null;initDeviceSetup().then(controller=>{deviceSetup=controller;if(controller){deviceTest=createDeviceTest(document,workshopRequest,()=>mission);deviceTest.render();}});
setView(true,{focus:false});
arcade.refresh();
// An invariant check catches accidental iframe replacement during future changes.
window.addEventListener('pagehide',()=>{arcade?.destroy();questions?.destroy();systemControls.destroy();deviceSetup?.destroy();clearInterval(breakTimer);refreshController?.abort();clearTimeout(poll);clearTimeout(previewTimer);clearTimeout(activityTimer);clearTimeout(setupTimer);observer.disconnect();introObserver.disconnect();});
if(desktop!==initialFrame)throw Error('The existing desktop must stay mounted.');
