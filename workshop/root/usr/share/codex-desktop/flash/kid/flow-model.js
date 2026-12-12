export function workshopFlow(state, now=Date.now()/1000){
 const flow=state?.workshopFlow,b=flow?.binding;
 if(!flow?.id||!b||flow.id!==state?.intent?.id||['threadId','tutorialId','guidedChapter','studioCreationId'].some(k=>(b[k]??null)!==(state[k]??null)))return null;
 const seconds=Math.max(0,Math.ceil(flow.breakUntil-now));
 const failed=['failed','interrupted'].includes(state.intent?.execution?.status);
 const ready=state.testsCurrent===true&&state.chapterReady===true&&state.intent?.execution?.status==='passed'&&state.build?.sourceHash===flow.readyHash;
 const previewError=ready&&Boolean(flow.previewError);
 const recovered=state.testsCurrent===true&&state.recovery?.status==='passed'&&state.recovery.id&&
   state.recovery.id===state.build?.recoveryId&&state.recovery.sourceHash===state.build.sourceHash;
 return {...flow,seconds,ready,failed,previewError,clock:`${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`,
   heading:failed?'Your helper needs a hand.':previewError?'Let’s try opening your game again.':ready?'Your game is ready!':seconds?'Time for a movement break.':'Your helper is still working.',
   message:failed?(recovered?'Your working game is back. Choose Talk about my game to change it with your helper.':'Your idea is saved. Choose Help fix my game to try again, or ask your instructor for help.'):previewError?'Your game is saved and checked. Choose Play my game to try again. If it still won’t open, ask your instructor for help.':ready?'Come back and try your game when you’re ready.':'Your helper is building and checking your game. Move around with your instructor. The play button will appear after the checks pass.'};
}
