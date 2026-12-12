import {workshopReady} from '../setup-state.js';
import {activeTutorial,currentIntent,planConfirmed,currentGuidedStep} from './studio-model.js';
// Child-facing copy stays separate from the installed model coaching catalog.
export function childDescription(tutorial){return tutorial?.id===5?'What would you like to make? Your helper can build it with you.':tutorial?.description||'';}
// UI state derived from real workshop evidence. Never infer success from elapsed time.
export function workshopView(mission, setup, runtime={}) {
 const choices=mission?.choices||{}, build=mission?.build,execution=currentIntent(mission)?.execution;
 const active=activeTutorial(mission),tutorial={...active,description:childDescription(active)},ready=workshopReady(setup);
 const hasGame=Boolean(mission?.gamePath||build?.sourceHash||tutorial.hasGame);
 // The open studio seeds a placeholder title before the learner saves any idea.
 const hasChoices=Object.entries(choices).some(([key,value])=>key!=='nickname'&&typeof value==='string'&&value.trim()&&(tutorial.id!==5||key!=='title'||value.trim()!=='My Creation'));
 const showRecipe=Boolean(currentIntent(mission)?.description?.trim())||hasChoices||hasGame;
 const recovering=mission?.recovery?.status==='checking';
 const workStatus=recovering?'checking':execution?.status||build?.status;
 const building=['queued','building','checking'].includes(workStatus);
 const intentChecked=!currentIntent(mission)||execution?.status==='passed'&&execution.sourceHash===build?.sourceHash;
 const chapterChecked=tutorial.kind!=='chapter'||mission?.chapterReady===true;
 const playable=mission?.testsCurrent===true&&build?.status==='passed'&&intentChecked&&chapterChecked;
 const recoveredPlayable=mission?.testsCurrent===true&&build?.status==='passed'&&mission?.recovery?.status==='passed'&&Boolean(mission.recovery.id)&&mission.recovery.id===build.recoveryId&&mission.recovery.sourceHash===build.sourceHash;
 const savedPlayable=mission?.testsCurrent===true&&build?.status==='passed'&&!building&&(!execution||intentChecked||recoveredPlayable);
 const restoreAvailable=mission?.recoveryAvailable===true&&!building&&!savedPlayable;
 const played=playable&&Boolean(build?.sourceHash)&&mission.playedHash===build.sourceHash&&(tutorial.kind!=='chapter'||tutorial.playedSourceHash===build.sourceHash);
 const saved=tutorial.id===5?showRecipe:Boolean(mission?.threadId||currentIntent(mission));
 const busy=runtime.opening===true;
 const step=currentGuidedStep(mission);
 let heading=step?step.title:tutorial.kind==='chapter'?tutorial.title:saved?'Let’s keep creating.':tutorial.id===5?'What do you want to make?':'Make your next adventure.';
 let lead=step?step.description:tutorial.kind==='chapter'?tutorial.description:saved?'Your ideas are saved. Tell your helper what you’d like to do next.':tutorial.description;
 let action='Talk with my helper',primary='voice';
 if(setup?.apiKeyProfile&&setup.signedIn===false){heading='Your helper needs your instructor.';lead='Ask your instructor to check the Workshop API key. Your game is saved.';action='Open Instructor view';primary='chat';}
 else if(setup?.signedIn===false){heading='Let’s get ready.';lead='Ask your instructor to sign in. Then we can make a game together.';action='Sign in with an instructor';primary='login';}
 else if(!ready&&setup?.startupError){heading='Your workshop needs an instructor.';lead=setup.startupError;action='Open Instructor view';primary='chat';}
 else if(!ready&&setup?.networkRoute===false){heading='Let’s connect to Wi-Fi.';lead='Choose a network from the Wi-Fi icon on the panel. Your helper will try again automatically.';action='Waiting for Wi-Fi…';}
 else if(!ready&&setup?.helperReconnecting){heading='Your helper is reconnecting…';lead='We’re checking the connection. You can play a practice game while you wait.';action='Connecting…';}
 else if(!ready){heading='Opening your workshop…';lead=setup?.projectReady?'Your game tools are ready. Your helper is opening.':'Getting your game tools ready.';action='Getting ready…';}
 else if(busy){heading='One little moment…';lead='Your game helper is getting ready to talk.';action='Opening your helper…';}
 else if(building){heading=workStatus==='queued'?'Your helper has the plan.':workStatus==='checking'?'Checking your game.':'Your game is taking shape.';lead=mission?.workshopFlow?.handoff==='done'?'Your helper is building and checking your game. Come back when Play my game appears.':'Watch here while your helper gets the build going.';action='Open my game chat';primary='chat';}
 else if(recoveredPlayable){heading='Your working game is back.';lead='This version is checked and ready to play. Your newer idea is still saved for your helper.';action='Play my working game';primary='play';}
 else if(workStatus==='failed'||workStatus==='interrupted'){heading='Let’s figure it out.';lead='This version needs a fix. Your ideas and earlier work are still saved.';action='Help fix my game';primary='voice';}
 else if(currentIntent(mission)?.confirmed===true&&mission.threadId&&
   !mission.workshopFlow&&!runtime.busy&&!runtime.voice&&runtime.activityAvailable&&!runtime.requiresAttention&&
   !execution?.status&&currentIntent(mission).delivery?.status!=='delivered'&&!currentIntent(mission).delivery?.id){
  heading='Your game plan is saved.';lead='Your helper can pick up right where you left off.';
  action='Build my saved idea';primary='saved-build';
 }
 else if(runtime.busy){heading='Working on your idea…';lead='You can open our chat while your helper works.';action='See our chat';primary='chat';}
 else if(runtime.voice){heading='Let’s make it yours.';lead='Tell your helper your ideas. Take your time.';action='See our chat';primary='chat';}
 else if(played){heading='You made a game!';lead=tutorial.kind==='chapter'?(step?.id===5?'Show someone how to play. What did you change, and what happened?':'Tell your helper what you noticed, or open the next step.'):'Play again, or make another change when you’re ready.';action='Play again';primary='play';}
 else if(playable){heading='Ready to try your game?';lead=step?step.description:'Try a round right here on the laptop.';action='Play my game';primary='play';}
 const confirmed=planConfirmed(mission);
 const stage=!confirmed?'choose':!playable?'build':!played?'play':'improve';
 return {heading,lead,action,primary,ready,disabled:busy||(setup?.signedIn!==false&&!ready&&!setup?.startupError),playable,savedPlayable,restoreAvailable,recoveredPlayable,played,saved,stage,building,tutorial,
   title:tutorial.id===5&&!saved?'Your next creation':choices.title||tutorial.title,treasure:choices.treasure||'Your choice',world:choices.theme||'Your choice',
   showRecipe,completed:tutorial.completed===true||(!mission?.course&&mission?.completedCount===1),
   needsDesktop:runtime.requiresAttention===true||runtime.activityAvailable!==true,
   pollMission:runtime.busy===true||runtime.voice===true||building||Boolean(confirmed&&!build)};
}

// Fresh idle screens may wait for the native app to load; active work must fail open.
export function shouldRevealDesktop(runtime, activity, wasBusy=false) {
 const observed=activity?.available===true;
 if(activity?.blockingAttention===true||(observed&&activity.requiresAttention===true))return true;
 return !runtime.opening&&!observed&&(runtime.voice===true||wasBusy||activity?.busy===true);
}

// Closing a game must not cover a native approval, login, or an unknown attention state.
export function canReturnToWorkshop(activity, runtime={}) {
 if(activity?.blockingAttention===true)return false;
 if(activity?.available===true&&activity.requiresAttention===false)return true;
 // An observed idle desktop after restart is different from a missing native feed.
 return activity?.idleDesktop===true&&!runtime.voice&&!runtime.opening&&!runtime.busy;
}
