export function createSystemControls({document,fetch}){
 const button=document.getElementById('kid-system'),battery=document.getElementById('kid-battery');
 if(!button||!battery)return {destroy(){}};
 const dialog=document.createElement('dialog');dialog.id='kid-system-panel';dialog.className='kid-helper-dialog';
 dialog.setAttribute('aria-labelledby','kid-system-title');
 dialog.innerHTML='<p class="kid-kicker">YOUR LAPTOP</p><h2 id="kid-system-title">Ready for your next adventure</h2><p id="kid-system-status" role="status"></p><div class="kid-helper-actions"><button type="button" data-check>Instructor diagnostics</button><button type="button" data-power>Shut down…</button><button type="button" data-close>Back to my game</button></div><section id="kid-diagnostics" hidden><h3>Laptop health</h3><p data-health-status role="status"></p><ul data-health class="kid-health-list"></ul><button type="button" data-support>Download support report</button><p class="kid-help-note">Support reports include system checks, not your chats, account sign-ins, Wi-Fi passwords, or games.</p><details><summary>Technical details</summary><pre id="kid-diagnostics-result"></pre></details></section><details class="kid-library"><summary>Instructor: games and progress</summary><p>Back up your games and progress before reinstalling. Includes game files and saved choices; no account sign-ins or Wi-Fi. Chats and old versions stay on this laptop. After restoring, your helper rechecks games.</p><button type="button" data-export>Download games backup</button><label class="kid-backup-file">Choose a games backup (.zip)<input type="file" accept=".zip,application/zip" data-import-file></label><button type="button" data-import disabled>Restore selected backup</button><p class="kid-help-note">Restore works on an empty workshop. Existing games are never overwritten. Keep your downloaded backup private.</p><p data-library-status role="status"></p></details><form hidden><h3>Finished for now?</h3><p>Close your game and finish any building or device installation first. Your laptop will turn off safely.</p><div class="kid-helper-actions"><button class="primary" type="submit">Yes, shut down</button><button type="button" data-cancel>Keep creating</button></div></form>';
 document.body.append(dialog);
 const info=dialog.querySelector('#kid-system-status'),report=dialog.querySelector('pre'),form=dialog.querySelector('form');
 const health=dialog.querySelector('[data-health]'),healthStatus=dialog.querySelector('[data-health-status]'),libraryStatus=dialog.querySelector('[data-library-status]'),fileInput=dialog.querySelector('[data-import-file]'),importButton=dialog.querySelector('[data-import]'),exportButton=dialog.querySelector('[data-export]');
 let stopped=false,sending=false,poll=null,refreshSequence=0,libraryBusy=false;
 const saveBlob=(blob,name)=>{
  if(stopped)return;const url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=name;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
 };
 async function transfer(path,{body,zip=false,download,timeout=120000}={}){
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
  try{const response=await fetch('/flash/api/native/'+path,{cache:'no-store',signal:controller.signal,...(body!==undefined?{method:'POST',headers:{'X-Codex-Action':'1','Content-Type':zip?'application/zip':'application/json'},body:zip?body:JSON.stringify(body)}:{})});
   if(!response.ok){const error=await response.json();throw Error(error.error||'The laptop could not finish this request.');}
   if(download){const expected=download.endsWith('.zip')?'application/zip':'application/json';if(response.headers.get('content-type')?.split(';')[0]!==expected)throw Error('The download was not a valid report or backup. Try again before reinstalling.');const blob=await response.blob();if(!blob.size)throw Error('The download was empty. Try again before reinstalling.');saveBlob(blob,download);return;}
   return await response.json();
  }finally{clearTimeout(timer);}
 }
 const request=async(path,body)=>{
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),7000);
  try{const response=await fetch('/flash/api/native/'+path,{cache:'no-store',signal:controller.signal,...(body?{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)}:{})});const value=await response.json();if(!response.ok)throw Error(value.error||'The laptop needs another try.');return value;}
  finally{clearTimeout(timer);}
 };
 async function refresh(){
  clearTimeout(poll);const sequence=++refreshSequence;
  try{const value=await request('system');if(stopped||sequence!==refreshSequence)return;
   button.hidden=false;const b=value.battery||{};battery.hidden=false;battery.dataset.low=String(b.low===true);
   battery.textContent=(b.present?'▰ ':b.pluggedIn?'⚡ ':'')+(Number.isFinite(b.percent)?b.percent+'%':b.label||'Battery unavailable');
   battery.title=b.label||'Battery unavailable';battery.setAttribute('aria-label',battery.title);
   if(value.shutdown?.failed===true){
    sending=false;form.hidden=false;form.querySelector('[type=submit]').disabled=false;
    info.textContent='The laptop could not shut down. Ask your instructor to check it, or try again.';
   }else if(value.shutdown?.scheduled===true){sending=true;info.textContent='Turning off safely. Wait until the screen is dark before closing the laptop.';}
   else if(!sending)info.textContent=(b.label||'Laptop status available')+(value.packages?.active?' · Installing game tools. Your work is saved.':'');
  }catch{if(!stopped&&sequence===refreshSequence&&!button.hidden){battery.textContent='Battery unavailable';battery.setAttribute('aria-label','Battery status unavailable');}}
  finally{if(!stopped&&sequence===refreshSequence)poll=setTimeout(refresh,sending?1000:15000);}
 }
 button.onclick=()=>{form.hidden=true;dialog.showModal();refresh();};
 dialog.querySelector('[data-close]').onclick=()=>dialog.close();
 dialog.querySelector('[data-power]').onclick=()=>{form.hidden=false;form.querySelector('button').focus();};
 dialog.querySelector('[data-cancel]').onclick=()=>{form.hidden=true;dialog.querySelector('[data-power]').focus();};
 dialog.querySelector('[data-check]').onclick=async event=>{
  event.target.disabled=true;dialog.querySelector('#kid-diagnostics').hidden=false;healthStatus.textContent='Checking the laptop…';
  try{const result=await request('diagnostics');report.textContent=JSON.stringify(result,null,2);health.replaceChildren();
   const categories=Array.isArray(result.health)?result.health:[];
   for(const category of categories){const item=document.createElement('li'),title=document.createElement('strong'),summary=document.createElement('p');item.dataset.state=['ok','warning','unavailable'].includes(category.state)?category.state:'unavailable';title.textContent=(category.state==='ok'?'✓ ':category.state==='warning'?'! ':'? ')+(category.label||'System check');summary.textContent=category.summary||'Status unavailable';item.append(title,summary);
    if(Array.isArray(category.details)&&category.details.length){const detail=document.createElement('p');detail.className='kid-help-note';detail.textContent=category.details.join(' · ');item.append(detail);}health.append(item);
   }
   healthStatus.textContent=categories.length?categories.every(c=>c.state==='ok')?'Your laptop checks look good.':'Some checks need attention. Your instructor can use the details below.':'The report is ready. Your instructor can read its technical details.';
  }catch(e){healthStatus.textContent=e.name==='AbortError'?'The health check took too long. Try again.':e.message;}finally{event.target.disabled=false;}
 };
 dialog.querySelector('[data-support]').onclick=async event=>{event.target.disabled=true;try{await transfer('support-report',{download:'workshop-support-report.json',timeout:15000});healthStatus.textContent='Support report downloaded. Share it with your instructor when needed.';}catch(e){healthStatus.textContent=e.name==='AbortError'?'The report took too long. Try again.':e.message;}finally{event.target.disabled=false;}};
 const libraryControls=()=>{exportButton.disabled=libraryBusy;fileInput.disabled=libraryBusy;importButton.disabled=libraryBusy||!fileInput.files?.length;};
 fileInput.onchange=()=>{libraryStatus.textContent='';libraryControls();};
 exportButton.onclick=async()=>{if(libraryBusy)return;libraryBusy=true;libraryControls();libraryStatus.textContent='Saving your games and progress…';try{await transfer('library/export',{body:{},download:'workshop-games.zip'});libraryStatus.textContent='Backup downloaded. Keep it somewhere safe before reinstalling.';}catch(e){libraryStatus.textContent=e.name==='AbortError'?'The backup was not confirmed. Try downloading it again before reinstalling.':e.message;}finally{libraryBusy=false;libraryControls();}};
 importButton.onclick=async()=>{
  const file=fileInput.files?.[0];if(libraryBusy||!file)return;
  if(file.size>128*1024*1024){libraryStatus.textContent='Choose a backup smaller than 128 MB.';return;}
  libraryBusy=true;libraryControls();libraryStatus.textContent='Restoring your games and progress…';
  try{const result=await transfer('library/import',{body:file,zip:true});if(result.ok!==true||!Number.isInteger(result.games)||result.games<0)throw Error('The restore was not confirmed. Check your workshop before trying again.');libraryStatus.textContent=result.message||'Your games are restored. Your helper will check them before you play.';fileInput.value='';document.defaultView?.dispatchEvent(new Event('mission-opened'));}
  catch(e){libraryStatus.textContent=e.name==='AbortError'?'The restore was not confirmed. Check your workshop before trying again.':e.message;document.defaultView?.dispatchEvent(new Event('mission-opened'));}
  finally{libraryBusy=false;libraryControls();}
 };
 form.onsubmit=async event=>{
  event.preventDefault();if(sending)return;
  sending=true;form.querySelector('[type=submit]').disabled=true;
  try{await request('shutdown',{action:'poweroff',confirmed:true});info.textContent='Turning off safely. Wait until the screen is dark before closing the laptop.';form.hidden=true;clearTimeout(poll);poll=setTimeout(refresh,1000);}
  catch(e){info.textContent=e.name==='AbortError'?'The laptop did not confirm shutdown. Check its screen before unplugging it.':e.message;sending=false;form.querySelector('[type=submit]').disabled=false;}
 };
 refresh();return {destroy(){stopped=true;clearTimeout(poll);dialog.remove();}};
}
