import { BrowserSerialBridge } from './serial-bridge.js';
import { ESPLoader, Transport } from './vendor/esptool.js';
import { validateManifest, matchChip } from './validation.js';
const $ = id => document.getElementById(id);
const status = (id, text, kind='') => { $(id).textContent=text; $(id).className=kind; };
const fail = (id, error) => status(id,error.message || String(error),'error');
for (const dialog of document.querySelectorAll('dialog')) dialog.querySelector('.close').onclick = () => dialog.close();
let loginTimer, appLoginState;
async function auth(path, body) {
  const opts = {cache:'no-store',credentials:'same-origin'};
  if (body) Object.assign(opts, {method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)});
  const r = await fetch(`/flash/api/auth/${path}`,opts);
  const value=await r.json();
  if (!r.ok) throw Error(value.error || `Desktop receiver unavailable (${r.status}).`);
  return value;
}
function renderLogin(s) {
  appLoginState=s;
  $('login-start').hidden=s.flow.phase!=='waiting';
  $('login-return').hidden=s.flow.phase==='complete';
  const flow=s.flow, keyring=s.keyring;
  $('login-open').textContent=keyring.locked?'Unlock saved account':'Account & sign-in';
  const messages={waiting:'Complete sign-in in the browser window inside the desktop.',expired:'That app sign-in expired. Cancel and restart sign-in inside the desktop.',returned:'Sign-in returned to Docker. The app is finishing…',complete:'Signed in. You can return to Quick build.'};
  status('login-status',messages[flow.phase] || 'Your ChatGPT login stays inside the Unraid desktop.');
  $('keyring-form').hidden=!keyring.locked;
  status('keyring-status',keyring.locked?'Unlock your existing keyring to restore the saved app session.':keyring.remembered?'Automatic keyring unlock is configured for restarts.':keyring.available?'The desktop keyring is unlocked. To remember its password, enter it here after a restart.':'Waiting for the desktop keyring…');
  clearTimeout(loginTimer);
  if ($('login-panel').open) loginTimer=setTimeout(refreshLogin,2000);
}
async function refreshLogin(){try{renderLogin(await auth('status'));}catch(e){fail('login-status',e);}}
$('login-open').onclick=()=>{$('tools-panel').close();$('login-panel').showModal();refreshLogin();};
$('login-desktop').onclick=()=>{$('login-panel').close();$('desktop').focus();};
$('login-start').onclick=async()=>{
  $('login-start').disabled=true;
  try{renderLogin(await auth('open',{}));$('login-panel').close();}
  catch(e){fail('login-status',e);}
  finally{$('login-start').disabled=false;}
};
$('login-return-form').onsubmit=async event=>{
  event.preventDefault();$('login-return-submit').disabled=true;
  const url=$('login-return-url').value.trim();
  $('login-return-url').value='';
  status('login-return-status','Returning sign-in to Docker…');
  try{
    renderLogin(await auth('callback',{url}));
    status('login-return-status','Returned to the app. You can close this panel.','success');
  }catch(e){fail('login-return-status',e);}
  finally{$('login-return-submit').disabled=false;}
};
$('keyring-form').onsubmit=async event=>{
  event.preventDefault();$('keyring-unlock').disabled=true;
  try{renderLogin(await auth('unlock',{password:$('keyring-password').value,remember:$('keyring-remember').checked}));$('keyring-password').value='';}
  catch(e){fail('keyring-status',e);}
  finally{$('keyring-unlock').disabled=false;}
};
$('login-panel').addEventListener('close',()=>{clearTimeout(loginTimer);$('keyring-password').value='';$('login-return-url').value='';});
refreshLogin();
setInterval(()=>{if(!$('login-panel').open)refreshLogin();},5000);
let transport, loader, chip, manifest, prepared, bridge, busy=false, flashing=false;
const log = text => { $('log').textContent=($('log').textContent+text).slice(-16000);$('log').scrollTop=$('log').scrollHeight; };
function invalidate(){prepared=null;$('review').hidden=true;$('flash').hidden=true;$('confirm-board').checked=false;$('flash').disabled=true;}
function controls(){ $('serial-mode').disabled=busy||!!loader||!!bridge;$('connect').disabled=busy||!!loader||!!bridge;$('disconnect').disabled=busy||(!transport&&!bridge);$('release').disabled=busy;$('refresh').disabled=busy;$('prepare').disabled=busy||!loader||!manifest;$('map-open').disabled=busy;$('flash').disabled=busy||!prepared||!$('confirm-board').checked; }
function setBusy(value){busy=value;controls();}
async function releasePort(reset=false){
  if(bridge){const current=bridge;bridge=null;await current.disconnect();status('docker-status','Board disconnected from Docker.');}
  if (reset && loader) {try{await loader.after('hard_reset');}catch(e){log(`Reset: ${e.message}\n`);}}
  try{if(transport)await transport.disconnect();}finally{transport=null;loader=null;chip=null;invalidate();$('map-open').textContent='Connect Tab5';status('board-status','No device connected');controls();}
}
async function mapBoard(){
  $('flash-panel').showModal();
  if (loader || bridge || busy) return;
  if (!window.isSecureContext || !navigator.serial) {status('flash-status','Use Chrome or Edge on this Mac over HTTPS to connect USB serial.','error');return;}
  // Request the port in the click handler so Chrome retains the user's gesture.
  let choice;
  try { choice=navigator.serial.requestPort(); } catch(e) {fail('flash-status',e);return;}
  setBusy(true);invalidate();
  try {
    const port=await choice;
    if($('serial-mode').value==='docker'){
      bridge=new BrowserSerialBridge((state,error)=>{
        if(state==='mapped'){status('board-status','Your device is connected','success');status('docker-status','Your game helper can now use this device.','success');$('map-open').textContent='Device connected';}
        else if(state==='error'){status('docker-status',error,'error');}
        else if(state==='disconnected'){bridge=null;status('board-status','No device connected');status('docker-status','The device disconnected. Choose its USB port to reconnect.');$('map-open').textContent='Connect Tab5';controls();}
      });
      await bridge.map(port);status('flash-status','Connected to Docker. Keep this tab open.');return;
    }
    status('board-status','Connecting to the selected USB port…');
    transport=new Transport(port,true);
    loader=new ESPLoader({transport,baudrate:115200,terminal:{clean:()=>{$('log').textContent='';},write:log,writeLine:text=>log(text+'\n')}});
    await loader.main();chip=loader.chip.CHIP_NAME;
    let identity='';try{identity=await loader.chip.readMac(loader);}catch{}
    status('board-status',`${chip}${identity?' · '+identity:''}`, 'success');
    status('flash-status','Board connected. Select a build to review.');
    $('map-open').textContent='Device connected';
  } catch(e) {
    await releasePort().catch(()=>{});
    status('flash-status',e.name==='NotFoundError'?'No USB port selected.':`Connection failed: ${e.message}. If needed, hold BOOT while tapping RESET, then retry.`,e.name==='NotFoundError'?'':'error');
  } finally {setBusy(false);}
}
$('map-open').onclick=()=>{$('flash-panel').showModal();};$('connect').onclick=()=>mapBoard();
$('disconnect').onclick=async()=>{setBusy(true);try{await releasePort(true);status('flash-status','Board disconnected.');}catch(e){fail('flash-status',e);}finally{setBusy(false);}};
if(navigator.serial)navigator.serial.addEventListener('disconnect',event=>{if(transport && event.target===transport.device){status('flash-status','USB disconnected. Reconnect the board before continuing.','error');releasePort().catch(()=>{});}});
async function listBuilds(){
  const previous=$('release').value;
  try {
    const r=await fetch('/flash/firmware/',{cache:'no-store'});if(!r.ok)throw Error(`Could not list builds (${r.status}).`);
    const list=await r.json();$('release').replaceChildren(new Option('Choose a published build',''));
    const builds=list.filter(x=>x.type==='directory' && /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,79}$/.test(x.name));
    for(const build of builds)$('release').add(new Option(build.name,build.name));
    if(builds.some(x=>x.name===previous))$('release').value=previous;
    status('firmware-status',builds.length?`${builds.length} published build${builds.length===1?'':'s'}.`:'No builds published yet. Build in Codex, then use the command below.','small muted');
    await selectBuild();
  }catch(e){fail('firmware-status',e);}
}
async function selectBuild(){
  invalidate();manifest=null;$('file-list').replaceChildren();controls();
  const release=$('release').value;if(!release)return;
  setBusy(true);
  try {
    const r=await fetch(`/flash/firmware/${encodeURIComponent(release)}/manifest.json`,{cache:'no-store'});if(!r.ok)throw Error('This build has no readable manifest.');
    manifest=validateManifest(await r.json());
    const table=document.createElement('table');table.innerHTML='<thead><tr><th>File</th><th>Address</th><th>Bytes</th></tr></thead>';
    const tbody=document.createElement('tbody');
    for(const file of manifest.files){const row=document.createElement('tr');for(const text of [file.path,'0x'+file.offset.toString(16),file.size.toLocaleString()]){const td=document.createElement('td');td.textContent=text;row.append(td);}tbody.append(row);}
    table.append(tbody);$('file-list').append(table);status('firmware-status',`Target: ${manifest.chip} · SHA-256 checked before flashing.`,'small muted');
  }catch(e){manifest=null;fail('firmware-status',e);}finally{setBusy(false);}
}
function serialMode(){const docker=$('serial-mode').value==='docker';$('docker-instructions').hidden=!docker;$('browser-firmware').hidden=docker;$('prepare').hidden=docker;}
$('serial-mode').onchange=serialMode;serialMode();
$('release').onchange=selectBuild;$('refresh').onclick=listBuilds;
$('prepare').onclick=async()=>{
  setBusy(true);invalidate();
  try{
    matchChip(manifest.chip,chip);
    let security;
    try { security=await loader.getSecurityInfo(); } catch { throw Error('This board does not expose the security status needed by the browser flasher. Use its board-specific flashing tool.'); }
    const encrypted=security.flashCryptCnt.toString(2).replaceAll('0','').length % 2 === 1;
    if (security.parsedFlags.SECURE_BOOT_EN || security.parsedFlags.SECURE_DOWNLOAD_ENABLE || encrypted) throw Error('This board uses secure boot, encrypted flash or secure download mode. Use its provisioning tool; browser flashing is blocked.');
    const flashSize=await loader.detectFlashSize();
    if (!flashSize) throw Error('Cannot detect flash capacity. Flash blocked.');
    const capacity=loader.flashSizeBytes(flashSize);
    if(manifest.files.some(f=>f.offset+Math.ceil(f.size/4096)*4096>capacity)) throw Error('Firmware does not fit this board’s flash.');
    status('flash-status','Downloading firmware and verifying checksums…');
    const records=[];
    for(const file of manifest.files){
      const r=await fetch(`/flash/firmware/${encodeURIComponent($('release').value)}/${encodeURIComponent(file.path)}`,{cache:'no-store'});
      if(!r.ok)throw Error(`Cannot download ${file.path}.`);
      const data=new Uint8Array(await r.arrayBuffer());
      const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data)),x=>x.toString(16).padStart(2,'0')).join('');
      if(data.byteLength!==file.size || hash!==file.sha256)throw Error(`Checksum or size mismatch for ${file.path}. Flash blocked.`);
      records.push({data,address:file.offset});
    }
    prepared=records;$('review-text').textContent=`${$('release').value} → ${$('board-status').textContent}. ${records.length} file(s), ${records.reduce((n,f)=>n+f.data.length,0).toLocaleString()} bytes.`;
    $('review').hidden=false;$('flash').hidden=false;status('flash-status','Checksums verified. Review the target before flashing.');
  }catch(e){fail('flash-status',e);}finally{setBusy(false);}
};
$('confirm-board').onchange=controls;
$('flash').onclick=async()=>{
  if(!prepared||!loader||!$('confirm-board').checked||busy)return;
  const files=prepared;setBusy(true);flashing=true;$('progress').hidden=false;$('progress').value=0;
  const completed=files.map(()=>0),total=files.reduce((n,f)=>n+f.data.length,0);
  try{
    matchChip(manifest.chip,chip);status('flash-status','Flashing. Keep this tab open and leave USB connected.');
    await loader.writeFlash({fileArray:files,flashMode:'keep',flashFreq:'keep',flashSize:'keep',eraseAll:false,compress:true,calculateMD5Hash:bytes=>window.SparkMD5.ArrayBuffer.hash(bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength)),reportProgress:(i,w,t)=>{completed[i]=files[i].data.length*(w/t);$('progress').value=Math.min(99,completed.reduce((a,b)=>a+b,0)/total*100);}});
    await releasePort(true);$('progress').value=100;status('flash-status','Flash verified. The board was reset and disconnected.','success');
  }catch(e){fail('flash-status',e);await releasePort().catch(()=>{});}finally{flashing=false;setBusy(false);}
};
$('flash-panel').addEventListener('cancel',event=>{if(flashing)event.preventDefault();});
$('flash-panel').querySelector('.close').onclick=()=>{if(!flashing)$('flash-panel').close();};
window.addEventListener('beforeunload',event=>{if(flashing||bridge){event.preventDefault();event.returnValue='';}});
listBuilds();
