// A single saved game conversation. Polls read status and never start another turn.
export function createWorkshopVoice(doc, request, currentGame, refresh) {
 const el=name=>doc.getElementById('kid-conversation-'+name);
 const panel=el('panel'), status=el('status'), reply=el('reply'), field=el('answer');
 let id, latest, timer, pending=false, opening=false;
 const route=(action,body)=>request('native/game-voice/'+action,{body:{sessionId:id,...body}});
 function show(s){
  latest=s; status.textContent=s.message; reply.textContent=s.helperText||'';
  const waiting=['awaiting','listening','speaking'].includes(s.phase);
  el('heard').textContent=s.childText?'You said “'+s.childText+'”':'';
  el('keyboard').hidden=s.keyboard||!s.active;
  el('form').hidden=!(s.keyboard&&waiting&&s.active);
  el('listen').hidden=s.phase!=='awaiting'||!s.active;
  if(s.phase==='building'){ panel.close(); refresh(); }
  if(s.phase==='failed'||s.phase==='ended'){el('keyboard').hidden=true;el('form').hidden=true;el('listen').hidden=true;}
 }
 function schedule(delay=800){clearTimeout(timer);if(id&&panel.open)timer=setTimeout(poll,delay);}
 async function poll(){
  const expected=id;if(!expected||!panel.open)return;
  try{const s=await route('status',{});if(id!==expected||!panel.open)return;show(s);if(s.active)schedule();}
  catch(e){if(id!==expected||!panel.open)return;status.textContent=e.status===409?e.message:'Reconnecting to your saved game chat…';if(e.status!==409)schedule(1400);}
 }
 async function action(name,extra={}){
  if(pending||!id||!panel.open)return;
  const expected=id;pending=true;
  try{const s=await route(name,extra);if(expected===id&&panel.open){show(s);if(name==='answer')field.value='';schedule(300);}}
  catch(e){if(expected===id&&panel.open){status.textContent=e.message;schedule(1400);}}
  finally{pending=false;}
 }
 async function open(mode){
  if(opening||panel.open)return;
  const game=currentGame();if(!game||!Number.isInteger(game.revision))return;
  id=crypto.randomUUID();const expected=id;opening=true;latest=null;
  reply.textContent='';el('heard').textContent='';field.value='';status.textContent='Opening your game chat…';
  el('form').hidden=el('keyboard').hidden=el('listen').hidden=true;panel.showModal();
  try{
   const s=await route('start',{mode,revision:game.revision});
   if(id!==expected||!panel.open){await request('native/game-voice/end',{body:{sessionId:expected}}).catch(()=>{});return;}
   show(s);schedule();
  }catch(e){
   if(id===expected&&panel.open){status.textContent=e.message;if(!e.status||e.status>=500)schedule();}
  }finally{opening=false;}
 }
 el('keyboard').onclick=()=>action('keyboard');
 el('listen').onclick=()=>latest&&action('listen',{turn:latest.turn});
 el('form').onsubmit=e=>{e.preventDefault();if(field.value.trim()&&latest)action('answer',{turn:latest.turn,text:field.value.trim()});};
 el('close').onclick=()=>panel.close();
 function finish(){
  const prior=id;id=null;latest=null;clearTimeout(timer);
  if(prior)request('native/game-voice/end',{body:{sessionId:prior}}).catch(()=>{});
 }
 panel.addEventListener('close',()=>{finish();refresh();});
 return {open};
}
