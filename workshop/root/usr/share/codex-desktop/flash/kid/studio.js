import {workshopReady} from '../setup-state.js';
import {ART_STYLES,ART_SCOPES,activeTutorial,lessonLabel,draftScope,currentIntent,studioLocked,ideaDescription,ideaPayload} from './studio-model.js';
const $=id=>document.getElementById(id);
const fresh=()=>({route:'own',words:'',style:'Pixel',scope:'Player',animation:false,example:'',exampleId:null});
export function createStudio({mission,runtime,setup,update,refresh,notice,startVoice,startText,onChange,onBuild}){
 let view='closed',draft=fresh(),busy=false,saved=null,requestId=null,scopeId=null;
 const drafts=new Map();
 const root=$('kid-studio');
 function error(message){$('studio-status').textContent=message||'';$('studio-status').hidden=!message;}
 function lock(){return busy||studioLocked(mission(),runtime());}
 function show(next){view=next;root.hidden=next==='closed';for(const step of ['ideas','own','detail','review'])$(`studio-${step}`).hidden=step!==next;
  $('kid-home').hidden=next!=='closed';$('kid-game-shelf').hidden=next!=='closed';$('studio-back').hidden=next==='ideas'||next==='own';
  if(next!=='closed'){const heading=$(`studio-${next}`).querySelector('h2');heading.tabIndex=-1;heading.focus({preventScroll:true});root.scrollIntoView({block:'start'});}onChange();render();}
 function syncScope(){if(!mission())return;const id=draftScope(mission());if(scopeId!==id){if(scopeId)drafts.set(scopeId,{draft,saved,requestId});const previous=drafts.get(id);draft=previous?.draft||fresh();saved=previous?.saved||null;requestId=previous?.requestId||null;scopeId=id;if(!previous&&currentIntent(mission())){draft.words=currentIntent(mission()).description||'';saved=currentIntent(mission());}}}
 function open(mode='ideas'){if(lock()){notice('Finish talking or let your helper finish this step first. Your ideas are saved.');return;}syncScope();error('');if(mode==='own'){$('studio-own-words').value=draft.route==='own'?draft.words:'';draft.route='own';}show(mode);}
 function close(){if(busy)return;show('closed');}
 function selectExample(button){draft={...fresh(),route:'example',example:button.dataset.description,exampleId:button.dataset.example};$('studio-detail-title').textContent=button.dataset.title;$('studio-example-copy').textContent=draft.example;$('studio-art-options').hidden=true;$('studio-example-copy').hidden=false;$('studio-twist').value='';show('detail');}
 function art(){draft={...fresh(),route:'art',animation:activeTutorial(mission()).chapterId===2};$('studio-detail-title').textContent='Try a different look.';$('studio-example-copy').hidden=true;$('studio-art-options').hidden=false;$('studio-twist').value='';show('detail');render();}
 function review(){if(draft.route==='own')draft.words=$('studio-own-words').value;else draft.words=$('studio-twist').value;
  if(!ideaDescription(draft).trim()){error('Tell us a little about your idea.');return;}
  if(ideaDescription(draft).length>2000){error('Let’s keep this first idea under 2,000 letters. You can tell your helper more in the chat.');return;}
  saved=null;requestId=null;error('');$('studio-intent').textContent=ideaDescription(draft);show('review');}
 async function post(action,body){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),30000);
  try{const response=await fetch(`/flash/api/tutorial/${action}`,{method:'POST',credentials:'same-origin',signal:controller.signal,headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)});const result=await response.json();if(!response.ok)throw Error(result.error||'Could not save that yet. Please try again.');if(result.status)update(result.status);return result;}
  finally{clearTimeout(timer);}
 }
 async function ensureSaved(){if(saved?.id&&saved.id===mission()?.intent?.id&&saved.description===ideaDescription(draft))return mission().intent;const result=await post('intent',ideaPayload(draft,mission()?.revision));saved=result.status?.intent;requestId=null;if(!saved?.id)throw Error('Your idea was not saved yet. Please try again.');return saved;}
 async function act(action){if(lock())return;if(action!=='keep'&&!workshopReady(setup())){error('Your game helper is still opening. Your idea stays here.');return;}busy=true;error('');render();
  try{await ensureSaved();if(action==='keep'){notice('Your idea is saved. You can come back to it.');show('closed');return;}
   if(action==='voice'||action==='text'){show('closed');if(action==='voice')startVoice();else startText();return;}
   if(!saved.confirmed){const result=await post('confirm',{intentId:saved.id,revision:mission()?.revision});saved=result.status?.intent||saved;}
   requestId||=crypto.randomUUID();const result=await post('build',{intentId:saved.id,revision:mission()?.revision,requestId});
   show('closed');notice('Your helper has the plan. You can take a movement break while it builds and checks. Come back when your game is ready to try.');onBuild(result,{pauseMic:$('studio-pause-mic').checked});
  }catch(e){error(e.name==='AbortError'?'The workshop has not confirmed this yet. Checking your saved idea before you try again…':e.message);await refresh();}finally{busy=false;render();}}
 function render(){syncScope();const locked=lock(),tutorial=activeTutorial(mission());
  $('studio-tutorial').textContent=lessonLabel(mission());
  $('studio-explore-title').textContent=mission()?.gamePath||mission()?.build?.status==='passed'?'What could your game become?':'What would be fun to make?';
  for(const button of root.querySelectorAll('button'))button.disabled=locked;
  for(const field of root.querySelectorAll('textarea,input'))field.disabled=locked;
  $('studio-build').textContent=busy?'Saving your plan…':'Build my game';
  for(const id of ['studio-build','studio-voice','studio-keyboard'])$(id).disabled=locked||!workshopReady(setup());
  for(const button of root.querySelectorAll('[data-style]'))button.setAttribute('aria-pressed',String(button.dataset.style===draft.style));
  for(const button of root.querySelectorAll('[data-scope]'))button.setAttribute('aria-pressed',String(button.dataset.scope===draft.scope));
  const hasGame=Boolean(mission()?.gamePath||mission()?.build?.sourceHash);
  $('studio-art-choice').hidden=!hasGame;$('studio-animate').checked=Boolean(draft.animation);
  const custom=tutorial.id===5;
  $('studio-ideas-note').textContent=custom?'Your own game or app. These are sparks, not rules.':`${tutorial.description} Pick a spark, or tell us something different.`;
  const one=$('studio-example-one'),two=$('studio-example-two');
  let examples=hasGame?[
   ['magnet','Add a power-up','A magnet that scoops up treasures','Add a treasure magnet: collect it to pull nearby treasures toward the player for five seconds. Adapt it to my existing game.'],
   ['challenge','Make a new challenge','One new surprise to try','Add one short, fair challenge to my existing game. Suggest a challenge that fits how my game plays, then make a small version to try.']
  ]:tutorial.id===1?[
   ['catch','Catch treasures','Dodge rocks. Chase your best score.','Make a treasure-catching arcade game: move a little moon robot to catch falling stars and dodge rocks. Add a score, three hearts, and a retry button. Keep the first round friendly and short.'],
   ['catch-twist','Dive for treasure','Pearls, a submarine, and ocean rocks','Make an underwater treasure-catching game: move a little submarine to catch pearls and dodge rocks. Add a score, three hearts, and a retry button. Keep the first round friendly and short.']
  ]:custom?[
   ['arcade','Make a small arcade game','One great move. A score to beat.','Make a small one-button jumping game: a little robot hops over moon rocks, earns a point for each hop, and can retry after a bump. Keep the first version easy to learn.'],
   ['app','Make a drawing app','Pick a color and draw','Make a little drawing app for my game device. Let me pick a color, draw and erase. Start with a simple useful version.']
  ]:[
   ['tutorial-start','Start with an example','A small game for this tutorial',`Make a small playable game for Tutorial ${tutorial.id}: ${tutorial.title}. Use its learning goal and a friendly space theme. Choose simple rules and controls, include a retry button, and keep this first version small.`],
   ['tutorial-own','Take it underwater','A submarine adventure',`Make a small playable game for Tutorial ${tutorial.id}: ${tutorial.title}, with an underwater theme and a little submarine. Follow the tutorial’s learning goal and keep the first version small, with simple controls and a retry button.`]
  ];
  if((tutorial.kind==='chapter'||!hasGame||tutorial.id!==1)&&Array.isArray(tutorial.examples)&&tutorial.examples.length>=2){examples=tutorial.examples.slice(0,2).map(example=>[example.id,example.title,example.description,example.idea]);}
  for(const [button,item] of [[one,examples[0]],[two,examples[1]]]){button.dataset.example=item[0];button.dataset.title=item[1];button.dataset.description=item[3];button.querySelector('strong').textContent=item[1];button.querySelector('small').textContent=item[2];}
 }
 $('studio-close').onclick=close;$('studio-back').onclick=()=>{error('');if(view==='review'){if(draft.route==='own'){$('studio-own-words').value=draft.words;show('own');}else{$('studio-twist').value=draft.words;show('detail');}}else show('ideas');};
 $('studio-to-own').onclick=()=>open('own');$('studio-to-ideas').onclick=()=>open('ideas');
 for(const button of [$('studio-example-one'),$('studio-example-two')])button.onclick=()=>selectExample(button);
 $('studio-art-choice').onclick=art;$('studio-animate').onchange=()=>{draft.animation=$('studio-animate').checked;};
 $('studio-own-form').onsubmit=e=>{e.preventDefault();review();};$('studio-detail-form').onsubmit=e=>{e.preventDefault();review();};
 for(const button of root.querySelectorAll('[data-style]'))button.onclick=()=>{if(ART_STYLES.includes(button.dataset.style)){draft.style=button.dataset.style;render();}};
 for(const button of root.querySelectorAll('[data-scope]'))button.onclick=()=>{if(ART_SCOPES.includes(button.dataset.scope)){draft.scope=button.dataset.scope;render();}};
 $('studio-edit').onclick=()=>$('studio-back').click();$('studio-build').onclick=()=>act('build');$('studio-keep').onclick=()=>act('keep');$('studio-voice').onclick=()=>act('voice');$('studio-keyboard').onclick=()=>act('text');
 for(const field of [$('studio-own-words'),$('studio-twist')])field.addEventListener('input',()=>{draft.words=field.value;error('');});
 return {open,close,render,focus:()=>{if(view!=='closed')$(`studio-${view}`).querySelector('h2').focus();},isOpen:()=>view!=='closed',isBusy:()=>busy};
}
