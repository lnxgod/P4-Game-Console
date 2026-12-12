// The game runs inside QuickJS WASM. Only a bounded display list leaves its heap.
import {loadInterpreter} from './quickjs.mjs';

export const WIDTH = 320, HEIGHT = 180;
const engine = loadInterpreter();
export const keyName = /^(?:left|right|up|down|action|power|Key[A-Z]|Digit[0-9]|Space|Enter|Shift(?:Left|Right)|Arrow(?:Up|Down|Left|Right))$/;
const aliases={ArrowLeft:'left',ArrowRight:'right',ArrowUp:'up',ArrowDown:'down',Space:'action',KeyX:'power'};
const codes=Object.fromEntries(Object.entries(aliases).map(([a,b])=>[b,a]));
export function keyboard(keys){
  const result=new Set(keys);
  for(const key of keys){if(aliases[key])result.add(aliases[key]);if(codes[key])result.add(codes[key]);}
  return [...result];
}
const numbers = {clear:0, rect:4, circ:3, line:4, text:2};
const color = /^#[a-fA-F0-9]{6}$/;

function validate(frame) {
  if (!Array.isArray(frame) || frame.length !== 4) throw Error('Invalid game frame.');
  const [points, phase, commands, sounds] = frame;
  if (!Number.isSafeInteger(points) || Math.abs(points)>999999 || !['playing','won','lost'].includes(phase) ||
      !Array.isArray(commands) || !commands.length || commands.length>320 || !Array.isArray(sounds) || sounds.length>3)
    throw Error('Frame exceeded the display limits.');
  for (const command of commands) {
    if (!Array.isArray(command) || !Object.hasOwn(numbers, command[0])) throw Error('Unknown drawing command.');
    const op = command[0], count = numbers[op];
    if (command.length !== count + (op==='text'?3:2) || !color.test(command.at(-1)) ||
        typeof command.at(-1)!=='string' ||
        command.slice(1,1+count).some(n=>!Number.isFinite(n)||Math.abs(n)>4096) ||
        (op==='text' && (typeof command[3]!=='string' || !/^[ -~]{0,80}$/.test(command[3]))))
      throw Error('Invalid drawing coordinates, color, or label.');
  }
  for (const s of sounds) {
    if (!Array.isArray(s)||(s.length!==2 && s.length!==3)||
        (s.length===3 && !['bells','pluck','pulse','marimba'].includes(s[2]))||
        !Number.isFinite(s[0])||!Number.isFinite(s[1])||
        s[0]<40||s[0]>3000||s[1]<10||s[1]>300) throw Error('Invalid sound.');
  }
  return {points, phase, commands, sounds};
}

const bridge = `(() => {
  "use strict";
  const parse=JSON.parse, encode=JSON.stringify, floor=Math.floor, trunc=Math.trunc;
  let draw=[], sound=[], points=0, phase='playing', time=0, randomState=1741;
  function push(op,...args){if(draw.length>=320)throw Error('draw limit');draw.push([op,...args]);}
  const random=()=>{randomState=(Math.imul(1664525,randomState)+1013904223)>>>0;return randomState/4294967296;};
  Object.defineProperty(Math,'random',{value:random,configurable:false,writable:false});
  globalThis.Date=undefined;
  const api={
    clear:c=>push('clear',c),
    rect:(x,y,w,h,c)=>push('rect',x,y,w,h,c),
    circ:(x,y,r,c)=>push('circ',x,y,r,c),
    line:(x,y,u,v,c)=>push('line',x,y,u,v,c),
    text:(x,y,s,c)=>push('text',x,y,String(s).slice(0,80),c),
    score:n=>{points=trunc(n);},
    tone:(hz,ms,kit='pluck')=>{if(sound.length<3)sound.push([hz,ms,kit]);},
    win:()=>{phase='won';},lose:()=>{phase='lost';},rand:random,
    W:320,H:180
  };
  for (const name of Object.keys(api)) Object.defineProperty(globalThis,name,{value:api[name],configurable:false,writable:false});
  return (game,keys)=>{
    if(phase!=='playing') throw Error('round finished');
    const input=Object.create(null);for(const key of parse(keys))input[key]=true;
    draw=[];sound=[];game(input,time++);
    return encode([points,phase,draw,sound]);
  };
})()`;

export async function createOriginalVM(source) {
  if (typeof source !== 'string' || !source.length || source.length>12000 || /[^\t\n\r -~]/.test(source))
    throw Error('Game code must be printable text within the size limit.');
  const module=await engine;
  const runtime=module.newRuntime();
  runtime.setMemoryLimit(6*1024*1024);
  runtime.setMaxStackSize(192*1024);
  let deadline=performance.now()+180, interrupts=0;
  runtime.setInterruptHandler(()=>++interrupts>450 || performance.now()>deadline);
  const ctx=runtime.newContext();
  let tick, step, disposed=false;
  const value=(result,message)=>{
    if(result.error){result.error.dispose();throw Error(message);}
    return result.value;
  };
  function close(){
    if(disposed)return;
    disposed=true; tick?.dispose(); step?.dispose(); ctx.dispose(); runtime.dispose();
  }
  try {
    step=value(ctx.evalCode(bridge,'console.js',{type:'global'}),'Game console initialization failed.');
    tick=value(ctx.evalCode('(()=>{"use strict";\n'+source+'\n})()','game.js',{type:'global'}),'Game initialization failed or exceeded its budget.');
    if(ctx.typeof(tick)!=='function') throw Error('Game must return its tick function.');
  } catch(error){close();throw error;}
  return {close,frame(keys=[]) {
    if(disposed || !Array.isArray(keys) || keys.length>48 || keys.some(k=>typeof k!=='string'||!keyName.test(k)))throw Error('Invalid keyboard input.');
    deadline=performance.now()+35; interrupts=0;
    const input=ctx.newString(JSON.stringify(keyboard(keys)));let frame;
    try {
      frame=value(ctx.callFunction(step,ctx.undefined,tick,input),'Game step failed or exceeded its budget.');
      if(ctx.typeof(frame)!=='string')throw Error('Invalid game output.');
      const raw=ctx.getString(frame);
      if(raw.length>32000)throw Error('Draw list too large.');
      return validate(JSON.parse(raw));
    } finally {frame?.dispose();input.dispose();}
  }};
}
