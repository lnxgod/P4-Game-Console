import {arcadeStatus,arcadeView,createRemixRequests} from './arcade-model.js';

export function createArcade({document:doc,fetch:request,getContext,onOpen,onClose,onRemix,notice,onChange,
 schedule=setTimeout,cancel=clearTimeout,makeId=()=>crypto.randomUUID(),storage=null}){
 const $=id=>doc.getElementById(id),rows=new Map(),receipts=createRemixRequests({makeId,storage});
 let status=null,verified=false,working=false,checking=false,sequence=0,timer=null,disposed=false;
 const context=()=>({...getContext(),working,verified});
 function render(){
  $('kid-arcade').hidden=!status;
  $('kid-close-arcade').hidden=status?.open!==true;
  $('kid-close-arcade').disabled=working;
  if(!status)return;
  const view=arcadeView(status,context());
  $('kid-arcade-note').textContent=status.remixUnlocked?'Play a quick round. Then change one thing and make your own remix. Your other games stay saved.':'Play a quick round, even while your helper builds. After your first game’s five steps, you can make your own remix.';
  $('kid-arcade-lock').textContent=view.reason;$('kid-arcade-lock').hidden=!view.reason;
  const ids=new Set(view.games.map(game=>game.id));
  for(const [id,row] of rows)if(!ids.has(id)){row.article.remove();rows.delete(id);}
  for(const game of view.games){
   let row=rows.get(game.id);
   if(!row){
    const article=doc.createElement('article'),copy=doc.createElement('div'),title=doc.createElement('h3'),description=doc.createElement('p'),controls=doc.createElement('p'),experiment=doc.createElement('p'),actions=doc.createElement('div'),play=doc.createElement('button'),remix=doc.createElement('button');
    article.dataset.foundation=game.id;controls.className='kid-arcade-detail';experiment.className='kid-arcade-detail';actions.className='kid-arcade-actions';
    play.type=remix.type='button';play.onclick=()=>playGame(game.id);remix.onclick=()=>remixGame(game.id);
    copy.append(title,description,controls,experiment);actions.append(play,remix);article.append(copy,actions);$('kid-arcade-list').append(article);
    row={article,title,description,controls,experiment,play,remix};rows.set(game.id,row);
   }
   row.title.textContent=game.title;row.description.textContent=game.description||'';
   row.controls.textContent=game.controls||'';row.experiment.textContent=game.experiment?'Try changing: '+game.experiment:'';
   row.play.textContent=game.playing?'Back to game':game.available?'Play':'Getting ready';row.play.disabled=game.playDisabled;
   row.play.setAttribute('aria-label',(game.playing?'Return to ':'Play ')+game.title);
   row.remix.textContent='Remix';row.remix.disabled=game.remixDisabled;row.remix.setAttribute('aria-label','Remix '+game.title);
  }
 }
 function notify(){render();onChange?.();}
 async function accept(value){
  const next=arcadeStatus(value);if(!next)return false;
  if(verified&&JSON.stringify(next)===JSON.stringify(status))return true;
  const opened=status?.open!==true&&next.open,closed=status?.open===true&&!next.open;
  status=next;verified=true;notify();
  if(opened)await onOpen();
  if(closed)await onClose();
  return true;
 }
 function planPoll(){cancel(timer);if(!disposed&&!doc.hidden)timer=schedule(refresh,status?.open?1000:4000);}
 async function refresh(){
  if(disposed||working||checking)return;
  checking=true;const ticket=sequence;cancel(timer);
  try{
   const response=await request('/flash/api/arcade/status',{cache:'no-store',credentials:'same-origin'});
   const value=await response.json();if(ticket!==sequence||disposed)return;
   if(!response.ok||!await accept(value)){verified=false;notify();}
  }catch{if(ticket===sequence&&!disposed){verified=false;notify();}}
  finally{checking=false;planPoll();}
 }
 async function playGame(id){
  const game=arcadeView(status,context()).games.find(item=>item.id===id);
  if(!game||game.playDisabled)return;
  if(game.playing){await onOpen();return;}
  working=true;sequence++;cancel(timer);notify();
  try{
   const response=await request('/flash/api/arcade/play',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify({id})});
   const value=await response.json();if(!response.ok)throw Error(value.error||'That arcade game could not open. Try again.');
   if(!await accept(value.status)||status.open!==true||status.gameId!==id)throw Error('The arcade game has not opened yet. Try again.');
   notice('');
  }catch(error){notice(error.message,true);}
  finally{working=false;notify();await refresh();}
 }
 async function closeGame(){
  if(working||status?.open!==true)return;
  working=true;sequence++;cancel(timer);notify();
  try{
   const response=await request('/flash/api/arcade/close',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:'{}'});
   const value=await response.json();if(!response.ok)throw Error(value.error||'Use the arcade game’s Home or Close button.');
   if(!await accept(value.status)||status.open)throw Error('The arcade game is still open. Use its Home or Close button.');
  }catch(error){notice(error.message,true);}
  finally{working=false;notify();await refresh();}
 }
 async function remixGame(id){
  const game=arcadeView(status,context()).games.find(item=>item.id===id);
  if(!game||game.remixDisabled)return;
  working=true;sequence++;cancel(timer);notify();
  try{if(await onRemix(id,receipts.get(id)))receipts.complete(id);}
  catch(error){notice(error.message,true);}
  finally{working=false;notify();await refresh();}
 }
 $('kid-close-arcade').onclick=closeGame;
 return {render,refresh,play:playGame,close:closeGame,remix:remixGame,isOpen:()=>status?.open===true,isBusy:()=>working,
  pause(){cancel(timer);},destroy(){disposed=true;sequence++;cancel(timer);}};
}
