// Native voice submits a confirmed handheld interview. Reopening a draft only checks its status.
export function openIdeaPanel({resume,leave,make,reopen,handheldReady}){
  const el=id=>document.getElementById(id);
  const box=el('open-idea');
  const key=target=>'gcai.weekend.open-idea.v1.'+target;
  const archiveKey=target=>'gcai.weekend.saved-plans.v1.'+target;
  function archive(target){
    try{
      const list=JSON.parse(sessionStorage.getItem(archiveKey(target))||'[]');
      return Array.isArray(list)?list.filter(item=>item?.target===target && typeof item.callId==='string'):[];
    }catch{return [];}
  }
  function shelf(target){
    const saved=archive(target);
    el('saved-ideas').hidden=!saved.length;
    el('saved-idea-buttons').replaceChildren(...saved.map(item=>{
      const button=document.createElement('button');
      button.type='button';button.textContent=item.title||item.idea;
      button.onclick=()=>{restored=item;reopen(item);};
      return button;
    }));
  }
  let draft=null;
  let fileUrl=null;
  let watching=null;
  let restored=null;
  function persist(){
    try{
      sessionStorage.setItem(key(draft.target),JSON.stringify(draft));
      const saved=archive(draft.target);
      if(saved.some(item=>item.callId===draft.callId)){
        sessionStorage.setItem(archiveKey(draft.target),JSON.stringify(saved.map(item=>item.callId===draft.callId?draft:item)));
      }
    }catch{}
  }
  function workshopUrl(value){
    try{
      const link=new URL(value);
      if(link.origin==='http://127.0.0.1:3001' && !link.username && !link.password && link.pathname==='/')return link.origin+'/#full-workshop';
    }catch{}
    return 'http://127.0.0.1:3001/#full-workshop';
  }
  function stopWatching(){
    watching?.abort();watching=null;
  }
  function handoffControls(){
    const keyboard=draft.target==='laptop' && Boolean(make);
    const handheld=['p4','core2'].includes(draft.target);
    const build=el('workshop-build'),link=el('workshop-link');
    build.textContent=draft.workshopPending?'Check build status':'Build It Now';
    build.hidden=!(keyboard || handheld) || Boolean(draft.workshopUrl) || (draft.expired && !draft.workshopPending);
    build.disabled=Boolean(watching);
    el('return-to-interview').disabled=Boolean(watching) || Boolean(draft.missingParent);
    link.hidden=!handheld || !(draft.workshopUrl || draft.workshopPending || (draft.workshopAttempted && !draft.expired));
    if(!link.hidden)link.href=workshopUrl(draft.workshopUrl);
    el('open-status').textContent=draft.workshopMessage||'';
  }
  function render(item,message='',checkSaved=true){
    stopWatching();
    draft=item;
    const handheld=['p4','core2'].includes(draft.target);
    const inspectSaved=handheld && item===restored && (item.expired || !item.workshopStatusVersion);
    restored=null;
    if(handheld)draft.workshopStatusVersion=1;
    if(message)draft.workshopMessage=message;
    persist();
    box.hidden=false;
    const keyboard=draft.target==='laptop' && Boolean(make);
    const canBuild=keyboard || ['p4','core2'].includes(draft.target);
    const brief=[...new Set([draft.idea,draft.twist].filter(Boolean))].join('\n');
    el('open-title').textContent=draft.title||'Your game idea';
    el('open-brief').textContent=brief;
    el('open-tip').textContent=draft.workshopUrl?'Workshop has your idea.':
      keyboard?'Keep this game idea, build it on this keyboard, or tell your helper more.':
      canBuild?'Your game plan is saved. Build it for your console or add more details with your helper.':
      'Original games for CoreS3 are not available here yet. Save your plan or start a new game for another device.';
    handoffControls();
    if(fileUrl)URL.revokeObjectURL(fileUrl);
    fileUrl=URL.createObjectURL(new Blob([[draft.title,brief].filter(Boolean).join('\n\n')+'\n'],{type:'text/plain;charset=utf-8'}));
    el('save-idea').href=fileUrl;
    el('open-title').focus();
    if(checkSaved && handheld && draft.workshopUrl && handheldReady){
      handheldReady({callId:draft.callId,target:draft.target,title:draft.title});return;
    }
    if(checkSaved && handheld && !draft.workshopUrl && (draft.workshopPending || inspectSaved))void handoff(true,inspectSaved);
  }
  function saved(target){
    try{
      const item=JSON.parse(sessionStorage.getItem(key(target)));
      if(item?.target===target && typeof item.callId==='string' && typeof item.idea==='string' && typeof item.twist==='string'){
        restored=item;return item;
      }
    }catch{}
    return null;
  }
  function clear(target){
    stopWatching();
    try{sessionStorage.removeItem(key(target));}catch{}
    draft=null;box.hidden=true;
    if(fileUrl)URL.revokeObjectURL(fileUrl);fileUrl=null;
  }
  function removeBuilt(target,callId){
    try{
      sessionStorage.setItem(archiveKey(target),JSON.stringify(archive(target).filter(item=>item.callId!==callId)));
    }catch{}
    clear(target);shelf(target);
  }
  el('return-to-interview').onclick=()=>{if(draft)resume(draft);};
  function newGame(){
    if(!draft)return;
    const target=draft.target;
    try{
      const old=archive(target).filter(item=>item.callId!==draft.callId);
      sessionStorage.setItem(archiveKey(target),JSON.stringify([draft,...old]));
    }catch{
      el('open-status').textContent='This browser could not save your plan. Choose Save my idea to keep a copy.';
      return;
    }
    clear(target);shelf(target);leave();
  }
  el('leave-open').onclick=newGame;
  async function handoff(poll,inspectSaved=false){
    if(watching || !draft || draft.workshopUrl || (draft.expired && !poll))return;
    const {callId,target,idea,twist}=draft;
    if(!['p4','core2'].includes(target))return;
    const control=new AbortController();
    watching=control;
    if(!inspectSaved)draft.workshopAttempted=true;
    draft.workshopPending=true;
    draft.workshopMessage=poll?'Checking your Workshop build…':'Sending your idea to Workshop…';
    persist();handoffControls();
    const started=Date.now();
    try{
      while(!control.signal.aborted){
        const response=await fetch('/api/workshop',{
          method:'POST',headers:{'Content-Type':'application/json','X-Weekend-Action':'1'},
          body:JSON.stringify({callId,target,idea,twist,poll}),
          signal:AbortSignal.any([control.signal,AbortSignal.timeout(12000)])
        });
        const result=await response.json();
        if(control.signal.aborted)return;
        if(response.ok && result.target===target && result.phase==='workshop-started'){
          draft.workshopUrl=workshopUrl(result.workshopUrl);
          draft.expired=false;draft.workshopResumable=false;
          draft.workshopPending=false;
          draft.workshopMessage=result.message||'Open Workshop to follow your build.';
          el('open-tip').textContent='Workshop has your idea.';
          persist();handheldReady?.({callId,target,title:draft.title});break;
        }
        if(response.ok && result.target===target && result.phase==='workshop-resumable'){
          draft.expired=false;draft.workshopPending=false;draft.workshopResumable=true;
          draft.workshopAttempted=true;
          draft.workshopMessage=result.message||'Workshop saved this game plan. Retry it when you’re ready.';
          break;
        }
        if(response.status!==202 || result.target!==target || result.phase!=='workshop-starting'){
          draft.expired=result.requiresInterview===true;
          if(draft.expired)draft.workshopResumable=false;
          if(result.openWorkshop===true)draft.workshopAttempted=true;
          draft.workshopPending=result.statusUnknown===true;
          draft.workshopMessage=result.message||result.error||'Workshop could not start. Your idea is still here.';
          break;
        }
        poll=true;
        const seconds=Math.floor((Date.now()-started)/1000);
        if(seconds>=100){
          draft.workshopMessage='Workshop is still getting your game ready. Check its status again or open Workshop.';
          break;
        }
        draft.workshopMessage=seconds<2?'Workshop is opening your game project…':
          'Workshop is opening your game project… '+seconds+' seconds.';
        handoffControls();
        await new Promise(resolve=>setTimeout(resolve,1000));
      }
    }catch{
      if(!control.signal.aborted){
        // The request may already have reached Workshop. Only check its status on retry.
        draft.workshopMessage='We lost touch with Workshop. Your idea is saved. Check build status to reconnect.';
      }
    }finally{
      if(watching===control){
        watching=null;persist();handoffControls();
      }
    }
  }
  el('workshop-build').onclick=()=>{
    if(!draft || el('workshop-build').disabled)return;
    if(draft.target==='laptop' && make){make(draft);return;}
    void handoff(Boolean(draft.workshopPending));
  };
  return {render,saved,clear,removeBuilt,shelf,newGame,followConfirmed(){void handoff(true);},remember(item){draft=item;persist();}};
}
