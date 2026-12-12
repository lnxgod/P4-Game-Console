import {openCall} from '/call.js';
import {showPoster} from '/poster.js';
import {drawnSprite,mountArcade} from '/play/arcade.js';
import {openIdeaPanel} from '/open-idea.js';
const el=id=>document.getElementById(id);
const freshDesignTip=el('design-tip').textContent;
const shelfKey='gcai.weekend.laptop.games.v1';
let playing,currentGame,spokenPlan,remixSource,pending=false,conversation=null;
let temporaryShelf=[];
function playable(recipe){
  if(!recipe || typeof recipe.title!=='string')return false;
  if(recipe.game==='original')return typeof recipe.source==='string' && recipe.source.length>0;
  if(recipe.game==='blocks')return Boolean(recipe.puzzle);
  return ['patrol','rally'].includes(recipe.game) && Array.isArray(recipe.chapters) && recipe.chapters.length===3;
}
function localShelf(){
  let items=[];
  try{
    const stored=JSON.parse(localStorage.getItem(shelfKey)||'[]');
    if(Array.isArray(stored))items=stored;
  }catch{}
  const pendingIds=new Set(temporaryShelf.map(game=>game.id));
  return [...temporaryShelf,...items.filter(game=>!pendingIds.has(game?.id))]
    .filter(item=>playable(item?.recipe)).slice(0,12);
}
function save(game){
  const wasLegacy=!game.id;
  game.id??=crypto.randomUUID();
  const same=old=>old.id===game.id || (wasLegacy && !old.id && JSON.stringify(old.recipe)===JSON.stringify(game.recipe));
  const previous=localShelf(),existing=previous.find(same);
  if(existing){game.store??=existing.store;game.played ||= existing.played;}
  const list=[game,...previous.filter(old=>!same(old))].slice(0,12);
  try{
    localStorage.setItem(shelfKey,JSON.stringify(list));
    temporaryShelf=[];return true;
  }catch{
    temporaryShelf=list;return false;
  }
}
function gameLabel(game){
  return game.version>1?game.recipe.title+' · Version '+game.version:game.recipe.title;
}
function gameButton(game){
  const button=document.createElement('button');
  button.type='button';button.textContent=gameLabel(game);button.onclick=()=>openGame(game,true);
  return button;
}
function series(game){return game.seriesId||game.id;}
function library(){
  const items=localShelf();
  el('shelf').hidden=!items.length;
  el('library').replaceChildren(...items.map(gameButton));
}
function openGame(game,saved){
  if(playing) playing.destroy();
  if(!game.id)saved=save(game);
  currentGame=game;remixSource=null;spokenPlan=null;
  const others=localShelf().filter(item=>item.id!==game.id && series(item)===series(game));
  el('version-buttons').replaceChildren(...others.map(gameButton));
  el('versions').hidden=!others.length;
  el('share-status').textContent='';
  el('share-controls').hidden=!game.played;
  el('share-game').disabled=false;
  el('designer').hidden=true;el('player-screen').hidden=false;
  const recipe=game.recipe,a=game.author;
  el('game-name').textContent=gameLabel(game);
  const credit=a?.model
    ? `AI game · ${a.model} · ${(a.elapsedMs/1000).toFixed(1)} seconds`:'Local starter';
  el('credit').textContent=game.creatorFirstName?'By '+game.creatorFirstName+' · '+credit:credit;
  el('reflection').textContent=(['blocks','original'].includes(recipe.game)?'What would you change about the way it looks, sounds, or plays?':recipe.power==='boost'?'Where did the extra speed help?':'What happened when you used your shield?')+(saved?'':' This browser could not save the game.');
  playing=mountArcade(el('game-area'),recipe,{onChange:changeGame,onStart(){
    if(game.played)return;
    game.played=true;save(game);el('share-controls').hidden=false;
  }});
  window.scrollTo(0,0);
}
el('share-game').onclick=async()=>{
  const game=currentGame;
  if(!game?.played || el('share-game').disabled)return;
  el('share-game').disabled=true;
  el('share-status').textContent='Sharing your game…';
  try{
    if(!game.store){
      const prior=localShelf().find(item=>item.id===game.id && item.store);
      game.store=prior?.store || {project:crypto.randomUUID().replaceAll('-',''),share:crypto.randomUUID().replaceAll('-','')};
      save(game);
    }
    const response=await fetch('/api/share-browser',{
      method:'POST',headers:{'Content-Type':'application/json','X-Weekend-Action':'1'},
      body:JSON.stringify({project:game.store.project,share:game.store.share,recipe:game.recipe,description:''}),
      signal:AbortSignal.timeout(25000)
    });
    const result=await response.json();
    if(!response.ok)throw Error(result.error || 'Your game is saved here. Try sharing again.');
    if(currentGame===game)el('share-status').textContent='Shared! Your classmates can play it in the class store.';
  }catch(error){
    if(currentGame===game){
      el('share-status').textContent=error.name==='TimeoutError'?'The class store took too long. Try sharing again.':error.message;
      el('share-game').disabled=false;
    }
  }
};
function preview(source=null,title=''){
  const recipe=source?.recipe;
  const sprite=recipe?.game==='blocks'?drawnSprite(recipe.sprite):null;
  showPoster(recipe,title || (source?gameLabel(source):''),sprite);
}
function lock(value){
  pending=value;
  el('call-agent').disabled=el('retry').disabled=value;
  el('library').inert=value;
}
const buildHeaders={'Content-Type':'application/json','X-Weekend-Action':'1'};
const stages={
  opening:'Sending your plan to Codex…',designing:'Codex is writing your game.',
  testing:'Playing a test round.',reviewing:'Checking the game against your idea.',
  improving:'Codex is improving the game.',ready:'Saving your game…'
};
function trackBuild(callId,resumeSince){
  let active=true,nextCheck,joined=false;
  let started=performance.now()-Math.max(0,Date.now()-(resumeSince||Date.now()));
  const time=el('build-clock'),label=el('build-stage');
  function tick(){
    const seconds=Math.max(0,Math.floor((performance.now()-started)/1000));
    time.textContent=Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0');
    time.dateTime='PT'+seconds+'S';
  }
  function show(info){
    if(!active)return;
    if(Object.hasOwn(stages,info.phase)&&label.textContent!==stages[info.phase])
      label.textContent=stages[info.phase];
    if(Number.isSafeInteger(info.elapsedMs)&&info.elapsedMs>=0){
      started=performance.now()-info.elapsedMs;tick();
    }
  }
  async function watch(){
    try{
      const resp=await fetch('/api/laptop-game/status',{method:'POST',headers:buildHeaders,
        body:JSON.stringify({callId}),signal:AbortSignal.timeout(4000)});
      if(resp.ok){
        const info=await resp.json();
        show(info);
        return info.phase!=='ready'&&info.phase!=='unknown';
      }
    }catch{} // On a rejoin, fall back to the verified receipt if progress is unavailable.
    return false;
  }
  async function poll(){
    await watch();
    if(active&&!joined)nextCheck=setTimeout(poll,2500);
  }
  label.textContent=resumeSince?'Finding your game…':stages.opening;
  el('build-progress').hidden=false;
  tick();
  const clock=setInterval(tick,1000);
  if(callId&&!resumeSince)nextCheck=setTimeout(poll,1000);
  return {async join(info,signal){
    joined=true;show(info);
    clearTimeout(nextCheck);
    do{
      await new Promise(resolve=>setTimeout(resolve,2500));
      signal.throwIfAborted();
    }while(await watch());
  },stop(){
    active=false;clearTimeout(nextCheck);clearInterval(clock);
    el('build-progress').hidden=true;
  }};
}
async function build(resumeSince=0){
  if(pending || !spokenPlan) return;
  let expired=false;
  el('retry').hidden=false;
  lock(true);
  el('retry-build').hidden=true;el('back-to-game').hidden=true;
  el('how-to-design').hidden=true;
  el('status').textContent='';
  const progress=trackBuild(spokenPlan.callId,resumeSince);
  try{
    const signal=AbortSignal.timeout(spokenPlan.mode==='custom'?240000:165000);
    let resume=Boolean(resumeSince),resp,result;
    do{
      // Refreshing a build can collect the verified result, never start another writer.
      resp=await fetch('/api/laptop-game',{method:'POST',
        headers:resume?{...buildHeaders,'X-Weekend-Resume':'1'}:buildHeaders,
        body:JSON.stringify({mode:'ai',...spokenPlan}),signal});
      result=await resp.json();
      if(resp.status===202){
        resume=true;
        await progress.join(result,signal);
      }
    }while(resp.status===202);
    if(!resp.ok){
      expired=resp.status===409;
      throw Error(result.error||'Please try your game again.');
    }
    if(!playable(result.recipe) || (spokenPlan.mode==='custom' && result.recipe.game!=='original'))
      throw Error('The builder couldn’t deliver the game you described. Your idea is saved here.');
    result.id=spokenPlan.callId||crypto.randomUUID();
    result.brief={idea:spokenPlan.idea,twist:spokenPlan.twist};
    if(remixSource){
      result.seriesId=series(remixSource);
      const earlier=localShelf().filter(g=>series(g)===result.seriesId && g.id!==result.id);
      result.version=1+Math.max(remixSource.version||1,...earlier.map(g=>g.version||1));
    }
    const saved=save(result);ideas.removeBuilt('laptop',spokenPlan.callId);
    el('status').textContent='';openGame(result,saved);
  }catch(error){
    if(spokenPlan.mode==='custom'){
      displayIdea({...spokenPlan,target:'laptop',parentId:remixSource?.id,expired},error.name==='TimeoutError'?'Your game took too long. Try the build again.':error.message);
      return;
    }
    el('retry-build').hidden=false;el('back-to-game').hidden=!remixSource;
    el('retry').hidden=expired;
    if(expired)el('new-interview').focus();
    el('status').textContent=error.name==='TimeoutError'?'Your game took too long. Try the build again.':error.message;
  }
  finally{progress.stop();lock(false);}
}
el('retry').onclick=()=>build();
el('next-player').onclick=()=>{
  playing?.destroy();playing=null;currentGame=null;remixSource=null;el('game-area').replaceChildren();spokenPlan=null;
  prepareDesigner();
  el('player-screen').hidden=true;el('designer').hidden=false;
  el('how-to-design').hidden=false;el('retry-build').hidden=true;
  el('call-agent').textContent='Talk to my agent';el('status').textContent='';
  library();el('call-agent').focus();
};
library();

function prepareDesigner(){
  preview(remixSource);
  el('design-tip').hidden=false;
  el('design-title').textContent=remixSource?'Change your game.':'Make your arcade game.';
  el('design-tip').textContent=remixSource
    ? 'What would you change about the way '+gameLabel(remixSource)+' looks, sounds, or plays? You can play both versions.'
    : freshDesignTip;
  el('call-title').textContent=remixSource?'Change '+gameLabel(remixSource):'Your game helper';
  el('new-interview').textContent=remixSource?'Tell my helper again':'Start a new interview';
  el('back-to-game').hidden=!remixSource;
}
function changeGame(){
  if(pending || conversation || !currentGame)return;
  remixSource=currentGame;
  playing?.destroy();playing=null;
  el('game-area').replaceChildren();
  el('player-screen').hidden=true;el('designer').hidden=false;
  el('shelf').hidden=true;
  prepareDesigner();beginCall();
}
el('change-game').onclick=changeGame;
el('back-to-game').onclick=()=>{if(remixSource && !pending && !conversation)openGame(remixSource,true);};
const ideas=openIdeaPanel({
  resume:original=>beginCall(original),make:buildOriginal,reopen:displayIdea,
  leave:()=>{el('next-player').click();}
});
function buildOriginal(brief,resumeSince=0){
  if(pending || conversation)return;
  const {callId,idea,twist,title}=brief;
  spokenPlan={mode:'custom',callId,idea,twist};
  if(title)spokenPlan.title=title;
  ideas.remember({target:'laptop',...spokenPlan,parentId:remixSource?.id,buildingSince:resumeSince||Date.now()});
  preview(remixSource?.recipe.game==='original'?remixSource:null,title);
  el('open-idea').hidden=true;
  el('design-title').textContent=title||'Making your game.';
  el('design-tip').hidden=true;
  void build(resumeSince);
}
function displayIdea(brief,message){
  remixSource=brief.parentId ? localShelf().find(item=>item.id===brief.parentId)||null : null;
  currentGame=remixSource;
  if(brief.parentId && !remixSource){
    brief.expired=true;brief.missingParent=true;message='The original game is no longer on this laptop. Your change is saved below.';
  }
  preview(remixSource?.recipe.game==='original'?remixSource:null,brief.title);
  el('design-title').textContent='Your idea, in your words.';el('status').textContent='';
  el('design-tip').hidden=true;el('how-to-design').hidden=true;el('calling').hidden=true;
  el('retry-build').hidden=true;el('back-to-game').hidden=true;el('shelf').hidden=true;
  ideas.render(brief,message);
}
function beginCall(original=null){
  if(conversation || pending)return;
  preview(original?null:remixSource,original?.title);
  el('open-idea').hidden=true;
  el('design-tip').hidden=false;
  spokenPlan=null;el('retry-build').hidden=true;el('back-to-game').hidden=true;
  el('status').textContent='';el('how-to-design').hidden=true;
  el('calling').hidden=false;el('call-title').focus();
  el('library').inert=true;
  const callId=crypto.randomUUID?.();
  const draft={callId,target:'laptop',idea:original?.idea||'',twist:original?.twist||''};
  if(remixSource)draft.remix={recipe:remixSource.recipe,idea:remixSource.brief?.idea||'',twist:remixSource.brief?.twist||''};
  function restore(){
    conversation=null;
    el('calling').hidden=true;el('how-to-design').hidden=false;el('library').inert=false;
  }
  conversation=openCall(draft,{
    state:message=>{el('call-state').textContent=message;},
    openIdea:brief=>{restore();buildOriginal({callId,...brief});},
    closed:message=>{
      restore();
      if(original){displayIdea(original,message);return;}
      el('back-to-game').hidden=!remixSource;
      el('call-agent').textContent='Call my helper again';
      el('status').textContent=message;el('call-agent').focus();
    },
    complete:design=>{restore();buildOriginal({callId,...design});}
  });
}
el('new-interview').onclick=el('call-agent').onclick=()=>beginCall();
ideas.shelf('laptop');
const savedIdea=ideas.saved('laptop');
if(savedIdea){
  const parent=savedIdea.parentId && localShelf().find(game=>game.id===savedIdea.parentId);
  if(Number.isSafeInteger(savedIdea.buildingSince)&&savedIdea.buildingSince>0&&(!savedIdea.parentId||parent)){
    remixSource=parent||null;
    buildOriginal(savedIdea,savedIdea.buildingSince);
  }else displayIdea(savedIdea);
}
el('mute').onclick=()=>conversation?.toggleMute();
el('finish-plan').onclick=()=>conversation?.finishPlan();
el('end').onclick=()=>conversation?.end();
el('call-agent').disabled=pending;
