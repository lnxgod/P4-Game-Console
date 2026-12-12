import {makeRally} from './rally.js';
import {makePatrol} from './patrol.js';

const BASE=new URL('./',import.meta.url);
const keys={ArrowLeft:'left',KeyA:'left',ArrowRight:'right',KeyD:'right',ArrowUp:'up',KeyW:'up',ArrowDown:'down',KeyS:'down',Space:'action',KeyX:'power'};
const assets=new Map();
function picture(name){
  if(!assets.has(name)){
    const image=new Image();
    assets.set(name,new Promise((resolve,reject)=>{
      image.onload=()=>resolve(image);
      image.onerror=()=>{assets.delete(name);reject(Error('Could not open the game artwork.'));};
      image.src=new URL(name+'.webp',BASE);
    }));
  }
  return assets.get(name);
}
function element(tag,classes,content){
  const el=document.createElement(tag);if(classes)el.className=classes;if(content)el.textContent=content;return el;
}
function button(id,label,run){
  const b=element('button','',label);b.type='button';b.id=id;b.addEventListener('click',run);return b;
}
const kits={
  pulse:{lead:'square',bass:'triangle',attack:.007,decay:.13,volume:.048},
  bells:{lead:'sine',bass:'sine',attack:.008,decay:.28,volume:.12},
  marimba:{lead:'sine',bass:'triangle',attack:.004,decay:.13,volume:.14},
  pluck:{lead:'triangle',bass:'sine',attack:.009,decay:.21,volume:.13}
};
const themes={
  space:{root:57,scale:[0,3,5,7,10],lead:[0,null,2,3,null,1,4,null,3,null,2,null,1,2,0,null]},
  garden:{root:60,scale:[0,2,4,7,9],lead:[0,2,null,1,3,null,2,null,1,2,4,null,3,null,0,null]},
  ocean:{root:55,scale:[0,2,5,7,9],lead:[0,null,2,null,1,3,null,2,4,null,3,1,null,2,0,null]}
};
const scores={
  start:[[0,0],[.10,2],[.22,4]], star:[[0,2],[.063,4]], tag:[[0,3],[.055,1]],
  shield:[[0,0],[.035,2],[.08,4],[.18,5]], boost:[[0,0],[.06,1],[.11,2],[.16,3],[.21,5]],
  checkpoint:[[0,2],[.10,3],[.23,5]], won:[[0,0],[.11,2],[.22,3],[.38,5],[.39,7]],
  lost:[[0,3],[.17,2],[.38,0]]
};
function sampleTone(ctx,bus,start,hz,wave,attack,duration,volume,endHz=hz){
  const osc=ctx.createOscillator(),env=ctx.createGain(),end=start+duration;
  osc.type=wave;osc.frequency.setValueAtTime(hz,start);
  if(endHz!==hz)osc.frequency.exponentialRampToValueAtTime(endHz,end);
  env.gain.setValueAtTime(.0001,start);env.gain.exponentialRampToValueAtTime(volume,start+attack);
  env.gain.exponentialRampToValueAtTime(.0001,end);
  osc.connect(env);env.connect(bus);
  osc.onended=()=>{osc.disconnect();env.disconnect();};
  osc.start(start);osc.stop(end+.005);
}
function pitch(theme,degree){
  const octave=Math.floor(degree/5),semitones=theme.scale[((degree%5)+5)%5];
  return 440*Math.pow(2,(theme.root+12*octave+semitones-69)/12);
}
function melody(ctx,bus,time,hz,kit,volume,duration){
  sampleTone(ctx,bus,time,hz,kit.lead,kit.attack,duration,kit.volume*volume);
  if(kit===kits.bells || kit===kits.marimba){
    const overtone=kit===kits.bells?2.74:4;
    sampleTone(ctx,bus,time,hz*overtone,'sine',.004,duration*.65,kit.volume*volume*.28);
  }
}
// The isolated original-game worker provides notes, never an audio graph.
export function playArcadeNote(ctx,bus,now,hz,ms,instrument='pluck'){
  const kit=Object.hasOwn(kits,instrument)?kits[instrument]:kits.pluck;
  melody(ctx,bus,now,hz,kit,.46,ms/1000);
}
export function playArcadeCue(ctx,bus,recipe,name,now){
  const kit=kits[recipe.sound],theme=themes[recipe.theme];
  if(name==='fire'||name==='hit'||name==='beam'){
    const heavy=name!=='fire',hz=heavy?(name==='hit'?96:180):440;
    sampleTone(ctx,bus,now,hz,heavy?'triangle':kit.lead,.004,heavy?.19:.07,heavy?.21:.045,hz*(heavy?.29:.45));
    if(heavy)sampleTone(ctx,bus,now+.013,hz*2.53,'square',.003,.065,.033,hz*1.4);
    return;
  }
  const notes=scores[name];
  if(!notes)return;
  for(const [offset,degree] of notes){
    const hz=pitch(theme,degree)*(name==='lost'?.5:name==='star'?2:1);
    melody(ctx,bus,now+offset,hz,kit,name==='star'?.72:1,name==='won'?.32:kit.decay);
  }
}
function audioBoard(recipe){
  let ac,master,music,timer,next=0,step=0,chapter=0,playing=false,enabled=true,lastFire=-1;
  const beat=30/({cruise:96,arcade:116,turbo:138}[recipe.pace]);
  function schedule(){
    if(!playing||!enabled||!ac||ac.state!=='running')return;
    if(next<ac.currentTime)next=ac.currentTime+.012;
    const theme=themes[recipe.theme],kit=kits[recipe.sound];
    while(next<ac.currentTime+.09){
      const i=step%16;
      const degree=theme.lead[(i+(chapter===1?4:0))%16];
      if(degree!==null && (recipe.game==='rally'||i%4!==2)){
        melody(ac,music,next,pitch(theme,degree+(chapter===2&&i===14?5:0)),kit,.38,kit.decay);
      }
      if(i%4===0){
        const root=pitch(theme,i===8?3:0)/4;
        sampleTone(ac,music,next,root,kit.bass,.009,beat*1.25,.10);
      }
      if(recipe.game==='rally'&&i%4===2 || chapter===2 && i%4===3)
        sampleTone(ac,music,next,138,'triangle',.004,.055,.056,53);
      step++;next+=beat;
    }
  }
  function update(){
    clearInterval(timer);timer=undefined;
    if(!ac)return;
    const now=ac.currentTime;
    music.gain.cancelScheduledValues(now);
    music.gain.setTargetAtTime(playing&&enabled?1:0,now,.012);
    if(playing&&enabled){next=now+.055;schedule();timer=setInterval(schedule,55);}
  }
  function unlock(){
    try{
      if(!ac){
        ac=new AudioContext();master=ac.createGain();music=ac.createGain();
        master.gain.value=enabled?.76:0;music.gain.value=0;music.connect(master);master.connect(ac.destination);
      }
      if(ac.state==='suspended')ac.resume().catch(()=>{});
    }catch{}
  }
  return {
    unlock,
    play(name){
      if(!enabled||!ac||name==='fire'&&ac.currentTime-lastFire<.13)return;
      if(name==='fire')lastFire=ac.currentTime;
      playArcadeCue(ac,master,recipe,name,ac.currentTime);
    },
    round(active,reset=false){playing=active;if(reset){chapter=0;step=0;}update();},
    chapter(number){chapter=number;},
    toggle(){
      unlock();enabled=!enabled;
      if(ac)master.gain.setTargetAtTime(enabled?.76:0,ac.currentTime,.008);
      update();return enabled;
    },
    close(){playing=false;clearInterval(timer);ac?.close().catch(()=>{});}
  };
}

// Bake the treatment once so each frame still blits one panorama on a low-power laptop.
function litScenery(image,recipe){
  if(recipe.light==='daylight')return image;
  const surface=document.createElement('canvas');surface.width=image.width;surface.height=image.height;
  const c=surface.getContext('2d'),w=surface.width,h=surface.height;
  c.drawImage(image,0,0);
  const treatments={
    sunset:['#d68b88','#ffe7ad','#aa6485'],moonlight:['#7583ae','#ddf9ff','#425779'],
    aurora:['#729aa7','#94f6cc','#6b80bc']
  };
  const [shade,shine,haze]=treatments[recipe.light];
  const grad=c.createLinearGradient(0,0,0,h);
  grad.addColorStop(0,shade);grad.addColorStop(.56,haze);grad.addColorStop(1,shade);
  c.globalCompositeOperation='multiply';c.globalAlpha=.73;c.fillStyle=grad;c.fillRect(0,0,w,h);c.globalAlpha=1;
  c.globalCompositeOperation='screen';
  const pixel=Math.max(2,Math.round(w/220));
  const px=Math.round(w*(.16+(recipe.seed%67)/100)/pixel),py=Math.round(h*.16/pixel);
  c.save();c.scale(pixel,pixel);
  const areaW=w/pixel,areaH=h/pixel;
  if(recipe.light==='aurora'){
    for(let i=0;i<areaW;i+=2){
      const y=areaH*(.28+.05*Math.sin(i*.055)+.04*Math.sin(i*.12+1.2));
      const length=3+Math.round(7*(1+Math.sin(i*.08+.7)));
      c.fillStyle='#59bca45e';c.fillRect(i,Math.round(y)-length,2,length);
      c.fillStyle=shine+'77';c.fillRect(i,Math.round(y)-1,2,1);
    }
  }else if(recipe.light==='moonlight'){
    c.fillStyle=shine;
    for(let y=-6;y<=6;y++){
      const edge=Math.floor(Math.sqrt(39-y*y));
      c.fillRect(px-edge,py+y,Math.max(1,edge+(y<0?2:0)),1);
    }
  }else if(recipe.theme!=='ocean'){
    const radius=Math.max(5,Math.round(areaW*.041));
    c.fillStyle=shine+'ae';
    for(let y=-radius;y<=radius;y++){
      if(y>1&&y%4===1)continue;
      const edge=Math.floor(Math.sqrt(radius*radius-y*y));c.fillRect(px-edge,py+y,edge*2+1,1);
    }
  }
  if(recipe.light!=='sunset'){
    for(let i=0;i<35;i++){
      const x=(i*47+recipe.seed%31)%Math.floor(areaW);
      const y=(i*17+recipe.seed%13)%Math.max(1,Math.floor(areaH*.32));
      c.fillStyle=i%4?shine+'63':shine+'aa';c.fillRect(x,y,1,1);
    }
  }
  c.restore();return surface;
}

// Half-sprites mirrored around a centre column, with a two-frame engine flame.
const hulls={
  manta:{colors:['#14264b','#345d7e','#42c7ce','#dcfff0','#f5bb5e'],half:[
    '........1','.......12','......123','.....1223','....12243','...112343','..1222333',
    '.12233223','123332123','122221123','.111..122','......125','......15.']},
  beetle:{colors:['#302646','#7b425d','#e37969','#ffe0a2','#8ce3c1'],half:[
    '......1..','.....12.1','....12212','....12323','...123343','..1223332','.12332252',
    '.12334332','.12233232','..1222322','...112121','....11.15','.......1.']},
  dart:{colors:['#252544','#534897','#9485fa','#e5f1ff','#ffa56c'],half:[
    '........1','........2','.......12','.......13','......123','......143','.....1233',
    '....12232','...122332','..1233323','.12332122','12321.125','111...15.']}
};
function drawHull(name,frame){
  const hull=hulls[name],half=hull.half,halfW=half[0].length;
  const surface=document.createElement('canvas');surface.width=halfW*2-1;surface.height=half.length+3;
  const ctx=surface.getContext('2d');
  for(const side of [-1,1]){
    half.forEach((row,y)=>[...row].forEach((ch,x)=>{
      if(ch==='.')return;
      ctx.fillStyle=hull.colors[Number(ch)-1];ctx.fillRect(halfW-1+side*(halfW-1-x),y,1,1);
    }));
    const exhaust=halfW-1+side*2;
    ctx.fillStyle=frame?'#f9dd8a':'#62d4ef';ctx.fillRect(exhaust,half.length-1,1,frame?4:2);
  }
  return surface;
}

const pixelPalettes={
  lagoon:['#102439','#1d5769','#37aaa8','#aef3d6','#ffb761'],ember:['#312338','#813c47','#e77b44','#ffe3a1','#8ee2d5'],
  orchid:['#272140','#58427d','#9d78d6','#f0d2ff','#ffbf66'],citrus:['#28333e','#526334','#adc759','#fff6a6','#dd7856'],
  frost:['#172d49','#3d628e','#6aaed4','#e0f6ff','#ffab7e'],rose:['#332138','#814564','#d57997','#ffe0db','#9adac6']
};
export function drawnSprite(sprite){
  if(!sprite||!Object.hasOwn(pixelPalettes,sprite.palette)||!Array.isArray(sprite.rows)||
      sprite.rows.length!==16||!sprite.rows.every(row=>typeof row==='string'&&/^[.1-5]{16}$/.test(row)))return null;
  const canvas=document.createElement('canvas');canvas.width=canvas.height=16;
  const ctx=canvas.getContext('2d'),palette=pixelPalettes[sprite.palette];
  sprite.rows.forEach((row,y)=>[...row].forEach((cell,x)=>{
    if(cell!=='.'){ctx.fillStyle=palette[Number(cell)-1];ctx.fillRect(x,y,1,1);}
  }));
  return canvas;
}
export function playerRecipe(recipe){
  const hero=recipe.game==='rally'?'fox':recipe.game==='blocks'?'tile':'comet';
  const fallback={hero, light:'daylight',sound:({space:'pulse',ocean:'bells',garden:'marimba'}[recipe.theme])};
  return {...recipe,...(recipe.presentation||fallback)};
}
export function mountArcade(container,recipe,{onStart,onChange}={}){
  if(recipe.game==='original'){
    let current,closed=false;
    import('./original.js').then(({mountOriginal})=>{
      if(!closed)current=mountOriginal(container,recipe,{onStart,onChange});
    }).catch(()=>{
      if(!closed)container.replaceChildren(element('p','arcade-instruction','The game player could not open. Reopen this saved game.'));
    });
    return {destroy(){closed=true;current?.destroy();}};
  }
  recipe=playerRecipe(recipe);
  const rally=recipe.game==='rally',blocks=recipe.game==='blocks';
  if(!document.querySelector('link[data-weekend-player]')){
    const style=document.createElement('link');style.rel='stylesheet';style.href=new URL('arcade.css',BASE);style.dataset.weekendPlayer='1';document.head.append(style);
  }
  container.replaceChildren();
  const main=element('section','arcade-player');main.setAttribute('aria-label',recipe.title+' arcade game');container.append(main);
  const stage=element('div','arcade-stage'),canvas=element('canvas');canvas.id='arcade-canvas';canvas.width=960;canvas.height=540;canvas.tabIndex=0;
  canvas.setAttribute('aria-label',recipe.title+' playfield');stage.append(canvas);main.append(stage);
  const ctx=canvas.getContext('2d',{alpha:false}), audio=audioBoard(recipe), controls=element('div','arcade-controls');
  const overlay=element('div','arcade-overlay'), copy=element('div','arcade-copy'), kicker=element('small'), headline=element('h2'), mission=element('p'), start=button('arcade-start','Start game',begin);
  const retry=button('arcade-retry','Play again',begin);start.className=retry.className='arcade-primary';retry.hidden=true;start.disabled=true;
  const actions=element('div','arcade-round-actions');
  actions.append(start,retry);copy.append(kicker,headline,mission,actions);
  const change=onChange?button('arcade-change','Change my game',onChange):null;
  if(change){change.hidden=true;actions.append(change);}
  overlay.append(copy);stage.append(overlay);
  const buttons=element('div','arcade-buttons'),help=element('span','arcade-instruction',rally?'← → steer · ↑ gas · ↓ brake · Space or X power':blocks?'← → move · ↑ rotate · ↓ drop slowly · Space drop':'Arrows or WASD move · Space fire · X power');
  const pause=button('arcade-pause','Pause',togglePause),sound=button('arcade-sound','Sound on',()=>{const on=audio.toggle();sound.textContent=on?'Sound on':'Sound off';sound.setAttribute('aria-pressed',String(on));});
  sound.setAttribute('aria-pressed','true');
  const fs=button('arcade-fullscreen','Fullscreen',fullscreen);
  buttons.append(pause,sound,fs);controls.append(help,buttons);main.append(controls);
  const touch=element('div','arcade-touch');main.append(touch);
  const down=new Set(),pressed=new Set(),art={};
  let game,phase='loading',disposed=false,raf,previous,accumulator=0,aim,simClock=false;
  let makeGame=rally?makeRally:makePatrol;
  const hz=1/60,assetsNeeded=blocks?[]:rally?['fox','hare','frog','raccoon','star']:['ship0','ship1','scout0','scout1','drone0','drone1','star'];
  const labels=blocks?{left:'Left',right:'Right',up:'Rotate',down:'Lower',action:'Drop'}:
    rally?{left:'Left',right:'Right',up:'Gas',down:'Brake',power:'Power'}:{left:'Left',right:'Right',action:'Fire',power:'Power'};
  for(const [key,label] of Object.entries(labels)){
    const b=element('button','',label);b.type='button';touch.append(b);
    b.onpointerdown=e=>{if(phase!=='playing')return;e.preventDefault();b.setPointerCapture(e.pointerId);hold(key);};
    b.onpointerup=b.onlostpointercapture=b.onpointercancel=()=>down.delete(key);
  }
  function hold(key){if(!down.has(key))pressed.add(key);down.add(key);}
  function resetKeys(){down.clear();pressed.clear();aim=null;}
  function fullscreen(){if(document.fullscreenElement)document.exitFullscreen()?.catch(()=>{});else main.requestFullscreen?.().catch(()=>{});}
  function keysDown(e){
    if(disposed||!main.isConnected||!main.contains(document.activeElement)||e.altKey||e.ctrlKey||e.metaKey)return;
    if(e.code==='KeyF'&&!e.repeat){e.preventDefault();fullscreen();return;}
    if(e.code==='KeyP'&&!e.repeat){e.preventDefault();togglePause();return;}
    if(e.code==='Enter'&&!e.repeat){
      if(e.target instanceof HTMLButtonElement)return;
      e.preventDefault();if(phase==='paused')togglePause();else if(['ready','won','lost'].includes(phase))begin();return;
    }
    if(phase==='playing'&&keys[e.code]){e.preventDefault();hold(keys[e.code]);}
  }
  function keysUp(e){if(keys[e.code])down.delete(keys[e.code]);}
  function blur(){resetKeys();if(phase==='playing')togglePause();}
  function hidden(){if(document.hidden)blur();}
  function pointer(e){
    if(rally||blocks)return;
    const r=canvas.getBoundingClientRect();aim={x:(e.clientX-r.left)/r.width*960,y:(e.clientY-r.top)/r.height*540};
  }
  canvas.onpointerdown=e=>{if(phase==='playing'){canvas.focus({preventScroll:true});canvas.setPointerCapture(e.pointerId);pointer(e);if(!rally&&!blocks)hold('action');}};
  canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId))pointer(e);};
  canvas.onpointerup=canvas.onlostpointercapture=()=>{aim=null;down.delete('action');};
  window.addEventListener('keydown',keysDown);window.addEventListener('keyup',keysUp);
  window.addEventListener('blur',blur);document.addEventListener('visibilitychange',hidden);
  function show(){
    overlay.hidden=phase==='playing';pause.disabled=!['paused','playing'].includes(phase);pause.textContent=phase==='paused'?'Resume':'Pause';
    retry.hidden=!['won','lost'].includes(phase);if(change)change.hidden=retry.hidden;start.hidden=!['ready','paused','loading'].includes(phase);
    start.textContent=phase==='paused'?'Resume game':'Start game';
    kicker.textContent={loading:'Opening game',ready:rally?'Four-car circuit':blocks?'Falling-block puzzle':'Three-wave patrol',paused:'Paused',won:'Round cleared',lost:'Try again'}[phase]||'';
    headline.textContent=phase==='paused'?'Take a breather':phase==='won'?(rally?'Across the line!':blocks?'Rows cleared!':'Patrol complete!'):phase==='lost'?'Round complete':recipe.title;
    mission.textContent=phase==='loading'?'Loading local artwork…':phase==='paused'?'Ready when you are.':phase==='won'||phase==='lost'?game.result():game?.initial||'';
    if(change && !change.hidden)mission.textContent+=' What would you change about the way it looks, sounds, or plays?';
  }
  function begin(){
    if(!game||disposed)return;
    if(phase==='paused'){togglePause();return;}
    game=makeGame(recipe,art,audio.play);
    resetKeys();audio.unlock();audio.play('start');audio.round(true,true);phase='playing';accumulator=0;previous=undefined;show();canvas.focus({preventScroll:true});draw();
    onStart?.();
  }
  function togglePause(){
    if(!['playing','paused'].includes(phase))return;
    phase=phase==='playing'?'paused':'playing';audio.round(phase==='playing');resetKeys();accumulator=0;previous=undefined;show();
    if(phase==='playing')canvas.focus({preventScroll:true});
  }
  function tick(){
    if(phase!=='playing')return;
    game.step(hz,{left:down.has('left'),right:down.has('right'),up:down.has('up'),down:down.has('down'),action:down.has('action'),powerPressed:pressed.has('power'),actionPressed:pressed.has('action'),upPressed:pressed.has('up'),leftPressed:pressed.has('left'),rightPressed:pressed.has('right'),aim});pressed.clear();
    audio.chapter(game.s.chapter||0);
    if(game.s.phase!=='playing'){phase=game.s.phase;audio.round(false);audio.play(phase);resetKeys();show();retry.focus({preventScroll:true});}
  }
  function text(value,x,y,size,color='#fff',align='left',weight='700'){
    ctx.textAlign=align;ctx.font=weight+' '+size+'px system-ui, sans-serif';ctx.fillStyle=color;ctx.fillText(value,x,y);ctx.textAlign='left';
  }
  function draw(){
    if(!game)return;
    ctx.clearRect(0,0,960,540);ctx.save();game.draw(ctx);ctx.restore();
    if(blocks||phase==='loading'||phase==='ready')return;
    const s=game.s,gr=ctx.createLinearGradient(0,0,0,103);gr.addColorStop(0,'#080f21ea');gr.addColorStop(.5,'#10172abf');gr.addColorStop(1,'#10172a00');
    ctx.fillStyle=gr;ctx.fillRect(0,0,960,103);
    text(recipe.title,22,31,22);text((s.chapter+1)+'/3  '+recipe.chapters[s.chapter].name,22,56,15,'#bcefea');
    text(game.hud().join('     ·     '),480,34,17,'#f2f4ed','center');
    text(String(Math.max(0,Math.ceil(game.duration-s.elapsed)))+' s',938,31,23,'#fff','right');
    text(recipe.power.toUpperCase()+' ×'+s.charge,938,55,14,'#b7f485','right');
    const progress=rally?s.distance/game.trackLength:s.elapsed/46.5;
    ctx.fillStyle='#b1d5e745';ctx.fillRect(23,68,202,4);ctx.fillStyle='#baf585';ctx.fillRect(23,68,202*Math.min(1,progress),4);
    if(s.notice>0&&phase==='playing'){ctx.font='700 18px system-ui';const w=ctx.measureText(s.toast).width+40;ctx.fillStyle='#142036dd';ctx.fillRect(480-w/2,78,w,34);text(s.toast,480,101,18,'#f0ffcb','center');}
  }
  function frame(t){
    if(disposed)return;
    if(!simClock&&previous!==undefined&&phase==='playing'){
      accumulator+=Math.min((t-previous)/1000,.10);
      while(accumulator>=hz){tick();accumulator-=hz;}
      draw();
    }
    previous=t;raf=requestAnimationFrame(frame);
  }
  const renderState=()=>JSON.stringify({phase,title:recipe.title,game:recipe.game,theme:recipe.theme,power:recipe.power,hero:recipe.hero,light:recipe.light,sound:recipe.sound,
    ...(game?{elapsed:+game.s.elapsed.toFixed(2),duration:game.duration,...(recipe.chapters?{chapter:game.s.chapter+1,chapterName:recipe.chapters[game.s.chapter].name}:{}),score:game.s.score,...game.stats()}:{}),
    coordinates:rally?'x normalized: -1 left edge, +1 right edge; positive distance forwards':'origin top-left; 960x540; x right, y down'});
  const advance=ms=>{if(disposed||!Number.isFinite(ms)||ms<=0)return;simClock=true;for(let i=0;i<Math.max(1,Math.round(Math.min(ms,65000)/1000/hz));i++)tick();draw();};
  window.render_game_to_text=renderState;window.advanceTime=advance;
  art.custom=drawnSprite(recipe.sprite);
  async function loadAssets(){
    if(blocks){makeGame=(await import('./blocks.js')).makeBlocks;return;}
    await Promise.all([...assetsNeeded,'scenery'].map(async name=>{
    if(!rally && name.startsWith('ship') && recipe.hero!=='comet'){
      art[name]=drawHull(recipe.hero,Number(name.slice(-1)));
    }else{
      const img=await picture(name==='scenery'?recipe.game+'-'+recipe.theme:name);
      art[name]=name==='scenery'?litScenery(img,recipe):img;
    }
    }));
  }
  loadAssets().then(()=>{
    if(disposed)return;
    game=makeGame(recipe,art,audio.play);phase='ready';start.disabled=false;show();draw();
  }).catch(()=>{if(!disposed){phase='error';show();kicker.textContent='Game artwork';headline.textContent='Please reopen this game';mission.textContent='The pictures could not be loaded from this laptop.';}});
  show();raf=requestAnimationFrame(frame);
  return {destroy(){
    disposed=true;cancelAnimationFrame(raf);audio.close();window.removeEventListener('keydown',keysDown);window.removeEventListener('keyup',keysUp);
    window.removeEventListener('blur',blur);document.removeEventListener('visibilitychange',hidden);
    if(window.render_game_to_text===renderState){delete window.render_game_to_text;delete window.advanceTime;}
    main.remove();
  }};
}
