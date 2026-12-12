// Answers belong to an actual pending Codex request, never to a guessed chat.
export function createQuestions({document,fetch,onInstructor=()=>{},onChange=()=>{},speech=document.defaultView?.speechSynthesis,Utterance=document.defaultView?.SpeechSynthesisUtterance,AudioPlayer=document.defaultView?.Audio,objectURLs=document.defaultView?.URL}){
 const dialog=document.createElement('dialog');dialog.id='kid-question-panel';dialog.className='kid-helper-dialog';
 dialog.setAttribute('aria-labelledby','kid-question-title');
 dialog.innerHTML='<p class="kid-kicker">A LITTLE HELP FROM YOU</p><h2 id="kid-question-title">Your helper has a question</h2><p id="kid-question-count"></p><button type="button" data-listen aria-pressed="false">Read it to me 🔊</button><form><div id="kid-question-fields"></div><p id="kid-question-status" role="status" aria-live="polite"></p><div class="kid-helper-actions"><button type="submit" class="primary">Send my answer ✦</button><button type="button" data-later>Think about it</button></div></form>';
 document.body.append(dialog);
 const badge=document.getElementById('kid-questions'),fields=dialog.querySelector('#kid-question-fields'),status=dialog.querySelector('#kid-question-status'),submit=dialog.querySelector('[type=submit]');
 let feed={available:false,requests:[]},active=null,sequence=0,sending=false,deferred=null,destroyed=false,threadId=null;
 const listen=dialog.querySelector('[data-listen]');let speaking=false,speechSequence=0,speechController=null,audio=null,audioURL=null;
 function stopSpeaking(){speechSequence++;speechController?.abort();speechController=null;if(audio){audio.pause();audio.removeAttribute('src');audio.load();audio=null;}if(audioURL){objectURLs?.revokeObjectURL(audioURL);audioURL=null;}if(speaking)speech?.cancel();speaking=false;listen.textContent='Read it to me 🔊';listen.setAttribute('aria-pressed','false');}
 async function readNative(target,generation){
  const controller=new AbortController();speechController=controller;const timer=setTimeout(()=>controller.abort(),15000);
  status.textContent='Getting your question ready to read…';
  try{
   const response=await fetch('/flash/api/native/questions/read-aloud',{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify({id:target.id,revision:target.revision}),signal:controller.signal});
   if(!response.ok){const value=await response.json();throw Error(value.error||'Read-aloud is unavailable right now. Ask your instructor to read these choices.');}
   if(!response.headers.get('content-type')?.startsWith('audio/wav'))throw Error('Read-aloud could not load. Your answer is still here.');
   const blob=await response.blob();if(generation!==speechSequence||!dialog.open||!active||key(active)!==key(target))return;
   audioURL=objectURLs.createObjectURL(blob);const player=new AudioPlayer(audioURL);audio=player;
   player.onended=()=>{if(generation===speechSequence)stopSpeaking();};
   player.onerror=()=>{if(generation===speechSequence){stopSpeaking();status.textContent='The question could not be read aloud. Try again or ask your instructor.';}};
   await player.play();if(generation===speechSequence)status.textContent='Listen, then choose an answer or write your own idea.';
  }catch(e){if(generation===speechSequence){stopSpeaking();status.textContent=e.name==='AbortError'?'Read-aloud took too long. Try again or ask your instructor.':e.message;}}
  finally{clearTimeout(timer);if(speechController===controller)speechController=null;}
 }
 listen.onclick=()=>{
  if(speaking){stopSpeaking();return;}
  if(!active||!feed.available||needsInstructor())return;
  // Only local voices: questions never leave this laptop for read-aloud.
  const voices=speech?.getVoices?.().filter(voice=>voice.localService===true)||[];
  if(!speech||!Utterance||!voices.length){
   if(!AudioPlayer||!objectURLs){status.textContent='Read-aloud is unavailable on this laptop. Your instructor can read these choices with you.';return;}
   speaking=true;listen.textContent='Stop reading';listen.setAttribute('aria-pressed','true');void readNative(active,++speechSequence);return;
  }
  const voice=voices.find(v=>v.lang?.toLowerCase().startsWith('en'))||voices[0],generation=++speechSequence;
  const pieces=active.questions.flatMap(q=>[q.question,...(q.options||[]).map((o,i)=>`Choice ${i+1}. ${o.label}. ${o.description||''}`),...(q.allowOther!==false?['You can also write your own idea.']:[])]);
  speaking=true;listen.textContent='Stop reading';listen.setAttribute('aria-pressed','true');
  try{pieces.forEach((text,index)=>{const utterance=new Utterance(text);utterance.voice=voice;utterance.rate=.92;utterance.volume=1;
   utterance.onend=()=>{if(generation===speechSequence&&index===pieces.length-1)stopSpeaking();};
   utterance.onerror=()=>{if(generation===speechSequence){stopSpeaking();status.textContent='Read-aloud could not finish. You can try again or ask your instructor.';}};
   speech.speak(utterance);
  });}catch{stopSpeaking();status.textContent='Read-aloud is unavailable right now. Your answer is still here.';}
 };
 dialog.addEventListener('close',stopSpeaking);
 const key=r=>r.id+':'+r.revision;
 const needsInstructor=()=>feed.instructorRequired===true||feed.requests.some(r=>r.kind==='instructor');
 const question=()=>feed.available===true?feed.requests.find(r=>r.kind==='question'):null;
 const request=async(path,body,timeout=5000)=>{
  const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),timeout);
  try{const response=await fetch('/flash/api/native/questions'+path,{cache:'no-store',signal:controller.signal,...(body?{method:'POST',headers:{'Content-Type':'application/json','X-Codex-Action':'1'},body:JSON.stringify(body)}:{})});
   const data=await response.json();if(!response.ok)throw Error(data.error||'Your answer could not be sent yet. Try again.');return data;
  }finally{clearTimeout(timer);}
 };
 const paintBadge=()=>{
  if(!badge)return;
  const count=feed.requests.filter(r=>r.kind==='question').length,instructor=feed.instructorRequired===true||feed.requests.some(r=>r.kind==='instructor');
  badge.hidden=!count&&!instructor;
  badge.textContent=instructor?'Instructor needed':count?'Helper question ✦':'Helper question';
  badge.disabled=!feed.available;
 };
 function render(r){
  stopSpeaking();
  active=r;fields.replaceChildren();status.textContent='Choose what you think, or write your own idea.';
  dialog.querySelector('#kid-question-count').textContent=r.questions.length>1?`${r.questions.length} little choices for your game`:'';
  r.questions.forEach((q,index)=>{
   const field=document.createElement('fieldset');field.dataset.question=q.id;
   const legend=document.createElement('legend');legend.textContent=q.question;field.append(legend);
   const options=document.createElement('div');options.className='kid-question-options';
   for(const [n,option] of (q.options||[]).entries()){
    const label=document.createElement('label'),input=document.createElement('input');
    input.type='radio';input.name='helper-'+index;input.value=option.label;input.id=`helper-${index}-${n}`;
    const words=document.createElement('span'),strong=document.createElement('strong');strong.textContent=option.label;words.append(strong);
    if(option.description){const small=document.createElement('small');small.textContent=option.description;words.append(small);}
    label.append(input,words);options.append(label);
   }
   field.append(options);
   if(q.allowOther!==false||!(q.options||[]).length){
    const label=document.createElement('label');label.className='kid-question-own';label.textContent=q.options?.length?'My own idea':'My answer';
    const input=document.createElement('textarea');input.rows=2;input.maxLength=2000;input.name='own-'+index;input.placeholder='A few words are enough…';
    input.oninput=()=>{if(input.value.trim())field.querySelectorAll('[type=radio]').forEach(radio=>radio.checked=false);};
    field.querySelectorAll('[type=radio]').forEach(radio=>radio.onchange=()=>{input.value='';});
    label.append(input);field.append(label);
   }
   fields.append(field);
  });
 }
 function open(){
  if(!feed.available)return;
  if(needsInstructor()){onInstructor();return;}
  const r=question();if(!r){if(feed.instructorRequired||feed.requests.some(r=>r.kind==='instructor'))onInstructor();return;}
  if(!active||key(active)!==key(r))render(r);
  deferred=null;submit.disabled=sending||!feed.available;
  if(!dialog.open){dialog.showModal();(fields.querySelector('input,textarea')||submit).focus();}
 }
 function reconcile(autoOpen){
  const r=question();
  paintBadge();
  if(!feed.available||needsInstructor()){
   stopSpeaking();if(dialog.open)dialog.close();
   submit.disabled=true;
   if(active)status.textContent=needsInstructor()?'Your instructor needs to help first. Your idea is still here.':'Reconnecting to your helper… Your answer is still here.';
   onChange();return;
  }
  if(active&&(!r||key(active)!==key(r))){stopSpeaking();if(dialog.open)dialog.close();active=null;}
  submit.disabled=sending||!feed.available;
  if(r&&autoOpen&&!sending&&deferred!==key(r)&&!document.querySelector('dialog[open]'))open();
  onChange();
 }
 async function refresh({autoOpen=false,timeoutMs=5000}={}){
  const seq=++sequence;
  try{const next=await request('',undefined,timeoutMs);if(seq!==sequence||destroyed)return;
   if(!next||!Array.isArray(next.requests))throw Error('Invalid question feed');
   if(threadId!==next.threadId){stopSpeaking();deferred=null;active=null;if(dialog.open)dialog.close();threadId=next.threadId;}
   if(active&&feed.available!==true&&next.available===true)status.textContent='Connected again. Your idea is ready to send.';
   feed=next;
  }catch{if(seq!==sequence||destroyed)return;feed={...feed,available:false};}
  reconcile(typeof autoOpen==='function'?autoOpen():autoOpen);
 }
 const later=()=>{stopSpeaking();if(active)deferred=key(active);dialog.close();};
 dialog.querySelector('[data-later]').onclick=later;
 dialog.addEventListener('cancel',()=>{stopSpeaking();if(active)deferred=key(active);});
 if(badge)badge.onclick=open;
 dialog.querySelector('form').onsubmit=async event=>{
  event.preventDefault();if(sending||!active||!feed.available||needsInstructor())return;
  const target=active,answers={};
  for(const [i,q] of target.questions.entries()){
   const field=fields.children[i],value=field.querySelector('textarea')?.value.trim()||field.querySelector('input:checked')?.value;
   if(!value){status.textContent='Pick an answer or tell us your own idea for each question.';field.querySelector('input,textarea')?.focus();return;}
   answers[q.id]={answers:[value]};
  }
  stopSpeaking();sending=true;submit.disabled=true;status.textContent='Sending your idea…';
  try{await request('/answer',{id:target.id,revision:target.revision,answers},15000);
   // Do not dismiss a newer request which arrived during this send.
   if(active&&key(active)===key(target)){dialog.close();active=null;}
   deferred=null;await refresh({autoOpen:false});
  }catch(e){if(active&&key(active)===key(target))status.textContent=e.name==='AbortError'?'Checking whether your helper received that…':e.message;await refresh({autoOpen:false});}
  finally{sending=false;submit.disabled=!feed.available||needsInstructor();onChange();}
 };
 return {refresh,open,handlesAttention:()=>feed.available===true&&Boolean(question())&&!feed.instructorRequired&&!feed.requests.some(r=>r.kind==='instructor'),
  isOpen:()=>dialog.open,destroy:()=>{stopSpeaking();destroyed=true;sequence++;dialog.remove();}};
}
