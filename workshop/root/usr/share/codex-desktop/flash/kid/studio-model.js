// Pure presentation helpers; saved intent is the child’s wording, never an enum.
export const ART_STYLES=['Pixel','Paper','Clay'];
export const ART_SCOPES=['Player','Background','Whole look'];
export function activeTutorial(mission){
 const course=mission?.course,physical=course?.tutorials?.find(item=>item.id===mission.tutorialId)||course?.savedAdventures?.find(item=>item.id===mission.tutorialId);
 if(mission?.tutorialId===1&&course?.schemaVersion===2){
  const chapter=course.guidedChapters?.find(item=>item.id===mission.guidedChapter);
  if(chapter)return {...physical,...chapter,id:1,chapterId:chapter.id,kind:'chapter'};
 }
 return physical||course?.tutorials?.find(item=>item.active)||{id:mission?.tutorialId||1,title:'My first game',description:'Make a small game, then make it yours.',unlocked:true};
}
// Learner steps follow confirmed plans, source-bound checks and actual play.
// Saved chapter IDs still refer to the same three versions of the learner's game.
export function guidedSteps(mission){
 const chapters=mission?.course?.guidedChapters;
 if(!Array.isArray(chapters))return [];
 const intent=currentIntent(mission);
 const checked=mission?.testsCurrent===true && mission.chapterReady===true &&
   mission.build?.status==='passed' && Boolean(mission.build.sourceHash) &&
   intent?.confirmed===true && intent.execution?.status==='passed' &&
   intent.execution.sourceHash===mission.build.sourceHash;
 return chapters.flatMap(chapter=>{
  const active=mission.tutorialId===1 && chapter.id===mission.guidedChapter;
  const steps=(chapter.sessionSteps||[]).map(step=>{
   let complete=chapter.completed===true;
   if(active && step.id===1)complete ||= planConfirmed(mission);
   if(step.id===4){
    const savedCheck=chapter.intentId && chapter.checkedIntentId===chapter.intentId &&
      chapter.checkedSourceHash && chapter.checkedSourceHash!==chapter.baselineSourceHash;
    complete ||= active ? checked : Boolean(savedCheck);
   }
   return {...step,chapterId:chapter.id,completed:complete};
  });
  const current=steps.find(step=>!step.completed) || steps.at(-1);
  return steps.map(step=>({...step,active:active && step===current,
    unlocked:chapter.unlocked===true && (step.completed || step===current)}));
 });
}
export function currentGuidedStep(mission){return guidedSteps(mission).find(step=>step.active);}
export function lessonLabel(mission){
 const step=currentGuidedStep(mission),lesson=activeTutorial(mission);
 return step?'Step '+step.id+' of 5 · '+step.title:lesson.kind==='chapter'?'Chapter '+lesson.chapterId+' · '+lesson.title:lesson.id===5?'Create my own':lesson.kind==='legacy'?'Saved adventure · '+lesson.title:'Tutorial '+lesson.id+' · '+lesson.title;
}
export function draftScope(mission){return mission?.tutorialId===1?'1:'+(mission?.guidedChapter||1):mission?.tutorialId===5?'5:'+(mission.studioCreationId||'legacy'):String(mission?.tutorialId||1);}
export function currentIntent(mission){const intent=mission?.intent;if(mission?.tutorialId===5&&intent?.studioCreationId&&intent.studioCreationId!==mission.studioCreationId)return null;if(mission?.tutorialId===1&&mission?.course?.schemaVersion===2&&(intent?.guidedChapter||1)!==mission.guidedChapter)return null;return intent;}
export function planConfirmed(mission){
 const intent=currentIntent(mission),lesson=activeTutorial(mission);
 return intent?intent.confirmed===true:mission?.confirmed===true&&(lesson.kind!=='chapter'||lesson.chapterId===1);
}
export function studioLocked(mission,runtime={}){return runtime.changingTutorial===true||runtime.opening===true||runtime.voice===true||runtime.busy===true||mission?.recovery?.status==='checking'||['queued','building','checking'].includes(mission?.intent?.execution?.status||mission?.build?.status);}
export function creationSwitchLocked(mission,runtime={}){return studioLocked(mission,runtime)||runtime.preview===true||mission?.course?.tutorials?.find(item=>item.id===5)?.unlocked!==true;}
export function ideaDescription(draft){
 if(draft.route==='own')return draft.words||'';
 let base=draft.route==='art'?`Give ${draft.scope==='Player'?'the player character':draft.scope==='Background'?'the background':'the whole game'} a ${(draft.style||'Pixel').toLowerCase()} art look. Keep the existing rules and controls.`:(draft.example||'');
 if(draft.route==='art'&&draft.animation)base+=' Add one small expressive animation, such as a bounce, blink, or sparkle, that fits my game and preserves its controls.';
 return draft.words?.trim()?`${base}\n\nMy twist: ${draft.words}`:base;
}
export function ideaPayload(draft,revision){return {description:ideaDescription(draft),category:draft.route==='art'?'graphics':draft.route==='own'?'freeform':'gameplay',exampleId:draft.route==='own'?undefined:draft.route==='art'?`art-${draft.style.toLowerCase()}`:draft.exampleId,revision};}
export function canBuildIntent(intent){return Boolean(intent?.id&&intent.description?.trim());}
export function completedTutorial(mission){return activeTutorial(mission).completed===true;}
export function nextTutorial(mission){
 if(mission?.course?.schemaVersion===2){
  if(mission.tutorialId!==1)return null;
  const chapter=mission.course.guidedChapters?.find(item=>item.id>mission.guidedChapter&&item.unlocked&&!item.completed);
  if(chapter)return {...chapter,kind:'chapter'};
  const studio=mission.course.tutorials?.find(item=>item.id===5&&item.unlocked);
  return studio?{...studio,kind:'studio'}:null;
 }
 return mission?.course?.tutorials?.find(item=>item.id>(mission?.tutorialId||1)&&item.unlocked&&!item.completed)||null;
}

// One coherent course snapshot owns the page. A selection invalidates every older read,
// even if that read finishes later with a newer course revision and an old tutorial row.
export function createMissionState(){
 let value=null,generation=0,sequence=0,acceptedSequence=0;
 return {
  current:()=>value,
  ticket:()=>({generation,sequence:++sequence}),
  invalidate:()=>{generation+=1;},
  accept(next,ticket=null){
   if(!next||!Number.isInteger(next.revision)||next.revision<0||!Number.isInteger(next.tutorialId)||next.tutorialId<1||next.tutorialId>5)return false;
   if(ticket&&ticket.generation!==generation)return false;
   if(next.course){
    if(next.course.activeTutorial!==next.tutorialId)return false;
    const active=[...(next.course.tutorials||[]),...(next.course.savedAdventures||[])].filter(item=>item.active);
    if(active.length!==1||active[0].id!==next.tutorialId)return false;
    if(next.tutorialId===5&&Array.isArray(next.course.studioCreations)){
     const creations=next.course.studioCreations.filter(item=>item.active);
     if(typeof next.studioCreationId!=='string'||!next.studioCreationId||next.course.activeStudioCreation!==next.studioCreationId||creations.length!==1||creations[0].id!==next.studioCreationId)return false;
    }
    if(next.course.schemaVersion===2&&next.tutorialId===1){
     if(!Number.isInteger(next.guidedChapter)||next.guidedChapter<1||next.guidedChapter>3||next.course.activeChapter!==next.guidedChapter)return false;
     const chapters=next.course.guidedChapters?.filter(item=>item.active)||[];
     if(chapters.length!==1||chapters[0].id!==next.guidedChapter)return false;
    }
   }
   if(value&&next.revision<value.revision)return false;
   if(value&&next.revision===value.revision){
    if(next.tutorialId!==value.tutorialId||next.guidedChapter!==value.guidedChapter||next.studioCreationId!==value.studioCreationId)return false;
    if(ticket&&ticket.sequence<acceptedSequence)return false;
   }
   value=next;if(ticket)acceptedSequence=Math.max(acceptedSequence,ticket.sequence);
   return true;
  }
 };
}
