// The native Workshop owns the project, checked game and USB operation. The
// browser keeps only references so reloading a page can safely read their status.
const el=id=>document.getElementById(id);
const deviceName={p4:'Tab5',core2:'Core2'};
const storageKey=target=>'gcai.weekend.handheld-result.v1.'+target;
const installKey=id=>'gcai.weekend.handheld-install.v1.'+id;
const building=game=>['queued','building','checking'].includes(game?.phase);
function receipt(game){
  if(game?.phase!=='ready' || game.selected===false || !game.creationId || !game.sourceHash)return null;
  const job=game.autoInstall;
  return job && (!job.sourceHash || job.sourceHash===game.sourceHash)?job:null;
}
function installing(game){
  const job=receipt(game);
  return job?.probing===true || ['waiting-for-build','installing'].includes(job?.phase);
}
const creator=game=>typeof game.creatorFirstName==='string'?game.creatorFirstName.trim():'';
const text=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
const elapsed=clock=>clock.time+(clock.running?performance.now()-clock.at:0);
function duration(clock){
  const seconds=Math.floor(elapsed(clock)/1000);
  const minutes=Math.floor(seconds/60);
  const start=minutes<60?String(minutes):Math.floor(minutes/60)+':'+String(minutes%60).padStart(2,'0');
  return start+':'+String(seconds%60).padStart(2,'0');
}
// Each new feature pass gets its own intent, even when the creation is reused.
// Keep fractional seconds across polls and use the verified total at completion.
function reconcile(clock,game){
  const id=game.intentId||game.callId;
  const seconds=game.elapsedSeconds;
  const reported=Number.isSafeInteger(seconds)&&seconds>=0?seconds*1000:null;
  if(clock?.id!==id)clock=null;
  if(!clock && reported===null)return null;
  const running=building(game),done=['ready','failed'].includes(game.phase);
  if(clock?.done && done)return clock;
  const local=clock?elapsed(clock):0;
  const time=running?Math.max(local,reported??0):reported??local;
  return {id,time,at:performance.now(),running,done};
}
function pause(clock){
  if(clock?.running){clock.time=elapsed(clock);clock.running=false;}
}
function fromStorage(key){
  try{return JSON.parse(sessionStorage.getItem(key));}catch{return null;}
}
function store(key,item){
  try{if(item)sessionStorage.setItem(key,JSON.stringify(item));else sessionStorage.removeItem(key);}catch{}
}
async function api(action,body){
  const response=await fetch('/api/game/'+action,{method:'POST',cache:'no-store',
    headers:{'Content-Type':'application/json','X-Weekend-Action':'1'},
    body:JSON.stringify(body),signal:AbortSignal.timeout(15000)});
  const result=await response.json();
  if(!response.ok)throw Object.assign(Error(result.message||result.error||'Workshop could not finish this request.'),{status:response.status});
  return result;
}
function errorText(error){
  return error.name==='TimeoutError'||error instanceof TypeError?'Workshop did not answer. Check the connection and try again.':error.message;
}
export function handheldResults({show,poster,iterate,newGame}){
  let active=null,game=null,visit=0,pollTimer=null,refreshing=false,failed=false,ports=[],transfer=null,transferMode='closed',actionBusy=false;
  let shelfRequest=0,installTimer=null,lastPosterTitle='',shelfTimer=null,shelfTarget=null;
  let clock=null,tickTimer=null;
  const shelf=new Map();
  const shelfVisible=()=>!active && !el('intro').hidden;
  const ready=()=>!failed && game?.phase==='ready' &&
    typeof game.sourceHash==='string' && Boolean(game.sourceHash && game.creationId);
  const canInstall=()=>ready() && game.selected!==false;
  const canOpen=()=>!failed && game?.selected===false && game.creationId && (ready() || game.phase==='failed');
  function tick(){
    clearTimeout(tickTimer);
    if(document.hidden)return;
    let running=false;
    function paint(node,value){
      if(!value)return;
      text(node,duration(value));
      running ||= value.running;
    }
    if(active)paint(el('build-elapsed'),clock);
    if(shelfVisible())for(const row of shelf.values())paint(row.time,row.clock);
    if(running)tickTimer=setTimeout(tick,500);
  }
  const delivery=()=>canInstall()?receipt(game):null;
  function automaticStatus(){
    const job=delivery(),phase=job?.phase,name=deviceName[active.target];
    const complete=phase==='complete' && job.checksumVerified===true;
    const label=job?.probing?'Looking for your '+name+'…':{
      'waiting-for-build':'Getting ready to install on '+name+'…',
      'waiting-for-device':'Connect your '+name+' to install this game.','choose-device':'Choose the handheld for this installation.',
      installing:'Installing your checked game on '+name+'…',
      complete:complete?'Installation verified on '+name+'.':'Workshop has not verified this installation.',
      failed:'Automatic installation stopped. Check the cable and try the install button.',
      superseded:'A newer version is being checked.'}[phase];
    el('automatic-delivery').hidden=!label;
    if(!label)return;
    const percent=Number.isFinite(job.percent)?Math.max(0,Math.min(100,Math.round(job.percent))):null;
    text(el('delivery-status'),(phase==='complete'?label:job.message||label)+(phase==='installing' && percent!==null?' '+percent+'%.':''));
    const progress=el('delivery-progress');progress.hidden=phase!=='installing';
    if(percent===null)progress.removeAttribute('value');else progress.value=percent;
  }
  const epoch=()=>visit;
  const valid=n=>n===visit && active!==null;
  const owned=()=>({target:active.target,callId:game.callId,creationId:game.creationId,sourceHash:game.sourceHash});
  function stop(){
    ++visit;++shelfRequest;
    clearTimeout(pollTimer);clearTimeout(installTimer);clearTimeout(tickTimer);clearTimeout(shelfTimer);
    shelf.clear();clock=null;el('build-clock').hidden=true;el('build-activity').hidden=true;
    active=game=transfer=null;refreshing=actionBusy=failed=false;ports=[];transferMode='closed';
  }
  function saved(target){
    const item=fromStorage(storageKey(target));
    return item?.target===target && (item.creationId || item.callId)?item:null;
  }
  function controls(){
    const selected=canInstall(),working=building(game) && !failed;
    el('build-activity').hidden=!working;
    // A reload cannot abandon a writer before its first status report.
    const sending=installing(game) || ['sending','submitting'].includes(transferMode);
    el('result-library').hidden=!failed || Boolean(game);
    el('result-new').disabled=!game || building(game) || actionBusy || sending;
    for(const id of ['result-install','result-features','result-remix']){
      el(id).hidden=!selected;el(id).disabled=actionBusy || refreshing || transferMode!=='closed' || sending;
    }
    el('result-iteration-tip').hidden=!selected;
    text(el('result-iteration-tip'),sending
      ? 'Keep your handheld connected. You can make changes or a new game when this step finishes.'
      : 'Add Features changes this game. Remix starts a separate copy.');
    el('result-open').hidden=!canOpen();
    el('result-open').disabled=actionBusy||refreshing;
    el('result-check').disabled=refreshing||actionBusy||!['closed','ports','done'].includes(transferMode);
  }
  function armStatus(){
    clearTimeout(pollTimer);
    if(!active || document.hidden || transferMode!=='closed')return;
    const pace=installing(game)?1250:game?.phase==='ready' && !['waiting-for-build','waiting-for-device','choose-device'].includes(delivery()?.phase)?10000:2500;
    pollTimer=setTimeout(refresh,pace);
  }
  async function refresh(){
    if(!active || refreshing || actionBusy)return;
    refreshing=true;controls();
    const n=epoch();
    try{
      const latest=await api('status',{target:active.target,callId:active.callId});
      if(!valid(n))return;
      if(latest.target!==active.target || (active.creationId && latest.creationId && latest.creationId!==active.creationId))
        throw Error('The selected game changed. Open it again from Your games.');
      if(game?.sourceHash && latest.sourceHash!==game.sourceHash && transferMode==='ports')closeTransfer();
      game=latest;failed=false;
      clock=reconcile(clock,game);el('build-clock').hidden=!clock;
      tick();automaticStatus();
      if(latest.creationId)active.creationId=latest.creationId;
      if(latest.callId)active.callId=latest.callId;
      if(latest.title)active.title=latest.title;
      store(storageKey(active.target),active);
      const title=active.title||'Your game';
      text(el('result-title'),title);
      text(el('result-creator'),creator(latest)?'By '+creator(latest):'');
      if(title!==lastPosterTitle){lastPosterTitle=title;poster(title);}
      const messages={ready:'Your game passed its checks and is ready to install.',queued:'Cody is getting ready to build your game.',
        building:'Your game is building.',checking:'Workshop is checking your game.',
        failed:'This version needs a fix. Open Workshop to repair it.',unavailable:'Workshop has not confirmed this game yet.'};
      const device=deviceName[active.target],installed=delivery()?.phase==='complete' && delivery()?.checksumVerified===true;
      text(el('result-status'),installed
        ? 'Open Games on your '+device+', then choose '+title+' to play.'
        : latest.message||messages[latest.phase]||'Workshop is getting your game ready.');
      el('result-install').textContent='Install on '+device+(installed?' again':'');
      if(!transfer && canInstall()){
        const pending=fromStorage(installKey(latest.creationId));
        if(pending && pending.target===active.target && pending.creationId===latest.creationId && pending.sourceHash===latest.sourceHash){
          transfer=pending;void checkInstall();
        }
      }
    }catch(error){
      if(valid(n)){failed=true;pause(clock);tick();automaticStatus();text(el('result-status'),errorText(error));}
    }finally{if(valid(n)){refreshing=false;controls();armStatus();}}
  }
  function enter(reference,message=''){
    stop();active={...reference};
    el('transfer-panel').hidden=true;el('automatic-delivery').hidden=true;el('result-notice').textContent=message;
    show('handheld-result');lastPosterTitle=active.title||'Your game';poster(lastPosterTitle);
    el('result-device').textContent=deviceName[active.target]+' game';
    el('result-install').textContent='Install on '+deviceName[active.target];
    el('result-title').textContent=active.title||'Your game';
    el('result-creator').textContent='';
    el('result-status').textContent='Checking your saved game…';
    el('result-title').focus();store(storageKey(active.target),active);
    controls();void refresh();
  }
  async function select(){
    if(!active || actionBusy || refreshing || !canOpen())return;
    const n=epoch();actionBusy=true;controls();
    try{
      await api('open',owned());
      if(valid(n)){actionBusy=false;await refresh();}
    }catch(error){if(valid(n))el('result-status').textContent=errorText(error);}
    finally{if(valid(n)){actionBusy=false;controls();}}
  }
  function closeTransfer(){
    clearTimeout(installTimer);transferMode='closed';ports=[];
    el('transfer-panel').hidden=true;controls();armStatus();
  }
  function transferView(mode,text=''){
    transferMode=mode;clearTimeout(pollTimer);
    el('transfer-panel').hidden=false;el('transfer-title').textContent='Install on '+deviceName[active.target];
    el('transfer-status').textContent=text;
    for(const id of ['transfer-label','transfer-port'])el(id).hidden=mode!=='ports';
    el('transfer-confirm').hidden=mode!=='ports';el('transfer-confirm').disabled=actionBusy||!el('transfer-port').value;
    el('transfer-progress').hidden=mode!=='sending';
    el('transfer-retry').hidden=!['unknown','error','empty'].includes(mode);
    el('transfer-retry').textContent=transfer?'Check installation':'Find my handheld';
    el('transfer-cancel').hidden=mode==='sending'||mode==='submitting';
    controls();
  }
  async function findPorts(){
    if(!active || !canInstall() || refreshing || actionBusy || installing(game))return;
    const n=epoch();actionBusy=true;ports=[];
    transferView('finding','Looking for a connected '+deviceName[active.target]+'…');
    el('transfer-title').focus();
    try{
      const result=await api('ports',owned());
      if(!valid(n)||transferMode!=='finding')return;
      if(!Array.isArray(result.ports))throw Error(result.message||'Workshop could not list handhelds.');
      ports=result.ports.filter(p=>typeof p.port==='string'&&typeof p.identity==='string');
      const picker=el('transfer-port');picker.replaceChildren(new Option('Choose your handheld',''));
      for(const p of ports)picker.add(new Option(p.label?p.port+' · '+p.label:p.port,p.identity));
      if(ports.length===1)picker.value=ports[0].identity;
      actionBusy=false;
      transferView(ports.length?'ports':'empty',ports.length?'Confirm this handheld to install the checked game.':('Connect your '+deviceName[active.target]+' with a USB data cable, then choose Find my handheld.'));
    }catch(error){if(valid(n))transferView('error',errorText(error));}
    finally{if(valid(n)){actionBusy=false;controls();}}
  }
  function displayTransfer(result){
    if(result.operationId){transfer.operationId=result.operationId;store(installKey(transfer.creationId),transfer);}
    if(result.phase==='complete' && result.checksumVerified===true){
      store(installKey(transfer.creationId),null);transfer=null;
      transferView('done',result.message||'Installation verified. Your game is on the handheld.');return;
    }
    if(result.phase==='failed'){
      store(installKey(transfer.creationId),null);transfer=null;
      transferView('error',result.message||'The installation stopped. Check the cable and try again.');return;
    }
    if(result.busy===false || result.phase==='complete' || result.phase==='unavailable'){
      transferView('unknown',result.message||'Workshop has not verified that transfer yet. Check its status again.');return;
    }
    transferView('sending',result.message||'Installing your game. Keep the handheld connected.');
    const bar=el('transfer-progress');
    if(Number.isFinite(result.percent)){bar.value=Math.max(0,Math.min(100,result.percent));}else bar.removeAttribute('value');
    clearTimeout(installTimer);installTimer=setTimeout(checkInstall,1250);
  }
  async function checkInstall(){
    if(!active||!transfer||actionBusy||!canInstall())return;
    const n=epoch();actionBusy=true;
    transferView('sending','Checking your installation…');
    try{
      const {target,callId,creationId,sourceHash,requestId}=transfer;
      const result=await api('install-status',{target,callId,creationId,sourceHash,requestId});
      if(valid(n))displayTransfer(result);
    }catch(error){if(valid(n))transferView('unknown',errorText(error));}
    finally{if(valid(n)){actionBusy=false;controls();}}
  }
  async function confirm(){
    if(actionBusy || refreshing || transferMode!=='ports' || !active || !canInstall() || transfer)return;
    const port=ports.find(p=>p.identity===el('transfer-port').value);
    if(!port)return;
    const n=epoch();actionBusy=true;
    const job=delivery();
    const resume=job && !['complete','failed','superseded'].includes(job.phase);
    transfer={...owned(),requestId:resume?job.requestId:crypto.randomUUID()};
    store(installKey(transfer.creationId),transfer);
    transferView('submitting','Starting the installation…');el('transfer-progress').removeAttribute('value');
    try{
      const result=await api('install',{...transfer,port:port.port,portIdentity:port.identity});
      if(valid(n))displayTransfer(result);
    }catch(error){
      if(valid(n)){
        if(error.status>=400 && error.status<500){store(installKey(transfer.creationId),null);transfer=null;}
        transferView(transfer?'unknown':'error',errorText(error));
      }
    }finally{if(valid(n)){actionBusy=false;controls();}}
  }
  function gateInterview(locked){
    el('start').disabled=locked;
    el('saved-ideas').inert=locked;
  }
  function renderShelf(target,items){
    const list=el('handheld-games');
    const phases={queued:'Starting',building:'Building',checking:'Testing',ready:'Ready',failed:'Needs a fix',unavailable:'Saved'};
    const current=items.find(item=>item.selected!==false && (building(item) || installing(item)));
    const games=items.filter(item=>item.target===target && item!==current);
    if(current)games.unshift(current);
    gateInterview(Boolean(current));
    text(el('library-status'),current?'Choose '+current.title+' to see how it’s going. You can start a new game when this step finishes.':'');
    const keep=new Set();
    for(const [index,item] of games.entries()){
      const key=item.creationId;
      keep.add(key);
      let row=shelf.get(key);
      if(!row){
        const button=document.createElement('button'),name=document.createElement('span');
        const author=document.createElement('small'),title=document.createElement('span');
        const state=document.createElement('span'),phase=document.createElement('span'),time=document.createElement('time');
        button.type='button';state.className='shelf-state';time.setAttribute('aria-live','off');
        name.append(title,author);state.append(phase,time);button.append(name,state);
        row={button,title,author,phase,time};shelf.set(key,row);
      }
      const working=item===current;
      row.clock=working && building(item)?reconcile(row.clock,item):null;
      row.time.hidden=!row.clock;
      text(row.title,item.title);text(row.author,creator(item)?'By '+creator(item):'');
      const label=installing(item)?(receipt(item).phase==='installing'?'Installing':'Finding console'):phases[item.phase];
      text(row.phase,(item.target===target?'':deviceName[item.target]+' · ')+(label||'Saved'));
      row.button.classList.toggle('working',working);
      row.button.disabled=Boolean(current && !working);
      row.button.onclick=()=>{
        if(row.button.disabled)return;
        el('target').value=item.target;
        enter({target:item.target,callId:item.callId,creationId:key,title:item.title});
      };
      if(list.children[index]!==row.button)list.insertBefore(row.button,list.children[index]||null);
    }
    for(const [key,row] of shelf){
      if(!keep.has(key)){row.button.remove();shelf.delete(key);}
    }
    el('handheld-library').hidden=!games.length;
    tick();
    return Boolean(current);
  }
  async function readShelf(target){
    clearTimeout(shelfTimer);
    if(!deviceName[target] || !shelfVisible() || document.hidden)return;
    const request=++shelfRequest;
    const current=()=>request===shelfRequest && shelfVisible();
    try{
      // The one writer is shared by both consoles. Also check for a running
      // game after a cold start or a New Game link with no tab state.
      const result=await api('list',{});
      if(!current())return;
      const games=result.games.filter(g=>deviceName[g.target] && g.callId && g.creationId && g.title);
      el('refresh-games').hidden=true;
      if(renderShelf(target,games))shelfTimer=setTimeout(()=>readShelf(target),4000);
    }catch{
      if(!current())return;
      for(const row of shelf.values())pause(row.clock);
      tick();
      gateInterview(true);
      text(el('library-status'),'Checking your games before you start. Workshop will try again.');
      el('refresh-games').hidden=false;
      shelfTimer=setTimeout(()=>readShelf(target),6000);
    }
  }
  async function library(target){
    const request=++shelfRequest;
    clearTimeout(shelfTimer);shelfTarget=target;shelf.clear();
    el('handheld-library').hidden=!deviceName[target];el('handheld-games').replaceChildren();
    el('library-status').textContent='Checking your games…';el('refresh-games').hidden=true;
    // Archiving the last plan and starting a new game can both request a list.
    await Promise.resolve();
    if(request!==shelfRequest || !shelfVisible())return;
    gateInterview(Boolean(deviceName[target]));
    await readShelf(target);
  }
  el('refresh-games').onclick=()=>readShelf(shelfTarget);
  el('result-check').onclick=refresh;el('result-open').onclick=select;
  el('result-new').onclick=el('result-library').onclick=event=>{
    if(!active || event.currentTarget.disabled || event.currentTarget.hidden)return;
    const target=active.target;store(storageKey(target),null);stop();
    el('start').textContent='Talk to my agent';newGame(target);
  };
  for(const [id,mode] of [['result-features','features'],['result-remix','remix']]){
    el(id).onclick=()=>{
      if(!active||actionBusy||refreshing||transferMode!=='closed'||!canInstall()||installing(game))return;
      const previous={...active},parent={mode,callId:game.callId,creationId:game.creationId,sourceHash:game.sourceHash};
      stop();iterate(previous,parent);
    };
  }
  el('result-install').onclick=()=>transfer?checkInstall():findPorts();
  el('transfer-port').onchange=()=>{el('transfer-confirm').disabled=!el('transfer-port').value;};
  el('transfer-confirm').onclick=confirm;
  el('transfer-retry').onclick=()=>transfer?checkInstall():findPorts();
  el('transfer-cancel').onclick=closeTransfer;
  document.addEventListener('visibilitychange',()=>{
    clearTimeout(pollTimer);clearTimeout(shelfTimer);clearTimeout(tickTimer);
    if(document.hidden)return;
    if(active){tick();if(transferMode==='closed')void refresh();}
    if(shelfVisible())void readShelf(shelfTarget);
  });
  window.addEventListener('pagehide',stop);
  return {enter,stop,saved,library,forget(target){store(storageKey(target),null);}};
}
