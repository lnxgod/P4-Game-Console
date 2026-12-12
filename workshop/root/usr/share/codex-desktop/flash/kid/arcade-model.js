export const FOUNDATION_IDS=Object.freeze(['side-scroller','arcade-shooter','falling-blocks','paddle-ball','track-racer']);
export function arcadeStatus(value){
 if(!value||typeof value.open!=='boolean'||typeof value.remixUnlocked!=='boolean'||!Array.isArray(value.games))return null;
 const seen=new Set(),games=[];
 for(const game of value.games){
  if(!game||!FOUNDATION_IDS.includes(game.id)||seen.has(game.id))continue;
  seen.add(game.id);games.push({...game,available:game.available===true});
 }
 if(value.open&&!seen.has(value.gameId))return null;
 return {...value,games,gameId:value.open?value.gameId:null};
}
export function arcadeView(status,{ready=false,runtime={},creationLocked=true,working=false,verified=false}={}){
 const conflict=runtime.voice===true||runtime.opening===true||runtime.learnerPreview===true||runtime.changingTutorial===true;
 let reason='';
 if(!ready)reason='Your workshop is still getting ready.';
 else if(conflict)reason='Finish talking or close your game to play an arcade round.';
 else if(status?.remixUnlocked!==true)reason='Finish all five steps of your first game to unlock Remix. You can play these games now.';
 else if(creationLocked||status.open)reason='Close your arcade game and let your helper finish before starting a remix.';
 return {reason,games:(status?.games||[]).map(game=>({...game,
  playDisabled:!ready||!verified||working||conflict||!game.available||(status.open&&status.gameId!==game.id),
  remixDisabled:!ready||!verified||working||conflict||status.remixUnlocked!==true||creationLocked||status.open,
  playing:status.open&&status.gameId===game.id}))};
}
// A lost response must retry the same operation, even after a page reload.
// Different foundations always have separate receipts; one can never claim another.
export function createRemixRequests({makeId,storage=null}={}){
 const key='gamechangers.arcade.remix-requests.v1';let saved={};
 try{const value=JSON.parse(storage?.getItem(key)||'{}');if(value&&typeof value==='object'&&!Array.isArray(value))for(const id of FOUNDATION_IDS)if(typeof value[id]==='string'&&/^[a-zA-Z0-9-]{8,128}$/.test(value[id]))saved[id]=value[id];}catch{}
 function persist(){try{storage?.setItem(key,JSON.stringify(saved));}catch{}}
 return {get(id){if(!FOUNDATION_IDS.includes(id))throw Error('Choose one of the arcade games.');if(!saved[id]){saved[id]=makeId();persist();}return saved[id];},complete(id){delete saved[id];persist();}};
}
