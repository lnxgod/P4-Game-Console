// Offline simulator for the same WASM game and keyboard map the browser uses.
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {createOriginalVM, keyName} from './original-vm.mjs';

const w=80,h=45;
const commands=(trace)=>{
  if(typeof trace!=='string' || !trace.length || trace.length>1800)throw Error('Supply a keyboard solution.');
  const steps=[];
  for(const block of trace.split(',')){
    const match=/^([a-zA-Z0-9+-]+)\*(\d{1,4})$/.exec(block.trim());
    if(!match)throw Error('Use key*frames separated by commas.');
    const keys=match[1]==='-'?[]:match[1].split('+'), count=Number(match[2]);
    if(keys.length>6||keys.some(s=>!keyName.test(s))||count<1||count>900||steps.length+count>3600)throw Error('Keyboard solution exceeds the test limits.');
    for(let i=0;i<count;i++)steps.push(keys);
  }
  return steps;
};

function raster(list) {
  const pixels=new Uint32Array(w*h);
  const coord=n=>Math.floor(n/4);
  let ink;
  const dot=(x,y)=>{if(x>=0&&x<w&&y>=0&&y<h)pixels[y*w+x]=ink;};
  function box(x,y,sx,sy){
    const x0=Math.max(0,coord(x)),y0=Math.max(0,coord(y));
    const x1=Math.min(w,Math.ceil((x+sx)/4)),y1=Math.min(h,Math.ceil((y+sy)/4));
    for(let i=y0;i<y1 && x1>x0;i++)pixels.fill(ink,i*w+x0,i*w+x1);
  }
  for(const c of list){
    ink=parseInt(c[c.length-1].slice(1),16);
    if(c[0]==='clear'){pixels.fill(ink);continue;}
    const x=c[1],y=c[2],sx=c[3],sy=c[4];
    if(c[0]==='rect')box(x,y,sx,sy);
    if(c[0]==='circ') {
      const r=sx;for(let dy=Math.max(0,coord(y-r));dy<Math.min(h,Math.ceil((y+r)/4));dy++){
        const width=Math.sqrt(Math.max(0,r*r-(dy*4+2-y)**2));box(x-width,dy*4,2*width,4);}
    }
    if(c[0]==='line'){
      const x0=coord(x),y0=coord(y),dx=coord(sx)-x0,dy=coord(sy)-y0,n=Math.max(Math.abs(dx),Math.abs(dy),1);
      for(let i=0;i<=n;i++)dot(Math.round(x0+dx*i/n),Math.round(y0+dy*i/n));
    }
    // Sample label ink on the grid. Canvas draws the actual glyphs in the guest browser.
    if(c[0]==='text'){
      for(let i=0;i<sx.length;i++){if(sx[i]===' ')continue;const col=coord(x+6*i),row=coord(y);
        dot(col,row);dot(col,row-1-(sx.charCodeAt(i)&1));}
    }
  }
  const counts=new Map();for(const p of pixels)counts.set(p,(counts.get(p)||0)+1);
  return {hash:createHash('sha256').update(new Uint8Array(pixels.buffer)).digest('hex'),
    visible:counts.size>=2 && pixels.length-Math.max(...counts.values())>=6};
}

async function run(source,steps,{idle=false,measureFrom=0}={}){
  const vm=await createOriginalVM(source), frames=[], scores=[], digest=createHash('sha256');
  const audio=createHash('sha256'), pitches=new Set(), scenes=new Set();
  let soundFrames=0, streak=0, longest=0;
  let visible=0,phase='playing',finished=0;
  try{
    for(const keys of steps){
      const f=vm.frame(idle?[]:keys);
      phase=f.phase;finished++;
      const screen=raster(f.commands);
      frames.push(screen.hash);scores.push(f.points);if(screen.visible)visible++;
      digest.update(screen.hash+'|'+f.points+'|'+phase+'\n');
      audio.update(JSON.stringify(f.sounds)+'\n');
      if(f.sounds.length){
        if(finished>measureFrom)soundFrames++;
        longest=Math.max(longest,++streak);
        if(streak>=8)throw Error('Sound retriggers every tick. Trigger on a new event, space notes and leave rests while a key is held.');
        for(const note of f.sounds)pitches.add(note[0]);
      }else streak=0;
      if(phase==='playing' && screen.visible)scenes.add(screen.hash);
      if(phase!=='playing')break;
    }
  }finally{vm.close();}
  return {frames,scores,digest:digest.digest('hex'),visible,phase,finished,
    playStates:scenes.size,soundFrames,pitches:pitches.size,longest,audioHash:audio.digest('hex')};
}

try{
  const input=readFileSync(0);if(input.length>20000)throw Error('Game package exceeds the input budget.');
  const body=JSON.parse(input);
  const steps=commands(body.solution);
  const route=await run(body.source,steps);
  if(route.phase!=='won'||route.finished<3)throw Error('Play the provided inputs to a real win. Verify the exact frame counts.');
  if(route.visible<3||route.playStates<2||new Set(route.frames).size<3)
    throw Error('Show visible progress and movement during play before the result. Demonstrate them in the winning route.');
  const idle=await run(body.source,Array(Math.max(route.finished,60)),{idle:true});
  if(idle.phase==='won'||!route.frames.some((v,i)=>i<idle.frames.length&&v!==idle.frames[i]))
    throw Error('Keyboard input must visibly change the game and earn the win.');
  // Continue the first real action for up to 1.5 seconds, even for a short tap solution.
  const first=steps.findIndex(keys=>keys.length);
  if(first<0 || first>=route.finished)throw Error('The winning route must use the keyboard.');
  const held=await run(body.source,steps.slice(0,first).concat(Array(45).fill(steps[first])),{measureFrom:first});
  const repeat=await run(body.source,steps);
  if(repeat.digest!==route.digest || repeat.audioHash!==route.audioHash || repeat.phase!==route.phase)
    throw Error('Restart must replay gameplay and sounds deterministically.');
  console.log(JSON.stringify({passed:true,frames:route.finished,score:route.scores.at(-1),
    visibleFrames:route.visible,distinctFrames:new Set(route.frames).size,win:true,keyboard:true,replay:true,frameHash:route.digest,
    playStates:route.playStates,soundFrames:route.soundFrames,pitches:route.pitches,audioHash:route.audioHash,
    idle:{frames:idle.finished,phase:idle.phase,soundFrames:idle.soundFrames},
    held:{keys:steps[first],frames:held.finished-first,phase:held.phase,soundFrames:held.soundFrames},
    maxConsecutiveSoundFrames:Math.max(route.longest,idle.longest,held.longest)}));
}catch(error){
  console.log(JSON.stringify({passed:false,error:String(error.message).slice(0,200)}));process.exitCode=1;
}
