// Perspective circuit. Distances increase down the course; lateral units are road half-widths.
const W=960, H=540, HORIZON=219, FAR=605, NEAR=18;
const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
const drivers=['fox','hare','raccoon','frog'];
const trim={ocean:['#ffe7a0','#e49862'],garden:['#fff3ae','#ef8452'],space:['#bceeff','#8766c9']};

export function makeRally(recipe, art, fx) {
  const driver=drivers.includes(recipe.hero)?recipe.hero:'fox';
  const rivals=drivers.filter(name=>name!==driver);
  const base={cruise:107,arcade:120,turbo:135}[recipe.pace];
  const length=base*59, chapters=recipe.chapters, offset=(recipe.seed%997)/997*6.28;
  const s={x:0, speed:base*0.8, distance:0, elapsed:0, score:0, stars:0, place:4, chapter:0,
    charge:1, active:0, immune:0, toast:'', notice:0, bumps:0, rivals:rivals.map((skin,i)=>({
      skin, distance:43+i*35, lane:[-.46,.35,-.11][i], bump:0})), pickups:[], phase:'playing'};
  function courseIndex(d){return Math.min(2,Math.max(0,Math.floor(d/length*3)));}
  function corner(d) {
    const c=chapters[courseIndex(d)], angle=d/(c.pattern==='sweep'?248:c.pattern==='weave'?147:104)+offset;
    const wave=c.pattern==='zigzag'?Math.sin(angle)*.7+Math.sin(angle*3)*.21:Math.sin(angle);
    const globalFrequency={sweep:490,weave:337,zigzag:216}[recipe.pattern];
    return wave*(.65+.12*c.pressure)+.16*Math.sin(d/globalFrequency+offset);
  }
  for(let n=0;n<48;n++){
    const lane=recipe.pickup==='trail'?Math.sin(n*.33+offset)*.63:
      recipe.pickup==='pairs'?(Math.floor(n/2)%2?-.49:.49):[-.66,0,.66][(Math.floor(n/3)+recipe.seed)%3];
    s.pickups.push({at:70+n*(length-150)/48,lane,used:false});
  }
  function say(text){s.toast=text;s.notice=1.45;}
  function power(){
    if(!s.charge||s.active>0) return;
    s.charge--;s.active=recipe.power==='shield'?5.5:2.8;
    fx(recipe.power); say(recipe.power==='shield'?'Bubble shield!':'Turbo boost!');
  }
  function place(){s.place=1+s.rivals.filter(r=>r.distance>s.distance).length;}
  function step(dt,input){
    s.elapsed+=dt;s.active=Math.max(0,s.active-dt);s.immune=Math.max(0,s.immune-dt);s.notice-=dt;
    const old=s.distance, section=courseIndex(old);
    if(input.powerPressed||input.actionPressed)power();
    const boosting=s.active>0&&recipe.power==='boost',off=Math.abs(s.x)>.94;
    const cap=base*(boosting?1.36:input.up?1.22:.95)*(off?.58:1)*(input.down?.62:1);
    s.speed+=(cap-s.speed)*Math.min(1,dt*(off?2.9:1.5));
    const steer=Number(input.right)-Number(input.left);
    s.x=clamp(s.x+(steer*1.45-corner(old)*.38*s.speed/base)*dt,-1.35,1.35);
    s.distance+=s.speed*dt;
    for(let i=0;i<3;i++){
      const rival=s.rivals[i],lead=rival.distance-s.distance;
      const pressure=chapters[section].pressure;
      const rubber=clamp(-lead/360,-.12,.18);
      const surge=Math.sin(s.elapsed*.46+i*2.2+offset)>.65?.10:0;
      rival.speed=base*(1.095+i*.027+(pressure-1)*.011+rubber+surge+.016*Math.sin(rival.distance/122+i));
      rival.distance+=rival.speed*dt;
      rival.lane=Math.sin(rival.distance/(200-22*pressure)+i*2.11+offset)*.58;
      rival.bump=Math.max(0,rival.bump-dt);
      const gap=rival.distance-s.distance;
      if(Math.abs(gap)<5.1&&Math.abs(s.x-rival.lane)<.23&&rival.bump<=0&&s.immune<=0){
        rival.bump=3;s.immune=1.2;
        if(s.active>0&&recipe.power==='shield'){fx('shield');say('Shield held!');}
        else {s.speed*=.72;s.bumps++;fx('hit');say('Bump! Steer clear.');}
        s.x=clamp(s.x+(s.x>=rival.lane?.19:-.19),-1.35,1.35);
      }
    }
    for(const p of s.pickups){
      if(p.used||p.at<old-3||p.at>s.distance+3||Math.abs(s.x-p.lane)>.28)continue;
      p.used=true;s.stars++;s.score+=100;fx('star');
      if(s.stars%6===0){s.charge=Math.min(s.charge+1,2);say('Power recharged');}
      if(s.stars===recipe.goal)say('Star goal complete!');
    }
    s.chapter=courseIndex(s.distance);
    if(s.chapter!==section){s.charge=Math.min(2,s.charge+1);say(chapters[s.chapter].name);fx('checkpoint');}
    place();
    if(s.distance>=length){
      s.phase=s.place<=3?'won':'lost';s.score+=(4-s.place)*350;
    }else if(s.elapsed>=64){s.phase='lost';}
  }
  function road(t){
    const dist=NEAR/Math.max(t,.037)-NEAR;
    const bend=corner(s.distance+dist)*.48+corner(s.distance+dist*.5)*.52;
    return {y:HORIZON+t*(H-HORIZON),center:480-s.x*308*t + bend*160*(1-t)**1.7, half:4+393*t,dist};
  }
  function poly(ctx,points,color){
    ctx.fillStyle=color;ctx.beginPath();ctx.moveTo(points[0],points[1]);
    for(let i=2;i<points.length;i+=2)ctx.lineTo(points[i],points[i+1]); ctx.closePath();ctx.fill();
  }
  function track(ctx){
    const edge=trim[recipe.theme];
    const line=(a,b,x1,x2,col)=>poly(ctx,[a.center+a.half*x1,a.y,a.center+a.half*x2,a.y,b.center+b.half*x2,b.y,b.center+b.half*x1,b.y],col);
    let a=road(0);
    for(let i=1;i<=80;i++){
      const b=road(i/80), stripe=Math.floor((s.distance+b.dist)/6)%2;
      line(a,b,-1.06,1.06,edge[stripe]);line(a,b,-1,1,stripe?'#454758':'#494b5b');
      if(stripe)for(const k of [-.33,.33])line(a,b,k-.009,k+.009,'#dfdcd1');
      if(s.distance+b.dist>length-3 && s.distance+b.dist<length+3){
        for(let j=0;j<12;j++)line(a,b,-1+j/6,-1+(j+1)/6,j%2?'#202231':'#fbfcf4');
      }
      a=b;
    }
  }
  function sprite(ctx,im,x,y,w){
    const h=w*im.height/im.width;ctx.drawImage(im,x-w/2,y-h,w,h);
  }
  function project(at,lane){
    const gap=at-s.distance;if(gap < -3 || gap>FAR)return null;
    const t=NEAR/(NEAR+Math.max(-2,gap));const r=road(t);
    return {x:r.center+lane*r.half,y:r.y,t};
  }
  function draw(ctx){
    const img=art.scenery,panoramaW=1110,pan=corner(s.distance)*-45,dx=(W-panoramaW)/2+pan;
    const split=Math.round(img.height*({space:.505,garden:.515,ocean:.706}[recipe.theme]));
    ctx.drawImage(img,0,0,img.width,split,dx,0,panoramaW,HORIZON+1);
    ctx.drawImage(img,0,split,img.width,img.height-split,dx,HORIZON,panoramaW,H-HORIZON);
    track(ctx);
    const props=[];
    for(let i=Math.floor(s.distance/72);i<=Math.ceil((s.distance+FAR)/72);i++){
      const at=i*72;for(const side of [-1,1])props.push({at,lane:side*1.13,sign:true});
    }
    for(const p of s.pickups)if(!p.used&&p.at>s.distance-3&&p.at<s.distance+FAR)props.push({at:p.at,lane:p.lane,skin:'star'});
    for(const r of s.rivals)if(r.distance>=s.distance-3&&r.distance<=s.distance+FAR)props.push({at:r.distance,lane:r.lane,skin:r.skin});
    for(const p of props.sort((x,y)=>y.at-x.at)){
      const v=project(p.at,p.lane);if(!v)continue;
      if(p.sign){
        const h=v.t*63,w=Math.max(.75,v.t*9),x=v.x,y=v.y;
        ctx.fillStyle='#101b334d';ctx.beginPath();ctx.ellipse(x+w,y,w*2.2,Math.max(.5,w*.52),0,0,Math.PI*2);ctx.fill();
        if(recipe.theme==='space'){
          poly(ctx,[x-w,y,x-w*1.4,y-h*.47,x,y-h,x+w*1.3,y-h*.5,x+w,y],'#9cddec');
          poly(ctx,[x,y-h,x+w*1.3,y-h*.5,x+w,y,x,y-h*.25],'#698cc3');
        }else{
          ctx.fillStyle='#354654';ctx.fillRect(x-w*.34,y-h,w*.68,h);
          ctx.fillStyle='#f1d199';ctx.fillRect(x-w*.29,y-h,w*.30,h);
          const by=y-h,hw=w*2.5;
          poly(ctx,[x-hw,by,x+hw*.6,by,x+hw,by+w,x+hw*.6,by+w*2,x-hw,by+w*2],trim[recipe.theme][1]);
          poly(ctx,[x-w*.85,by+w*.30,x-w*.3,by+w*.30,x+w*.45,by+w,x-w*.3,by+w*1.7,x-w*.85,by+w*1.7,x-w*.12,by+w],'#293545');
        }
      }else if(p.skin==='star'){sprite(ctx,art.star,v.x,v.y-24*v.t+Math.sin(s.elapsed*5+p.at)*3*v.t,53*v.t);}
      else {ctx.fillStyle='rgba(19,17,30,.43)';ctx.beginPath();ctx.ellipse(v.x,v.y-2,Math.max(1,69*v.t),Math.max(1,10*v.t),0,0,Math.PI*2);ctx.fill();sprite(ctx,art[p.skin],v.x,v.y,Math.max(3,164*v.t));}
    }
    const bob=Math.sin(s.distance*.13)*(Math.abs(s.x)>.94?3:1.1);
    const px=480+s.x*57,py=524+bob;
    if(s.active&&recipe.power==='boost'){
      ctx.fillStyle='#ffbd55';for(const dx of [-42,42])poly(ctx,[px+dx-6,py-19,px+dx+7,py-19,px+dx,py+9+Math.sin(s.elapsed*31)*6],'#ffbd55');
    }
    ctx.fillStyle='#14131c88';ctx.beginPath();ctx.ellipse(px,py-3,80,13,0,0,Math.PI*2);ctx.fill();
    ctx.save();if(art.custom)ctx.imageSmoothingEnabled=false;
    sprite(ctx,art.custom||art[driver],px,py,art.custom?124:160);ctx.restore();
    if(s.active&&recipe.power==='shield'){ctx.strokeStyle='#88f5fa';ctx.lineWidth=4;ctx.beginPath();ctx.ellipse(px,py-56,90,76,0,0,Math.PI*2);ctx.stroke();}
  }
  function stats(){return {x:+s.x.toFixed(3),speed:Math.round(s.speed),distance:Math.round(s.distance),trackLength:Math.round(length),place:s.place,stars:s.stars,goal:recipe.goal,bumps:s.bumps,charge:s.charge,activePower:s.active>0,rivals:s.rivals.map(r=>({skin:r.skin,ahead:Math.round(r.distance-s.distance),lane:+r.lane.toFixed(2)})),nextStar:s.pickups.filter(p=>!p.used&&p.at>s.distance)[0]?.lane??null,curve:corner(s.distance)};}
  return {s,step,draw,stats,duration:64,trackLength:length, initial:'Finish in the top three. Collect '+recipe.goal+' stars for the star challenge.',
    hud:()=>['Place '+s.place+'/4',s.stars+'/'+recipe.goal+' stars',Math.round(s.speed)+' km/h'],
    result:()=>s.distance>=length?'Finished '+['','first','second','third','fourth'][s.place]+' · '+s.stars+' stars':'The clock ran out. Hold gas through the turns.'};
}
