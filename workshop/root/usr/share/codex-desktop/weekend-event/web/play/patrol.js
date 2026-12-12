// Three timed patrol legs, ending in a shielded carrier encounter.
const W=960,H=540, clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
export function makePatrol(recipe,art,fx){
  const seed=recipe.seed>>>0,pace={cruise:.87,arcade:1,turbo:1.14}[recipe.pace];
  let rng=seed||37;
  function random(){rng=(Math.imul(rng,1664525)+1013904223)>>>0;return rng/4294967296;}
  const s={phase:'playing',elapsed:0,x:480,y:459,hull:3,score:0,tagged:0,stars:0,charge:1,active:0,immune:0,
    chapter:0,toast:'',notice:0,enemies:[],bolts:[],sparks:[],starsInFlight:[],particles:[],boss:null,bossCleared:false};
  let wave=0,nextWave=.35,nextStar=3.5,nextEnemyShot=3.6,fireDelay=0,chain=0,chainTime=0;
  function say(t){s.toast=t;s.notice=1.6;}
  function burst(x,y,color,n=9){
    for(let i=0;i<n;i++){
      const a=random()*Math.PI*2, speed=30+random()*118;
      s.particles.push({x,y,vx:Math.cos(a)*speed,vy:Math.sin(a)*speed,life:.32+random()*.24,color});
    }
  }
  function spawn(){
    const c=recipe.chapters[s.chapter],count=2+c.pressure;
    for(let i=0;i<count;i++){
      const anchor=125+(W-250)*(i+.55)/(count+.1);
      s.enemies.push({x:anchor,y:-70,anchor,age:-i*.16,row:wave%2,hp:1,phase:random()*6.28,
        pattern:c.pattern,skin:(wave+i)%3?'scout':'drone'});
    }
    wave++;nextWave+=Math.max(2.35,3.9-.24*c.pressure)/pace;
  }
  function strike(){
    if(s.immune>0)return;
    if(recipe.power==='shield'&&s.active>0){s.active=0;s.immune=.8;say('Shield held!');fx('shield');return;}
    s.hull--;s.immune=1.55;chain=0;burst(s.x,s.y,'#ffad80',19);fx('hit');say(s.hull?'Keep flying!':'Patrol ended');
    if(s.hull<=0)s.phase='lost';
  }
  function power(){
    if(!s.charge||s.active>0)return;
    s.charge--;s.active=recipe.power==='shield'?6:3.6;fx(recipe.power);
    say(recipe.power==='shield'?'Shield ready!':'Twin blasters!');
  }
  function spawnStars(){
    const index=Math.floor(nextStar/3), anchor=recipe.pickup==='trail'?480+Math.sin(index*.57+seed%17)*270:
      recipe.pickup==='pairs'?(index%2?285:665):[240,480,720][(Math.floor(index/2)+seed)%3];
    const count=recipe.pickup==='pairs'?2:1;
    for(let i=0;i<count;i++)s.starsInFlight.push({x:anchor+i*42,y:25-i*45});
    nextStar+=recipe.pickup==='pockets'?2.8:3.7;
  }
  function step(dt,input){
    s.elapsed+=dt;s.immune=Math.max(0,s.immune-dt);s.active=Math.max(0,s.active-dt);s.notice-=dt;chainTime-=dt;
    const chapter=Math.min(2,Math.floor(s.elapsed/15.5));
    if(chapter!==s.chapter){s.chapter=chapter;s.charge=Math.min(2,s.charge+1);say(recipe.chapters[chapter].name);fx('checkpoint');}
    const boosted=s.active>0&&recipe.power==='boost';
    let ax=Number(input.right)-Number(input.left),ay=Number(input.down)-Number(input.up);
    if(ax&&ay){ax*=.707;ay*=.707;}
    if(input.aim){s.x+=(clamp(input.aim.x,35,W-35)-s.x)*Math.min(1,dt*12);s.y+=(clamp(input.aim.y,295,H-34)-s.y)*Math.min(1,dt*12);}
    s.x=clamp(s.x+ax*dt*(boosted?490:390),35,W-35);
    s.y=clamp(s.y+ay*dt*300,295,H-34);
    if(input.powerPressed)power();
    fireDelay-=dt;
    if(input.action&&fireDelay<=0){
      for(const shift of boosted?[-15,15]:[0])s.bolts.push({x:s.x+shift,y:s.y-25});
      fireDelay=boosted?.12:.17;fx('fire');
    }
    if(s.elapsed>=nextWave && s.elapsed<39)spawn();
    if(s.elapsed>=nextStar)spawnStars();
    if(s.elapsed>=38&&!s.boss&&!s.bossCleared){
      s.boss={x:480,y:-75,hp:7+recipe.chapters[2].pressure*2,max:7+recipe.chapters[2].pressure*2,
        warning:0,cycle:2.4,slot:s.x,beam:0};say('Carrier ahead!');fx('checkpoint');
    }
    for(const e of s.enemies){
      e.age+=dt;if(e.age<0){e.y=-65;continue;}
      const t=e.age*pace,p=e.pattern, amplitude=p==='sweep'?128:p==='weave'?86:63;
      const angle=t*(p==='sweep'?.88:p==='weave'?1.65:2.3)+e.phase;
      const curve=p==='zigzag'?Math.asin(Math.sin(angle))*2/Math.PI:Math.sin(angle);
      e.x=clamp(e.anchor+amplitude*curve,42,W-42);
      e.y=t<1.1?-50+t*145:109+e.row*58+Math.sin(t*1.4+e.phase)*26+Math.max(0,t-5)*67;
      if(e.y>s.y-20&&Math.abs(e.x-s.x)<40&&Math.abs(e.y-s.y)<30){e.hp=0;strike();}
    }
    if(s.elapsed>=nextEnemyShot){
      const shooters=s.enemies.filter(e=>e.y>70&&e.y<300&&e.hp>0);
      if(shooters.length){
        const e=shooters[Math.floor(random()*shooters.length)], angle=clamp((s.x-e.x)/440,-.75,.75);
        s.sparks.push({x:e.x,y:e.y+16,vx:angle*115,vy:138*pace,warn:.45});
      }
      nextEnemyShot+=Math.max(.8,2.0-.2*recipe.chapters[s.chapter].pressure)/pace;
    }
    if(s.boss){
      const b=s.boss,age=s.elapsed-38;
      b.y=Math.min(124,-75+age*125);
      const freq=recipe.pattern==='sweep'?.54:recipe.pattern==='weave'?.84:1.04;
      b.x=480+Math.sin(age*freq+seed%5)*240;
      b.cycle-=dt;
      if(b.cycle<=0){b.slot=s.x;b.warning=1.05;b.cycle=3.8-.28*recipe.chapters[2].pressure;}
      if(b.warning>0){
        b.warning-=dt;if(b.warning<=0){b.beam=.28;fx('beam');}
      }
      if(b.beam>0){b.beam-=dt;if(Math.abs(s.x-b.slot)<26)strike();}
    }
    for(const b of s.bolts){
      b.y-=dt*550;
      const enemy=s.enemies.find(e=>e.hp>0&&e.y>0&&Math.abs(b.x-e.x)<32&&Math.abs(b.y-e.y)<24);
      if(enemy){
        enemy.hp=0;b.gone=true;s.tagged++;chain=chainTime>0?Math.min(chain+1,5):1;chainTime=1.5;
        s.score+=75+25*chain;fx('tag');burst(enemy.x,enemy.y,'#86f9eb');
      }else if(s.boss&&Math.abs(b.x-s.boss.x)<62&&Math.abs(b.y-s.boss.y)<38){
        b.gone=true;s.boss.hp--;s.score+=30;burst(b.x,b.y,'#ffdd8d',4);fx('tag');
        if(s.boss.hp<=0){burst(s.boss.x,s.boss.y,'#ffe097',32);s.boss=null;s.bossCleared=true;s.score+=500;say('Carrier cleared!');fx('checkpoint');}
      }
    }
    for(const p of s.sparks){
      if(p.warn>0){p.warn-=dt;continue;}
      p.x+=p.vx*dt;p.y+=p.vy*dt;
      if(Math.abs(s.x-p.x)<21&&Math.abs(s.y-p.y)<21){p.gone=true;strike();}
    }
    for(const p of s.starsInFlight){
      p.y+=dt*104;if(Math.abs(p.x-s.x)<36&&Math.abs(p.y-s.y)<32){
        p.gone=true;s.stars++;s.score+=90;
        if(s.stars%2===0){s.charge=Math.min(2,s.charge+1);say('Power recharged');}
        fx('star');burst(p.x,p.y,'#ffe077',7);
      }
    }
    for(const p of s.particles){p.life-=dt;p.x+=p.vx*dt;p.y+=p.vy*dt;}
    s.enemies=s.enemies.filter(e=>e.hp>0&&e.y<H+45);
    s.bolts=s.bolts.filter(b=>!b.gone&&b.y>-12);
    s.sparks=s.sparks.filter(p=>!p.gone&&p.y<H+20);
    s.starsInFlight=s.starsInFlight.filter(p=>!p.gone&&p.y<H+22);
    s.particles=s.particles.filter(p=>p.life>0);
    if(s.phase==='playing'&&s.elapsed>=46.5&&s.bossCleared&&s.tagged>=recipe.goal)s.phase='won';
    else if(s.phase==='playing'&&s.elapsed>=60)s.phase='lost';
  }
  function sprite(c,img,x,y,w){const h=w*img.height/img.width;c.drawImage(img,x-w/2,y-h/2,w,h);}
  function draw(c){
    const img=art.scenery;const width=Math.max(W*1.07,H*img.width/img.height*1.09),height=width*img.height/img.width;
    c.drawImage(img,(W-width)/2+Math.sin(s.elapsed*.1+seed%9)*14,(H-height)/2+Math.sin(s.elapsed*.14)*7,width,height);
    c.fillStyle='rgba(6,14,30,.17)';c.fillRect(0,0,W,H);
    for(let i=0;i<30;i++){const x=(i*677+seed%647)%W,y=(i*179+s.elapsed*(13+i%24))%H;
      c.fillStyle=i%3?'#c9fff858':'#b0fff282';c.fillRect(x,y,2,2+i%3);}
    if(s.boss){
      const b=s.boss;
      if(b.warning>0||b.beam>0){
        c.fillStyle=b.beam>0?'#ffdb77bb':'#ffb86724';c.fillRect(b.slot-25,80,50,H);
        c.strokeStyle=b.beam>0?'#fff8c0':'#ffd870';c.setLineDash(b.beam>0?[]:[9,8]);c.lineWidth=2;
        c.beginPath();c.moveTo(b.slot-25,80);c.lineTo(b.slot-25,H);c.moveTo(b.slot+25,80);c.lineTo(b.slot+25,H);c.stroke();c.setLineDash([]);
      }
      sprite(c,art.drone1,b.x,b.y,135);c.fillStyle='#122138';c.fillRect(b.x-53,b.y-43,106,6);c.fillStyle='#f5b870';c.fillRect(b.x-52,b.y-42,104*b.hp/b.max,4);
    }
    const frame=Math.floor(s.elapsed*5)%2;
    for(const e of s.enemies)if(e.age>0)sprite(c,art[e.skin+frame],e.x,e.y,66);
    for(const p of s.starsInFlight)sprite(c,art.star,p.x,p.y,32);
    c.lineCap='round';
    for(const b of s.bolts){
      c.strokeStyle='#5ee7ff';c.lineWidth=6;c.beginPath();c.moveTo(b.x,b.y+7);c.lineTo(b.x,b.y-8);c.stroke();
      c.strokeStyle='#edffff';c.lineWidth=2;c.stroke();
    }
    for(const p of s.sparks){
      if(p.warn>0){c.strokeStyle='#ffcf7a';c.lineWidth=2;c.beginPath();c.arc(p.x,p.y,6+4*Math.sin(p.warn*16)**2,0,Math.PI*2);c.stroke();}
      else{c.fillStyle='#ff9953';c.beginPath();c.arc(p.x,p.y,7,0,Math.PI*2);c.fill();c.fillStyle='#fff5ac';c.fillRect(p.x-2,p.y-4,4,8);}
    }
    const plume=12+Math.sin(s.elapsed*36)*5;
    c.fillStyle='#68f1fc';c.beginPath();c.moveTo(s.x-8,s.y+16);c.lineTo(s.x,s.y+28+plume);c.lineTo(s.x+8,s.y+16);c.fill();
    if(!s.immune||Math.floor(s.elapsed*10)%2){
      c.save();if(art.custom || recipe.hero && recipe.hero!=='comet')c.imageSmoothingEnabled=false;
      sprite(c,art.custom||art['ship'+frame],s.x,s.y,85);c.restore();
    }
    if(s.active>0&&recipe.power==='shield'){
      c.fillStyle='#70eafa22';c.strokeStyle='#86faff';c.lineWidth=3;c.beginPath();c.ellipse(s.x,s.y,51,39,0,0,Math.PI*2);c.fill();c.stroke();
    }
    for(const p of s.particles){c.globalAlpha=Math.min(1,p.life*3);c.fillStyle=p.color;c.fillRect(p.x,p.y,4,4);}
    c.globalAlpha=1;
  }
  function stats(){return {x:Math.round(s.x),y:Math.round(s.y),hull:s.hull,tagged:s.tagged,goal:recipe.goal,stars:s.stars,charge:s.charge,activePower:s.active>0,bolts:s.bolts.length,
    sparks:s.sparks.map(p=>({x:Math.round(p.x),y:Math.round(p.y),vx:Math.round(p.vx),vy:Math.round(p.vy),warn:p.warn>0})),
    enemies:s.enemies.filter(e=>e.y>0).map(e=>({x:Math.round(e.x),y:Math.round(e.y)})),boss:s.boss?{x:Math.round(s.boss.x),hp:s.boss.hp,warning:s.boss.warning>0,beamX:s.boss.slot}:null,bossCleared:s.bossCleared};}
  return {s,step,draw,stats,duration:60,initial:'Tag '+recipe.goal+' scouts and clear the carrier in the final wave.',
    hud:()=>[s.hull+' hull',s.tagged+'/'+recipe.goal+' scouts',s.score+' pts'],
    result:()=>s.phase==='won'?'Carrier cleared · '+s.tagged+' scouts tagged':s.hull<=0?'Your hull ran out. Move away from the glowing sparks.':'Time ran out. Aim for the carrier in the final wave.'};
}
