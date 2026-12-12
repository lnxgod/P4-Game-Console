/* Only an explicit install action starts USB work. Polling never writes. */
export function devicePresentation(state={}) {
 const busy=state.busy===true,current=state.phase==='ready'&&state.firmware==='current'&&state.noFlashNeeded===true;
 return {busy,current,canInstall:!busy&&!current&&state.available===true&&(state.ports||[]).length>0,
  complete:state.phase==='complete'&&state.checksumVerified===true,
  percent:Number.isFinite(state.percent)?Math.max(0,Math.min(100,state.percent)):0};
}

export async function initDeviceSetup({fetcher=window.fetch.bind(window),document:doc=document}={}) {
 let instance;
 try {const r=await fetcher('/flash/instance.json',{cache:'no-store'});if(!r.ok)return;instance=await r.json();}catch{return;}
 if(instance.native!==true||!doc.getElementById('kid-dock')||doc.getElementById('kid-device-setup'))return;
 const make=(tag,text,attrs={})=>{const e=doc.createElement(tag);if(text)e.textContent=text;for(const [key,value]of Object.entries(attrs))e.setAttribute(key,value);return e;};
 const style=make('link','',{rel:'stylesheet',href:'/flash/kid/device-setup.css'});doc.head.append(style);
 const opener=make('button','Install Tab5 software',{id:'kid-device-setup',type:'button'});doc.getElementById('kid-dock').append(opener);
 const dialog=make('dialog','',{id:'kid-device-panel','aria-labelledby':'kid-device-title'});
 const heading=make('div','',{class:'device-heading'}),title=make('h2','Get your console ready',{id:'kid-device-title'}),close=make('button','×',{type:'button','aria-label':'Close device setup'});
 heading.append(title,close);dialog.append(heading,make('p','Connect your classroom Tab5 with its SD card and a USB data cable. We will check it and install Kids Mode when needed. Your SD card games and saves stay in place.'));
 const selection=make('div','',{id:'kid-device-selection'}),select=make('select','',{id:'kid-device-port'});
 selection.append(make('label','Which Tab5 would you like to set up?',{for:'kid-device-port'}),select);selection.hidden=true;dialog.append(selection);
 const notice=make('p','Finding your console…',{id:'kid-device-status',role:'status','aria-live':'polite'}),progress=make('progress','',{max:'100','aria-label':'Device software installation'});progress.hidden=true;dialog.append(notice,progress);
 const row=make('div','',{class:'device-actions'}),refresh=make('button','Find my console',{type:'button'}),install=make('button','Install Tab5 software',{id:'kid-device-install',type:'button',class:'primary'});
 row.append(refresh,install);dialog.append(row,make('p','Leave the USB cable connected until the checks finish. You can close this panel and keep creating; setup continues in the background.',{class:'small'}));doc.body.append(dialog);
 let state={},pending=false,sequence=0,timer,stopped=false,chosenPort='',actionError='';
 function render(next){
  state=next;const view=devicePresentation(state),ports=state.ports||[];
  if(!ports.some(port=>port.port===chosenPort))chosenPort='';
  select.replaceChildren(make('option','Choose your connected Tab5',{value:''}));
  for(const port of ports)select.append(make('option',port.label,{value:port.port}));
  if(ports.length===1)select.value=ports[0].port;
  else select.value=chosenPort;
  selection.hidden=ports.length<2;
  if(view.busy||view.complete||view.current)actionError='';
  notice.textContent=actionError||state.message||'Connect your Tab5, then choose Install Tab5 software.';
  if(state.available===false)notice.textContent='The checked device software or USB tools are missing. Ask your instructor to check this laptop.';
  notice.dataset.phase=state.phase||'idle';
  progress.hidden=!view.busy&&!view.complete&&!view.current;progress.value=view.percent;
  opener.textContent=view.busy?`Console setup · ${view.percent}%`:'Install Tab5 software';
  opener.disabled=pending;
  select.disabled=refresh.disabled=pending||view.busy;
  install.hidden=view.busy||view.complete||view.current;
  install.disabled=pending||!view.canInstall||(ports.length>1&&!select.value);
 }
 async function request(action,body){
  const options={cache:'no-store',credentials:'same-origin'};
  if(body!==undefined)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)});
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),body===undefined?8000:15000);options.signal=controller.signal;
  try{const response=await fetcher('/flash/api/native/device/'+action,options),value=await response.json();
   if(!response.ok)throw Error(value.error||'The device control did not finish. Check its cable and try again.');return value;
  }catch(error){if(error.name==='AbortError')throw Error('The laptop took too long to reply. Leave the USB cable connected while we check the setup status.');throw error;}
  finally{clearTimeout(timeout);}
 }
 async function update(){if(pending)return;const seq=++sequence;try{const value=await request('status');if(seq===sequence&&!stopped)render(value);}catch(e){if(seq===sequence&&!stopped){notice.textContent=e.message;install.disabled=true;}}}
 async function startInstall(){
  if(pending)return;
  pending=true;actionError='';++sequence;render(state);
  try{
   // Refresh selection before acting, without carrying authorization forward
   // to a later reconnect. A second device requires only target selection.
   const selected=chosenPort,next=await request('status');if(stopped)return;render(next);
   if(next.busy||next.available!==true)return;
   const ports=next.ports||[];
   const port=ports.length===1?ports[0].port:ports.find(value=>value.port===selected)?.port;
   if(!port){render({...next,message:ports.length?'Choose which Tab5 to install.':'Connect your Tab5 with its SD card, then choose Install Tab5 software.'});return;}
   const value=await request('install',{port});if(!stopped)render(value);
  }catch(e){if(!stopped){actionError=e.message;render(state);}}
  finally{pending=false;if(!stopped){render(state);update();}}
 }
 select.addEventListener('change',()=>{chosenPort=select.value;render(state);});install.addEventListener('click',startInstall);
 refresh.addEventListener('click',update);close.addEventListener('click',()=>dialog.close());
 const open=()=>{if(!dialog.open)dialog.showModal();if(state.busy)update();else startInstall();};opener.addEventListener('click',open);
 const unloading=event=>{if(state.busy){event.preventDefault();event.returnValue='';}};window.addEventListener('beforeunload',unloading);
 const tick=async()=>{await update();if(!stopped)timer=setTimeout(tick,state.busy||dialog.open?2000:10000);};tick();
 return {open,destroy(){stopped=true;clearTimeout(timer);window.removeEventListener('beforeunload',unloading);dialog.remove();opener.remove();style.remove();}};
}
