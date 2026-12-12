// Trusted canvas player. Guest JavaScript only travels to the interpreter worker.
import {playArcadeNote} from './arcade.js';
const asset=name=>new URL(name,import.meta.url);
const playable=/^(?:Arrow(?:Up|Down|Left|Right)|Key[A-Z]|Digit[0-9]|Space|Enter|Shift(?:Left|Right))$/;
function node(tag,style='',label=''){
  const el=document.createElement(tag);if(style)el.className=style;if(label)el.textContent=label;return el;
}
function button(id,label,fn){
  const b=node('button','',label);b.type='button';b.id=id;b.onclick=fn;return b;
}

// Only the trusted player handles scores. The guest gets no browser storage
// or history and a remix with changed source starts its own local board.
const scoreKey='gcai.weekend.keyboard.scores.v1';
const isScore=n=>Number.isSafeInteger(n)&&n>0&&n<=999999;
const topThree=values=>[...new Set(values.filter(isScore))].sort((a,b)=>b-a).slice(0,3);
async function versionKey(recipe){
  try{
    const bytes=new TextEncoder().encode(JSON.stringify([recipe.title,recipe.source]));
    const digest=await crypto.subtle.digest('SHA-256',bytes);
    return Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
  }catch{return null;}
}
function localScores(){
  const board=new Map();
  try{
    const raw=localStorage.getItem(scoreKey);
    if(!raw||raw.length>8192)return board;
    const rows=JSON.parse(raw);
    if(Array.isArray(rows))for(const row of rows.slice(-32)){
      if(Array.isArray(row)&&typeof row[0]==='string'&&/^[a-f0-9]{64}$/.test(row[0])&&Array.isArray(row[1]))
        board.set(row[0],topThree(row[1]));
    }
  }catch{} // Blocked or damaged storage must never prevent play.
  return board;
}

export function mountOriginal(area,recipe,{onStart,onChange}={}){
  if(!document.querySelector('link[data-weekend-player]')){
    const style=node('link');style.rel='stylesheet';style.href=asset('arcade.css');
    style.dataset.weekendPlayer='1';document.head.append(style);
  }
  const main=node('section','arcade-player'),stage=node('div','arcade-stage'),canvas=node('canvas');
  main.setAttribute('aria-label',recipe.title+' keyboard game');canvas.setAttribute('aria-label',recipe.title+' playfield');
  canvas.id='arcade-canvas';canvas.width=320;canvas.height=180;canvas.tabIndex=0;
  const ctx=canvas.getContext('2d',{alpha:false});
  const overlay=node('div','arcade-overlay'),copy=node('div','arcade-copy'),heading=node('h2'),message=node('p');
  const begin=button('arcade-start','Start game',()=>state==='paused'?pause():start());
  const replay=button('arcade-retry','Play again',start);
  begin.dataset.originalStart='1';begin.className=replay.className='arcade-primary';
  const actions=node('div','arcade-round-actions');
  actions.append(begin,replay);
  const change=onChange?button('arcade-change','Change my game',onChange):null;
  if(change)actions.append(change);
  const leaders=node('small');
  leaders.id='arcade-local-scores';leaders.hidden=true;
  copy.append(heading,message,leaders,actions);overlay.append(copy);stage.append(canvas,overlay);
  const bar=node('div','arcade-controls'),help=node('span','arcade-instruction',recipe.controls);
  const buttons=node('div','arcade-buttons'),points=node('span','arcade-instruction'),pauseBtn=button('arcade-pause','Pause',pause);
  const mute=button('arcade-sound','Sound on',()=>{
    soundEnabled=!soundEnabled;mute.textContent=soundEnabled?'Sound on':'Sound off';mute.setAttribute('aria-pressed',String(soundEnabled));
    if(soundEnabled)unlock();
  });
  mute.setAttribute('aria-pressed','true');
  const full=button('arcade-fullscreen','Fullscreen',()=>{
    if(document.fullscreenElement)document.exitFullscreen()?.catch(()=>{});else main.requestFullscreen?.().catch(()=>{});
  });
  buttons.append(points,pauseBtn,mute,full);bar.append(help,buttons);main.append(stage,bar);area.replaceChildren(main);
  let state='loading',worker=null,ready=false,awaiting=false,disposed=false,watchdog,timer,soundEnabled=true,audio=null,frames=0,score=0;
  const held=new Set(),pressed=new Set();
  let scores=[],scored=false;
  const version=versionKey(recipe);
  function renderScores(){
    leaders.hidden=!scores.length||!['ready','won','lost'].includes(state);
    leaders.textContent=scores.length?'Top scores here  '+scores.join('  ·  '):'';
  }
  function finishScore(value){
    version.then(id=>{
      const board=id?localScores():new Map();
      scores=topThree([value,...scores,...(board.get(id)||[])]);
      if(id){
        board.delete(id);board.set(id,scores);
        try{localStorage.setItem(scoreKey,JSON.stringify([...board].slice(-32)));}catch{}
      }
      if(!disposed)renderScores();
    });
  }
  version.then(id=>{
    if(!disposed&&id){scores=localScores().get(id)||[];renderScores();}
  });
  function renderPoints(){
    points.hidden=!scored;
    if(scored)points.textContent='Score '+score;
  }

  function show(next){
    state=next;area.dataset.originalState=next;
    overlay.hidden=next==='playing';
    heading.textContent=next==='won'?'You won!':next==='lost'?'Round over':next==='paused'?'Paused':recipe.title;
    message.textContent=next==='error'?'The game stopped. Try opening the round again.':
                        next==='loading'?'Opening game…':next==='won'||next==='lost'?(scored?'Score '+score:''):recipe.goal;
    message.hidden=!message.textContent;
    begin.hidden=!['ready','loading','paused'].includes(next);begin.disabled=next==='loading';
    begin.textContent=next==='paused'?'Resume':'Start game';
    replay.hidden=!['won','lost','error'].includes(next);
    if(change)change.hidden=!['won','lost'].includes(next);
    pauseBtn.disabled=!['playing','paused'].includes(next);pauseBtn.textContent=next==='paused'?'Resume':'Pause';
    renderPoints();renderScores();
  }
  function unlock(){try{audio ||= new AudioContext();audio.resume()?.catch(()=>{});}catch{}}
  let noteEnds=[];
  function tones(notes){
    if(!audio||!soundEnabled||audio.state!=='running')return;
    const now=audio.currentTime;
    noteEnds=noteEnds.filter(end=>end>now);
    for(const [hz,ms,kit] of notes){
      if(noteEnds.length>=8)break;
      playArcadeNote(audio,audio.destination,now,hz,ms,kit);
      noteEnds.push(now+ms/1000);
    }
  }
  function paint(frame){
    ctx.fillStyle='#0b1020';ctx.fillRect(0,0,320,180);
    ctx.font='9px monospace';ctx.textBaseline='top';ctx.lineWidth=1;
    for(const c of frame.commands){
      const [op,x,y,a,b]=c;ctx.fillStyle=ctx.strokeStyle=c.at(-1);
      if(op==='clear')ctx.fillRect(0,0,320,180);
      else if(op==='rect')ctx.fillRect(x,y,a,b);
      else if(op==='circ'){ctx.beginPath();ctx.arc(x,y,Math.max(0,a),0,2*Math.PI);ctx.fill();}
      else if(op==='line'){ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(a,b);ctx.stroke();}
      else if(op==='text')ctx.fillText(a,x,y);
    }
  }
  function stopWorker(){clearTimeout(watchdog);clearTimeout(timer);worker?.terminate();worker=null;awaiting=false;ready=false;}
  function fail(){stopWorker();if(!disposed)show('error');}
  function send(msg,limit){
    if(!worker||disposed)return;awaiting=true;clearTimeout(watchdog);watchdog=setTimeout(fail,limit);
    try{worker.postMessage(msg);}catch{fail();}
  }
  function frame(){
    if(!ready||awaiting||state!=='playing')return;
    const keys=[...new Set([...held,...pressed])];pressed.clear();send({op:'step',keys},1200);
  }
  function init(preview){
    stopWorker();held.clear();pressed.clear();score=0;scored=false;frames=0;area.dataset.originalFrame='0';show('loading');
    try{worker=new Worker(asset('original-worker.js'),{type:'module'});}catch{fail();return;}
    worker.onerror=fail;
    const current=worker;
    let last=0;
    worker.onmessage=({data})=>{
      if(disposed||worker!==current)return;
      clearTimeout(watchdog);awaiting=false;
      if(data.op==='error'){fail();return;}
      if(data.op==='ready'){
        ready=true;
        if(preview){send({op:'step',keys:[]},1200);return;}
        show('playing');canvas.focus({preventScroll:true});onStart?.();last=performance.now();frame();return;
      }
      if(data.op!=='frame'){fail();return;}
      paint(data.frame);
      if(preview){show('ready');stopWorker();return;}
      if(data.frame.points!==score){score=data.frame.points;scored=true;renderPoints();}
      area.dataset.originalFrame=String(++frames);
      if(state==='playing')tones(data.frame.sounds);
      if(data.frame.phase!=='playing'){
        stopWorker();show(data.frame.phase);
        if(isScore(score))finishScore(score);
        return;
      }
      const now=performance.now(),next=Math.max(now,last+1000/30);last=next;
      timer=setTimeout(frame,next-now);
    };
    send({op:'init',source:recipe.source},6000);
  }
  function start(){if(disposed)return;if(soundEnabled)unlock();init(false);}
  function pause(){
    if(state==='playing'){held.clear();pressed.clear();clearTimeout(timer);show('paused');}
    else if(state==='paused'){show('playing');canvas.focus({preventScroll:true});frame();}
  }
  function keyDown(e){
    if(!main.contains(document.activeElement)||e.altKey||e.metaKey||e.ctrlKey)return;
    if(e.code==='Enter'&&!e.repeat&&document.activeElement===canvas&&['ready','won','lost'].includes(state)){
      e.preventDefault();start();return;
    }
    if(e.code==='Escape'&&!e.repeat){e.preventDefault();pause();return;}
    if(state==='playing'&&playable.test(e.code)){
      e.preventDefault();if(!e.repeat)pressed.add(e.code);held.add(e.code);
    }
  }
  function keyUp(e){held.delete(e.code);}
  function blur(){if(state==='playing')pause();}
  function visibility(){if(document.hidden)blur();}
  window.addEventListener('keydown',keyDown);window.addEventListener('keyup',keyUp);window.addEventListener('blur',blur);
  document.addEventListener('visibilitychange',visibility);
  const readState=()=>JSON.stringify({phase:state,target:'laptop',game:'original',title:recipe.title,frame:frames,score});
  window.render_game_to_text=readState;
  init(true);
  return {get state(){return state;},start,restart:start,destroy(){
    disposed=true;stopWorker();if(audio)audio.close().catch(()=>{});
    window.removeEventListener('keydown',keyDown);window.removeEventListener('keyup',keyUp);window.removeEventListener('blur',blur);
    document.removeEventListener('visibilitychange',visibility);if(window.render_game_to_text===readState)delete window.render_game_to_text;
    delete area.dataset.originalState;delete area.dataset.originalFrame;main.remove();
  }};
}
