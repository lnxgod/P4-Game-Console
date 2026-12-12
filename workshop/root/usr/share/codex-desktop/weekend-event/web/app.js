import {showPoster} from './poster.js';
import {openCall} from './call.js';
import {install} from './connect.js';
import {openIdeaPanel} from './open-idea.js';
import {handheldResults} from './handheld-result.js';
const byId = id => document.getElementById(id);
const panels = ['handheld-result','intro','calling','making','ready','retry-build','open-idea'];
const target=byId('target');
let activeCall=null,voiceDraft=null,current=null,fileUrl=null;
let versions=[];

const preset=new URLSearchParams(location.search).get('target');
if (['core2','p4','s3'].includes(preset)) target.value=preset;
function status(text) { byId('status').textContent=text; }
function show(id) { for(const name of panels) byId(name).hidden=name!==id; status(''); }
const results=handheldResults({
  show,poster:title=>showPoster(null,title),
  iterate:(reference,parent)=>beginCall(null,null,{reference,parent}),
  newGame:consoleTarget=>{
    const previous=ideas.saved(consoleTarget);
    if(previous){ideas.render(previous,'',false);ideas.newGame();}
    else{showPoster();show('intro');byId('start').focus();}
    void results.library(consoleTarget);
  }
});
const ideas=openIdeaPanel({
  handheldReady:ref=>results.enter(ref),
  resume:original=>beginCall(current,original),
  reopen:displayIdea,
  leave:()=>{current=null;voiceDraft=null;results.forget(target.value);showPoster();show('intro');byId('start').focus();void results.library(target.value);}
});
function displayIdea(brief,message){
  showPoster(null,brief.title);show('open-idea');ideas.render(brief,message);
}
function beginCall(source,original=null,iteration=null){
  if(activeCall)return;
  voiceDraft=null;
  const consoleTarget=iteration?.reference.target||original?.target||source?.game.design.target||target.value;
  const callId=crypto.randomUUID?.();
  const draft={callId,target:consoleTarget,idea:original?.idea||'',twist:original?.twist||''};
  if(iteration)draft.parent=iteration.parent;
  if(source && !original){
    const {title,game,theme,power,seed,target}=source.game.design;
    const recipe={title,game,theme,power,seed,target};
    if(target==='p4' && source.game.design.sound)recipe.sound=source.game.design.sound;
    draft.remix={recipe,...source.brief};
  }
  const prior=original?null:source;
  showPoster(prior?.game.design,original?.title || (prior?label(prior):''));
  show('calling');
  byId('call-title').textContent=iteration?(iteration.parent.mode==='features'?'Add features to ':'Remix ')+iteration.reference.title:source?'Change '+label(source):'Your game helper';
  byId('call-title').focus();
  activeCall=openCall(draft,{
    state:message=>{byId('call-state').textContent=message;},
    complete:finished,
    openIdea:finished,
    closed:message=>{
      activeCall=null;
      if(iteration){results.enter(iteration.reference,message);return;}
      if(original){displayIdea(original,message);return;}
      show(source?'ready':'intro');
      const retry=byId(source?'change-game':'start');
      retry.textContent='Call my helper again';status(message);retry.focus();
    }
  });
  function finished(design){
    activeCall=null;
    displayIdea({callId,target:consoleTarget,...design});
    if(['core2','p4'].includes(consoleTarget))ideas.followConfirmed();
  }
}
byId('start').onclick=()=>beginCall(null);
byId('new-interview').onclick=byId('change-game').onclick=()=>beginCall(current);
byId('back-to-game').onclick=()=>{if(current)displayGame(current);};
byId('end').onclick=()=>activeCall?.end();
byId('finish-plan').onclick=()=>activeCall?.finishPlan();
byId('mute').onclick=()=>activeCall?.toggleMute();
function label(entry){
  return entry.version===1?entry.game.design.title:entry.game.design.title+' · Version '+entry.version;
}
function displayGame(entry){
    current=entry;
    const {game,bytes}=entry;
    if(fileUrl)URL.revokeObjectURL(fileUrl);
    fileUrl=URL.createObjectURL(new Blob([bytes],{type:'application/octet-stream'}));
    byId('download').href=fileUrl;byId('download').download=game.filename;
    const others=versions.filter(item=>item!==entry);
    byId('versions').hidden=!others.length;
    byId('version-buttons').replaceChildren(...others.map(item=>{
      const button=document.createElement('button');button.type='button';
      button.textContent=label(item);button.onclick=()=>displayGame(item);return button;
    }));
    byId('change-game').textContent='Change my game';
    const d=game.design;const place={space:'space',ocean:'the ocean',garden:'the garden'}[d.theme];
    byId('title').textContent=label(entry);
    const mission=d.game==='rally'?'Can you beat the other three drivers?':'Can you clear all three waves?';
    byId('summary').textContent=`${d.game==='rally'?'Race':'Fly patrol'} through ${place} with your ${d.power}. ${mission}`;
    byId('playtest-question').textContent=d.target==='p4'
      ? 'After a round, what would you change about the way it looks, sounds, or plays?'
      : 'After a round, what would you change about the world or how it plays?';
    const device = {p4:'Tab5',core2:'Core2',s3:'CoreS3'}[d.target];
    byId('install').textContent=`Send to ${device} via USB`;
    byId('install').hidden=!navigator.serial;
    byId('hint').textContent={
      p4:'Connect the Tab5 by USB, or save the file to GAMES on its SD card. Open Games and choose your title.',
      core2:'Open Games on the Core2 and connect its USB data cable. After sending, pick your title and press A. Hold Select to return to Games.',
      s3:'Connect the event-ready CoreS3 with a USB data cable. Your game opens on its screen.'
    }[d.target];
    if(!navigator.serial && d.target!=='p4')
      byId('hint').textContent=`Open this activity in Chromium on the laptop to send your game to the ${device}, or save the game file.`;
    showPoster(d,label(entry));show('ready');byId('title').focus();
}
byId('install').onclick=async()=>{
  const {game,bytes}=current;
  byId('install').disabled=byId('again').disabled=byId('change-game').disabled=true;byId('versions').inert=true;
  try {const port=await navigator.serial.requestPort();status('Connecting to your console…');status(await install(port,game,bytes,status));}
  catch(error){status(error.name==='NotFoundError'?'Choose your console when you’re ready.':error.message);}
  finally {byId('install').disabled=byId('again').disabled=byId('change-game').disabled=false;byId('versions').inert=false;}
};
byId('again').onclick=()=>{voiceDraft=null;byId('start').textContent='Talk to my agent';current=null;versions=[];byId('version-buttons').replaceChildren();if(fileUrl)URL.revokeObjectURL(fileUrl);fileUrl=null;byId('download').removeAttribute('href');showPoster();show('intro');byId('start').focus();};

void results.library(target.value);ideas.shelf(target.value);
const result=results.saved(target.value);
const savedIdea=ideas.saved(target.value);
const fresh=new URLSearchParams(location.search).get('new')==='1';
if(fresh)results.forget(target.value);
if(!fresh && result)results.enter(result);
else if(savedIdea){
  if(fresh){
    show('open-idea');ideas.render(savedIdea,'',false);ideas.newGame();
  }else displayIdea(savedIdea);
}
if(new URLSearchParams(location.search).has('new')){
  const clean=new URL(location.href);clean.searchParams.delete('new');history.replaceState(null,'',clean);
}
target.onchange=()=>{void results.library(target.value);ideas.shelf(target.value);const saved=ideas.saved(target.value);if(saved)displayIdea(saved);};
function targetHint(){
  status(target.value==='s3'?'You can save your CoreS3 idea here. Choose Core2 or Tab5 to build a new handheld game.':'');
}
target.addEventListener('change',()=>{if(!byId('intro').hidden)targetHint();});
if(!byId('intro').hidden)targetHint();
target.disabled=false;byId('start').disabled=false;
