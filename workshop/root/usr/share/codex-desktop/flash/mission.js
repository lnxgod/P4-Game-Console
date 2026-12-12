import {activeTutorial,lessonLabel,nextTutorial,currentIntent,createMissionState,planConfirmed,currentGuidedStep} from './kid/studio-model.js';
const $=id=>document.getElementById(id),panel=$('mission-panel');
let state=null,busy=false;const snapshots=createMissionState();
async function request(path,body,timeoutMs=8000){
 const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeoutMs);
 try{const response=await fetch('/flash/api/'+path,{cache:'no-store',signal:controller.signal,...(body!==undefined?{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)}:{})});const value=await response.json();if(!response.ok)throw Error(value.error||'The workshop needs another try.');return value;}
 finally{clearTimeout(timer);}
}
const steps={nickname:'What should we call you? A nickname is fine, or skip.',treasure:'What would you like the player to do?',theme:'What should your game world look and feel like?',title:'Give your game a name.',confirm:'Tell your game helper when your plan sounds right.',build:'Your helper will build and check the game.',play:'Your game is ready. Give it a try!',improve:'What would you like to change or add to your game?',complete:'You made a working game! Keep creating, or choose your next lesson.'};
function previewMode(){
 const intent=currentIntent(state),saved=state?.testsCurrent===true&&state.build?.status==='passed';
 const checked=saved&&(!intent?.execution||intent.execution.status==='passed'&&intent.execution.sourceHash===state.build.sourceHash);
 const recovered=saved&&state.recovery?.status==='passed'&&Boolean(state.recovery.id)&&state.recovery.id===state.build.recoveryId&&state.recovery.sourceHash===state.build.sourceHash;
 return checked||recovered?'preview':state?.recoveryAvailable===true?'restore':null;
}
function render(){
 if(!state)return;
 const lesson=activeTutorial(state),intent=currentIntent(state),execution=intent?.execution,savedCurrent=state.testsCurrent===true&&state.build?.status==='passed',current=savedCurrent&&(!intent||execution?.status==='passed'&&execution.sourceHash===state.build?.sourceHash)&&(lesson.kind!=='chapter'||state.chapterReady===true);
 const played=current&&state.playedHash===state.build?.sourceHash&&(lesson.kind!=='chapter'||lesson.playedSourceHash===state.build?.sourceHash);
 const upgraded=Boolean(state.choices.upgrade),done=lesson.kind==='chapter'?lesson.completed===true:Boolean(state.missionCompletedAt),next=nextTutorial(state);
 $('mission-title').textContent=lessonLabel(state)+(state.choices.title?' · '+state.choices.title:'');
 $('mission-details').textContent=intent?.description||[state.choices.treasure,state.choices.theme&&`${state.choices.theme} world`,upgraded&&state.choices.upgrade.replaceAll('-',' ')].filter(Boolean).join(' · ');
 $('mission-next').textContent=lesson.kind==='chapter'&&!current&&!['queued','building','checking','failed','interrupted'].includes(execution?.status||state.build?.status)?lesson.description:state.build?.status==='building'?'Your game is building. You can keep talking or end voice.':state.build?.status==='failed'?'The game needs a fix. Your helper can read the build log and try again.':state.build?.status==='interrupted'?'The build was interrupted. Continue with your helper to restart it.':steps[state.nextStep]||'Continue with your game helper.';
 $('mission-voice').textContent=state.threadId?'Continue with voice':'Start with voice';
 const recovered=state.recovery?.status==='passed'&&Boolean(state.recovery.id)&&state.recovery.id===state.build?.recoveryId&&state.recovery.sourceHash===state.build?.sourceHash&&savedCurrent;
 const recovering=state.recovery?.status==='checking',restore=previewMode()==='restore';
 $('mission-preview').hidden=!previewMode()||recovering||['queued','building','checking'].includes(execution?.status);$('mission-preview').textContent=restore?'Back to my working game':recovered?'Play my working game':'Try my game';
 $('mission-played').hidden=!current||played;
 $('mission-reflection').hidden=!played||Boolean(state.feedback);
 $('mission-next-actions').hidden=!done;
 $('mission-next-lesson').hidden=!next;$('mission-next-lesson').textContent=next?.kind==='chapter'?'Next: '+next.title:next?.id===5?'Create my own':'Next lesson';
 $('mission-next-lesson-note').hidden=state.destination!=='next-lesson';
 $('mission-next-lesson-note').textContent=next?.kind==='chapter'?'The next chapter grows this same game.':'Your guided game is saved. Create a new game or app with your helper.';
 const guidedStep=currentGuidedStep(state);
 $('mission-later').textContent=guidedStep?guidedStep.description:'Your creations stay saved in this Workshop.';
 $('mission-step-choose').parentElement.hidden=Boolean(guidedStep);

 const confirmed=planConfirmed(state),complete=[confirmed,current,played,done];
 const active=!confirmed?0:!current?1:!played?2:3;
 ['choose','build','play','upgrade'].forEach((name,i)=>{$(`mission-step-${name}`).classList.toggle('complete',complete[i]);$(`mission-step-${name}`).classList.toggle('current',!done&&active===i);});
 $('mission-hint').textContent=done?lessonLabel(state)+' complete! Your game and progress are saved.':lessonLabel(state)+': '+lesson.description+' Your progress saves here.';
}
async function refresh(){
 const ticket=snapshots.ticket();
 try{const value=await request('mission/status');if(snapshots.accept(value,ticket)){state=snapshots.current();render();}}
 catch(e){$('mission-next').textContent=e.name==='AbortError'?'Reconnecting to your mission… Your work is saved.':e.message;}
}
async function act(action,body={}){
 if(busy)return;busy=true;document.querySelectorAll('#mission-panel button').forEach(b=>b.disabled=true);
 const feedback=$('mission-feedback');feedback.dataset.preview='';feedback.classList.remove('error');feedback.textContent=action==='restore'?'Bringing back your working game and checking it…':'Saving…';
 try{
  const result=await request(action==='restore'?'tutorial/restore':`mission/${action}`,{...body,revision:state?.revision},action==='restore'?600000:20000);
  if(action==='preview'){
   if(result.opened===true){feedback.dataset.preview='opened';feedback.textContent='Your game opened. Close its window to return to your workshop.';panel.close();}
   else if(result.deferred===true){feedback.dataset.preview='deferred';feedback.textContent='Your game is ready for after your movement break. Stay here, or choose “I’m back” when you’re ready.';}
   else throw Error('Your game has not opened yet. Try Play again.');
  }else if(action==='restore'){
   const recovered=result.status?.recovery,build=result.status?.build;
   if(result.restored!==true||result.status?.testsCurrent!==true||recovered?.status!=='passed'||!recovered.id||recovered.id!==build?.recoveryId||recovered.sourceHash!==build?.sourceHash)throw Error('Your working game is restored but still needs a successful check before you play.');
   feedback.textContent='Your working game is back and checked. Your newer idea is still saved.';window.dispatchEvent(new Event('mission-opened'));
  }
  else feedback.textContent='Saved!';
  await refresh();if(action==='destination'&&body.value==='keep-building'){panel.close();$('quick-build').click();}
 }
 catch(e){feedback.classList.add('error');feedback.textContent=e.name==='AbortError'?'The workshop has not confirmed this yet. Your work is saved. Check its status before trying again.':e.message;await refresh();}
 finally{busy=false;document.querySelectorAll('#mission-panel button').forEach(b=>b.disabled=false);}
}
$('mission-open').onclick=()=>{panel.showModal();refresh();};
$('mission-voice').onclick=()=>{panel.close();$('quick-build').click();};
$('mission-keyboard').onclick=()=>{panel.close();$('text-build').click();};
$('mission-preview').onclick=()=>{const action=previewMode();if(action)act(action);};
$('mission-played').onclick=()=>act('played');
$('mission-keep').onclick=()=>act('destination',{value:'keep-building'});
$('mission-next-lesson').onclick=async()=>{
 const next=nextTutorial(state);if(busy||!state||!next)return;busy=true;snapshots.invalidate();
 try{const chapter=next.kind==='chapter',result=await request('tutorial/'+(chapter?'chapter':'select'),{...(chapter?{chapter:next.id}:{tutorialId:next.id}),revision:state.revision},30000);if(!snapshots.accept(result.status))throw Error('Your workshop changed. Please try again.');state=snapshots.current();render();$('mission-feedback').textContent=chapter?'Your next chapter is ready. Keep growing the same game.':'Your creation studio is ready.';panel.close();window.dispatchEvent(new Event('mission-opened'));}
 catch(e){$('mission-feedback').textContent=e.name==='AbortError'?'Checking which chapter is open… Your work is saved.':e.message;await refresh();}finally{busy=false;}
};
$('mission-reflection').onsubmit=e=>{e.preventDefault();act('reflect',{answer:$('mission-answer').value});};
setInterval(()=>{if(panel.open&&!document.hidden&&!busy)refresh();},5000);
window.addEventListener('focus',refresh);
window.addEventListener('mission-opened',refresh);
refresh();
