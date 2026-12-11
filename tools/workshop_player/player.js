'use strict';

// One isolated game at a time. The page never receives source, USB paths or binaries.
(() => {
  let targets = () => [];
  let current = null;
  const dialog = document.createElement('dialog');
  dialog.id = 'handheld';
  dialog.setAttribute('aria-labelledby','hand-title');
  dialog.innerHTML = `
    <div class="hand-header">
      <div><small id="hand-system"></small><h2 id="hand-title"></h2></div>
      <div class="hand-tools">
        <button id="hand-sound" aria-pressed="true">Sound on</button>
        <button id="hand-restart">Restart</button>
        <button id="hand-flash">Flash…</button>
        <button id="hand-close" aria-label="Close game">×</button>
      </div>
    </div>
    <div id="hand-stage">
      <canvas id="hand-display" tabindex="0" aria-label="Game screen" hidden></canvas>
      <div id="hand-state" role="status"></div>
    </div>
    <div id="hand-controls">
      <div class="hand-dpad">
        <button data-key="1" aria-label="Up">↑</button>
        <button data-key="4" aria-label="Left">←</button>
        <button data-key="2" aria-label="Down">↓</button>
        <button data-key="8" aria-label="Right">→</button>
      </div>
      <div class="hand-middle">
        <button data-key="128">Select</button><button data-key="64">Start</button>
      </div>
      <div class="hand-ab">
        <button data-key="32">B</button><button data-key="16">A</button>
      </div>
    </div>
    <div id="hand-keys"></div>
    <div id="hand-send" hidden>
      <p id="hand-hint"></p>
      <label for="hand-target">USB connected to</label>
      <div class="hand-host"><select id="hand-target"></select><button id="hand-scan">Rescan USB</button></div>
      <p id="hand-result" role="status"></p>
      <div id="hand-ports"></div>
      <div class="hand-footer"><button id="hand-back">Play game</button><button id="hand-done">Close</button></div>
    </div>`;
  document.body.append(dialog);
  const $ = id => dialog.querySelector('#hand-'+id);
  const canvas = $('display');
  const ctx = canvas.getContext('2d', {alpha:false});
  const keys = {ArrowUp:1,KeyW:1,ArrowDown:2,KeyS:2,ArrowLeft:4,KeyA:4,ArrowRight:8,KeyD:8,
    Space:16,KeyZ:16,KeyX:32,ShiftLeft:32,ShiftRight:32,Enter:64,KeyP:64,KeyQ:128,Backspace:128};
  const controls = [...dialog.querySelectorAll('[data-key]')];
  const delay = ms => new Promise(resolve => setTimeout(resolve,ms));
  const headers = {'Content-Type':'application/json','X-Workshop-Screen':'1'};
  async function call(op, body) {
    const response = await fetch('manager/player/'+op,{method:'POST',credentials:'same-origin',
      headers,body:JSON.stringify(body),keepalive:op==='stop',
      signal:AbortSignal.timeout(op==='start'?65000:op==='frame'?12000:30000)});
    if (!response.ok) {
      const detail = await response.json().catch(()=>({}));
      throw new Error(detail.error || 'Reopen Laptop Manager and try again.');
    }
    return op==='frame' ? response.arrayBuffer() : response.json();
  }
  function message(error) {
    return error.name === 'Error' ? error.message : 'Connection interrupted. Check the manager and try again.';
  }
  function release() {
    const game = current;
    current = null;
    if (!game) return;
    if (game.session) call('stop',{session:game.session}).catch(()=>{});
    if (game.audio) game.audio.close().catch(()=>{});
    for (const key of controls) key.classList.remove('held');
  }
  function clearInput() {
    if (!current?.playing) return;
    current.held.clear();
    current.tap = 0;
    current.touch = current.click = null;
    controls.forEach(k=>k.classList.remove('held'));
  }
  function change(code,bit) {
    if (!current?.playing) return;
    if (bit) {
      current.held.set(code,bit);
      current.tap |= bit;
    } else current.held.delete(code);
    const mask = [...current.held.values()].reduce((a,b)=>a|b,0);
    controls.forEach(k=>k.classList.toggle('held',!!(Number(k.dataset.key)&mask)));
  }
  dialog.addEventListener('keydown',e=>{
    if (!current?.playing || !keys[e.code] || e.metaKey || e.ctrlKey || e.altKey) return;
    if ((e.code==='Space'||e.code==='Enter') && e.target.closest('.hand-tools')) return;
    e.preventDefault();
    if (!e.repeat) change(e.code,keys[e.code]);
  });
  dialog.addEventListener('keyup',e=>change(e.code,0));
  for (const key of controls) {
    key.onpointerdown = e=>{
      e.preventDefault();
      key.setPointerCapture(e.pointerId);
      change(e.pointerId,Number(key.dataset.key));
      canvas.focus({preventScroll:true});
    };
    key.onlostpointercapture = key.onpointercancel = key.onpointerup = e=>change(e.pointerId,0);
    key.onclick = e=>{ if (!e.detail && current?.playing) current.tap |= Number(key.dataset.key); };
  }
  canvas.onpointerdown = canvas.onpointermove = e=>{
    if (!current?.playing || current.core || !e.isPrimary || !e.buttons) return;
    const rect = canvas.getBoundingClientRect();
    const pos = [Math.max(0,Math.min(319,Math.floor((e.clientX-rect.left)*320/rect.width))),
                 Math.max(0,Math.min(199,Math.floor((e.clientY-rect.top)*200/rect.height)))];
    if (e.type==='pointerdown') {
      canvas.setPointerCapture(e.pointerId);
      current.click = pos;
    }
    current.touch = pos;
  };
  canvas.onlostpointercapture = canvas.onpointerup = canvas.onpointercancel = ()=>{if (current) current.touch=null;};
  window.addEventListener('blur',clearInput);
  window.addEventListener('pagehide',release);
  window.addEventListener('hashchange',()=>{if (current && !current.busy) dialog.close();});
  dialog.oncancel = e=>{if(current?.busy) e.preventDefault();};
  dialog.onclose = ()=>{if (!dialog.open) release();};
  $('close').onclick = $('done').onclick = ()=>{ if (!current?.busy) dialog.close(); };

  function audioFrame(game, buffer, tones, samples) {
    const a = game.audio;
    if (!a || a.state !== 'running' || !game.sound) return;
    const t = a.currentTime;
    const wave = ['square','triangle','sine'];
    for (let i=0;i<tones;i++) {
      const [hz,ms,level,shape] = new Uint16Array(buffer,4+i*8,4);
      if (!hz || !ms || !level) continue;
      const note = a.createOscillator(), envelope = a.createGain();
      note.type = wave[shape] || 'triangle';
      note.frequency.value = Math.min(8000,hz);
      const end = t+Math.min(2,ms/1000);
      envelope.gain.setValueAtTime(Math.min(level,10)*.014,t);
      envelope.gain.linearRampToValueAtTime(0,end);
      note.connect(envelope).connect(game.gain);
      note.start(t);
      note.stop(end);
    }
    if (samples && game.until < t+.3) {
      const pcm = new Int16Array(buffer,4+tones*8,2*samples);
      const block = a.createBuffer(2,samples,16000);
      for (let channel=0;channel<2;channel++) {
        const data = block.getChannelData(channel);
        for (let i=0;i<samples;i++) data[i] = pcm[2*i+channel]/32768;
      }
      const source = a.createBufferSource();
      source.buffer=block;
      source.connect(game.gain);
      const begin = game.until<t ? t+.055 : game.until;
      source.start(begin);
      game.until = begin+block.duration;
    }
  }
  function draw(game, packet) {
    const [tones,samples] = new Uint16Array(packet,0,2);
    const offset = 4+tones*8+samples*4;
    if (tones>16 || samples>2048 || packet.byteLength!==offset+game.pixels.data.length/2)
      throw new Error('Game frame was interrupted. Choose Restart.');
    const rgb = new Uint16Array(packet,offset);
    const out = game.pixels.data;
    for (let i=0,j=0;i<rgb.length;i++,j+=4) {
      const c=rgb[i];
      out[j]=(c>>11)*255/31;
      out[j+1]=((c>>5)&63)*255/63;
      out[j+2]=(c&31)*255/31;
      out[j+3]=255;
    }
    ctx.putImageData(game.pixels,0,0);
    audioFrame(game,packet,tones,samples);
  }
  async function run(game) {
    const start = await call('start',{game:game.source});
    if (current!==game) return call('stop',{session:start.session});
    game.session = start.session;
    canvas.width=start.width;
    canvas.height=start.height;
    game.pixels=ctx.createImageData(start.width,start.height);
    let last=performance.now(), deadline=last;
    while (current===game) {
      const now=performance.now();
      const elapsed = Math.min(100,Math.max(1,Math.round(now-last)));
      last=now;
      const mask = [...game.held.values()].reduce((a,b)=>a|b,game.tap);
      const touch = game.click || game.touch;
      game.tap=0;
      game.click=null;
      const frame=await call('frame',{session:game.session,input:[mask,touch?1:0,...(touch||[0,0]),elapsed]});
      if (game!==current) return;
      draw(game,frame);
      if (canvas.hidden) {
        $('state').hidden=true;
        canvas.hidden=false;
        game.playing=true;
        canvas.focus({preventScroll:true});
      }
      deadline += 1000/30;
      if (deadline < performance.now()) deadline=performance.now();
      await delay(Math.max(0, deadline-performance.now()));
    }
  }
  function show(title,source,flash) {
    release();
    const game = current = {title, source, core:source.device==='core2-faces', held:new Map(),tap:0,until:0};
    const system = game.core ? 'Core2 FACES' : 'Tab5';
    $('title').textContent=title;
    $('system').textContent=(flash?'Flash game':'Playing on this Mac')+'  ·  '+system;
    $('send').hidden=!flash;
    for (const id of ['stage','controls','keys','sound','restart','flash']) $(id).hidden=flash;
    $('close').disabled=false;
    $('flash').onclick=()=>show(title,source,true);
    $('restart').onclick=$('back').onclick=()=>show(title,source,false);
    if (!dialog.open) dialog.showModal();
    if (flash) return chooseUSB(game,system);
    canvas.hidden=true;
    $('state').hidden=false;
    $('state').textContent='Opening '+system+' game…';
    $('keys').textContent='Arrows to move  ·  Z / Space for A  ·  X for B  ·  Enter to start  ·  Q for '+(game.core?'Select':'Back')+'  ·  Esc to close';
    dialog.querySelector('[data-key="128"]').textContent=game.core?'Select':'Back';
    try {
      game.audio=new AudioContext();
      game.gain=game.audio.createGain();
      game.gain.connect(game.audio.destination);
      game.audio.resume().catch(()=>{});
    } catch { $('sound').hidden=true; }
    game.sound=true;
    $('sound').textContent='Sound on';
    $('sound').setAttribute('aria-pressed','true');
    $('sound').onclick=()=>{
      game.sound=!game.sound;
      game.gain.gain.value=Number(game.sound);
      if (game.sound) game.audio.resume().catch(()=>{});
      $('sound').textContent=game.sound?'Sound on':'Muted';
      $('sound').setAttribute('aria-pressed',String(game.sound));
      canvas.focus({preventScroll:true});
    };
    run(game).catch(error=>{
      if (current!==game) return;
      clearInput();
      game.playing=false;
      canvas.hidden=true;
      $('state').hidden=false;
      $('state').textContent=message(error);
    });
  }

  function chooseUSB(game,system) {
    $('hint').textContent=game.core ? 'Open Games on the Core2 and plug it in with a USB data cable. Other games stay in place.'
      : 'Leave the microSD card in the Tab5, exit USB Drive mode and connect the USB data cable. Only this game is sent.';
    const select=$('target');
    const stations = targets();
    select.replaceChildren(new Option('This Mac','local'),...stations.map(row=>new Option(row.name,row.id)));
    if (stations.some(row=>row.id===game.source.station)) select.value=game.source.station;
    const busy=value=>{
      game.busy=value;
      for (const id of ['target','scan','back','done','close']) $(id).disabled=value;
    };
    busy(false);
    async function install(port,target) {
      if (game.busy || game!==current || target!==select.value) return;
      busy(true);
      $('ports').replaceChildren();
      $('result').textContent='Checking the selected game…';
      try {
        const {job}=await call('flash',{game:game.source,target,port});
        while (game===current) {
          await delay(800);
          const result=await call('status',{job});
          if (result.state==='done') {
            $('result').textContent=(result.written?'Installed and verified on ':'Already installed and verified on ')+system+' · SHA-256 '+result.sha256.slice(0,12);
            return;
          }
          if (result.state==='error') throw new Error(result.message);
          if (result.state==='sending') $('result').textContent='Sending and verifying the game. Keep the cable connected.';
        }
      } catch(error) {
        $('result').textContent=message(error);
      } finally { busy(false); }
    }
    let generation=0;
    async function scan() {
      const token=++generation, target=select.value;
      $('ports').replaceChildren();
      $('scan').disabled=true;
      $('result').textContent='Looking for a '+system+' connection…';
      try {
        const {ports}=await call('ports',{target,game:game.source});
        if (current!==game || generation!==token) return;
        $('result').textContent=ports.length?'Choose the port to install this game. The console is checked before writing.'
          :'No matching USB connection found. Check the cable or choose another laptop, then rescan.';
        for (const item of ports) {
          const row=document.createElement('div'), button=document.createElement('button');
          button.className='primary';
          button.textContent='Flash to '+system;
          button.onclick=()=>install(item.port,target);
          row.append(item.name,button);
          $('ports').append(row);
        }
      } catch(error) {
        if (current===game && generation===token) $('result').textContent=message(error);
      } finally {
        if (current===game && generation===token) $('scan').disabled=false;
      }
    }
    select.onchange=$('scan').onclick=scan;
    scan();
  }
  window.WorkshopPlayer = {
    targets:callback=>{targets=callback;},
    buttons(parent,title,source) {
      const actions = document.createElement('span');
      actions.className = 'hand-actions';
      for (const flash of [false,true]) {
        const button = document.createElement('button');
        button.className=flash?'hand-flash':'hand-play';
        button.textContent=flash?'Flash…':'Play';
        button.setAttribute('aria-label',(flash?'Flash ':'Play ')+title);
        button.onclick=()=>show(title,source,flash);
        actions.append(button);
      }
      parent.append(actions);
    }
  };
})();
