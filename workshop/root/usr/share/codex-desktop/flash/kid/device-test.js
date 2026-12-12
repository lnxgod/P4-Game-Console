// A test click targets the game shown in the Workshop. Discovery and polling only read.
export function createDeviceTest(doc, request, currentGame) {
 const id=name=>doc.getElementById('kid-test-'+name);
 const button=id('game'),panel=id('panel'),status=id('status'),select=id('port'),refresh=id('refresh');
 let binding,ports=[],timer,pending=false,job=null;
 const eligible=game=>game?.testsCurrent===true && game.build?.status==='passed' && Boolean(game.build.sourceHash);
 const device=game=>game?.targetDevice||(game&&('gameDevice' in game)?game.gameDevice||'core2-faces':'tab5');
 const deviceName=target=>target==='core2-faces'?'Core2':'Tab5';
 function render(){
  const game=currentGame();
  button.hidden=false;
  button.disabled=pending||(!eligible(game)&&!job);
  button.textContent=job?'View game installation':game?.gameDevice||game?.build?'Install game on '+deviceName(device(game)):'Install game on handheld';
  button.title=eligible(game)?'Copy the checked version of your game to your handheld.':'Build and check your game first.';
 }
 function message(text){
  // Older installed senders use the previous button labels in their retry messages.
  const action='Install game on '+deviceName(binding?.targetDevice);
  status.textContent=text.replaceAll('Test game on device',action).replaceAll('Send my game',action);
 }
 function portChoices(items){
  ports=items;select.replaceChildren(new Option('Choose your handheld from the list',''));
  for(const port of items)select.add(new Option(port.port+' — '+port.label,port.identity));
  id('target').hidden=items.length===0;
 }
 function schedule(){clearTimeout(timer);if(panel.open)timer=setTimeout(poll,1500);}
 function display(result){
  if(result.phase==='complete'&&result.checksumVerified===true){
   message(binding.targetDevice==='core2-faces'?'Your game was checked on the Core2. It will restart into your game!':'Your game is installed on the Tab5 SD card. Open it in the handheld’s game menu.');
   job=null;clearTimeout(timer);render();return;
  }
  if(result.phase==='failed'){message(result.message||'The installation stopped. Check the cable and try again.');job=null;refresh.hidden=false;clearTimeout(timer);render();return;}
  message(result.message||'Sending your game. Keep the USB cable plugged in.');schedule();
 }
 async function poll(){
  if(!job||!panel.open)return;
  const watching=job;
  try{
   const {send}=await request('native/device/status');
   if(!panel.open||job!==watching)return;
   if(send?.operationId && (send.operationId===job.id || (!job.id&&send.operationId!==job.prior&&send.sourceHash===binding.sourceHash&&send.targetDevice===binding.targetDevice&&send.portIdentity===job.identity))){
    job.id=send.operationId;display(send);
   }else if(!send?.busy && (job.misses=(job.misses||0)+1)>=3){
    message('The laptop could not verify this transfer. Check the handheld, then close this panel before trying again.');job=null;render();
   }else{message('The laptop hasn’t confirmed this transfer yet. Keep the cable plugged in.');schedule();}
  }catch{if(panel.open&&job===watching){message('Checking the transfer. Keep the cable plugged in.');schedule();}}
 }
 async function send(port,prior){
  pending=true;render();refresh.hidden=true;id('target').hidden=true;message('Checking the game and your handheld…');
  try{
   const result=await request('native/device/send',{body:{...binding,port:port.port,portIdentity:port.identity},timeoutMs:18000});
   if(!result.operationId){message(result.message||'Choose Find my handheld to try again.');refresh.hidden=false;return;}
   job={id:result.operationId};display(result);
  }catch(error){
   if(error.status>=400&&error.status<500){message(error.message);refresh.hidden=false;return;}
   job={id:null,prior,identity:port.identity};message('Checking whether the transfer started. Keep the cable connected.');schedule();
  }finally{pending=false;render();}
 }
 async function discover(auto){
  if(pending||job)return;
  pending=true;render();portChoices([]);refresh.hidden=true;message('Looking for your handheld…');
  let chosen,previous;
  try{
   const result=await request('native/device/test-ports');
   if(!panel.open)return;
   if(result.send?.busy){
    if(result.send.sourceHash===binding.sourceHash&&result.send.targetDevice===binding.targetDevice){job={id:result.send.operationId};display(result.send);}
    else {message('Another game transfer is running. Leave that handheld connected.');refresh.hidden=false;}
    return;
   }
   if(result.setupBusy){message('Device setup is running. Keep the cable plugged in. Choose Find my handheld when it finishes.');refresh.hidden=false;return;}
   if(result.targetDevice!==binding.targetDevice){message('Your game changed. Close this panel and select your game again.');return;}
   const items=result.ports||[];
   previous=result.send?.operationId;
   if(auto&&items.length===1){chosen=items[0];}
   else{
    portChoices(items);refresh.hidden=false;
    message(items.length?'Choose your handheld’s tty port below to install the game.':'Plug in your handheld with a USB data cable, then choose Find my handheld.');
    select.onchange=()=>{const pick=ports.find(p=>p.identity===select.value);if(pick&&!pending&&!job)send(pick,previous);};
   }
  }catch(error){message(error.message);refresh.hidden=false;}
  finally{pending=false;render();}
  if(chosen&&panel.open)await send(chosen,previous);
 }
 button.onclick=()=>{
  if(panel.open||pending)return;
  panel.showModal();
  if(job){poll();return;}
  const game=currentGame();
  if(!eligible(game)){message('Build and check your game first.');return;}
  binding={targetDevice:device(game),revision:game.revision,sourceHash:game.build.sourceHash};
  const little=binding.targetDevice==='core2-faces';
  id('title').textContent='Install '+(game.choices?.title||'your game')+' on '+deviceName(binding.targetDevice);
  id('map').textContent=little
   ? 'Plug in the little Core2 with its game buttons. Your game starts when the handheld restarts. If a list opens, look for its USB port (often /dev/ttyUSB0).'
   : 'Put the SD card in your Tab5 and connect the USB data cable. If a list opens, look for its USB port (often /dev/ttyACM0). A new Tab5 needs Install Tab5 software once before it can receive games.';
  discover(true);
 };
 refresh.onclick=()=>discover(false);
 id('close').onclick=()=>panel.close();
 panel.addEventListener('close',()=>clearTimeout(timer));
 return {render};
}
