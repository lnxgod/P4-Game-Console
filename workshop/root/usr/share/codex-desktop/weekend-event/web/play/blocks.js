// An original mosaic puzzle. Saved recipes choose from these bounded, connected pieces.
const designs = {
  mote:['#'], pair:['##'], elbow:['#.','##'], rail:['###'],
  step:['##.','.##'], arch:['#.#','###'], spire:['.#.','.#.','###'], branch:['#..','###','..#']
};
const shapes = Object.fromEntries(Object.entries(designs).map(([name,rows]) =>
  [name, rows.flatMap((row,y) => [...row].flatMap((cell,x) => cell==='#' ? [[x,y]] : []))]));
const swatches = {
  garden:['#9fd87c','#ffa97d','#c3a0df','#f3cf69','#85d6c1','#f69ca9'],
  ocean:['#73d5d6','#f7b27c','#98b8ed','#eadb86','#72cca5','#d894d5'],
  space:['#9da9f1','#f6b475','#9fd0ba','#ed92b9','#bedc80','#83ccdf']
};
const atmospheres = {
  daylight: ['#253b43','#14282d','#839b90'], moonlight:['#191e3b','#141629','#8187b4'],
  sunset:['#4f364c','#211f30','#c69b89'], aurora:['#22454e','#162b38','#75beb2']
};
const gravity = {cruise:.96, arcade:.70, turbo:.46};

function random(seed) {
  let state = seed >>> 0;
  return () => { state = (Math.imul(1664525,state) + 1013904223) >>> 0; return state / 4294967296; };
}
function extent(cells, dim) { return Math.max(...cells.map(cell => cell[dim])) + 1; }
function turned(cells) {
  const height = extent(cells,1);
  return cells.map(([x,y]) => [height - 1 - y,x]);
}
function stamp(ctx,x,y,side,color,kind,custom) {
  ctx.fillStyle='#142b36'; ctx.fillRect(x+1,y+1,side-1,side-1);
  ctx.fillStyle=color; ctx.fillRect(x+1,y+1,side-3,side-3);
  ctx.fillStyle='#ffffff60'; ctx.fillRect(x+2,y+2,side-5,Math.max(1,side*.09));
  ctx.fillStyle='#182e3948'; ctx.fillRect(x+3,y+side-6,side-6,3);
  if(custom) {
    ctx.imageSmoothingEnabled=false;
    const size=Math.max(8,Math.floor(side*.68));
    ctx.drawImage(custom,Math.floor(x+(side-size)/2),Math.floor(y+(side-size)/2),size,size);
    return;
  }
  const unit=Math.max(1,Math.floor((side-6)/7)), dx=Math.floor(x+(side-7*unit)/2), dy=Math.floor(y+(side-7*unit)/2);
  emblems[kind].forEach((row,iy)=>{for(let ix=0;ix<7;ix++)if(row[ix]==='#')ctx.fillRect(dx+ix*unit,dy+iy*unit,unit,unit);});
}
const emblems={
  petals:['.......','..#.#..','.##.##.','...#...','.##.##.','..#.#..','.......'],
  gems:['.......','..###..','.##.##.','.##.##.','..###..','...#...','.......'],
  stars:['...#...','...#...','.#####.','..###..','..#.#..','.#...#.','.......'],
  shells:['.......','..###..','.##.##.','#.#.#.#','#..#..#','..###..','.......'],
  gears:['.......','..#.#..','.#####.','###.###','.#####.','..#.#..','.......']
};
function label(ctx,words,x,y,size,color,align='left',weight=650) {
  ctx.fillStyle=color;ctx.textAlign=align;ctx.font=weight+' '+size+'px system-ui, sans-serif';
  ctx.fillText(words,x,y);ctx.textAlign='left';
}
function backdrop(ctx,theme,light,seed) {
  const [sky,base,ink]=atmospheres[light]||atmospheres.daylight;
  const grad=ctx.createLinearGradient(0,0,0,540);grad.addColorStop(0,sky);grad.addColorStop(1,base);
  ctx.fillStyle=grad;ctx.fillRect(0,0,960,540);
  const rnd=random(seed ^ 0xa8f7f111);ctx.fillStyle=ink+'3f';
  for(let i=0;i<75;i++){
    const x=Math.floor(rnd()*960),y=Math.floor(rnd()*510),d=i%5===0?4:2;
    ctx.fillRect(x,y,d,d);
  }
  if(theme==='garden'){
    for(let i=0;i<32;i++){
      const x=Math.floor(rnd()*960),h=22+Math.floor(rnd()*53);
      ctx.fillRect(x,540-h,3,h);
      for(let j=0;j<3;j++){
        const y=540-h+9+j*13,side=j%2===0?-1:1;
        ctx.fillRect(x+(side<0?-9:2),y,8,3);ctx.fillRect(x+(side<0?-13:7),y-3,6,4);
      }
    }
  } else if(theme==='ocean'){
    for(let i=0;i<5;i++)for(let x=0;x<960;x+=9){
      const y=465+i*15+Math.round(Math.sin(x/82+i)*8+Math.sin(x/40)*3);
      ctx.fillRect(x,y,9,2);
    }
  } else {
    ctx.strokeStyle=ink+'40';ctx.lineWidth=2;
    for(let i=0;i<5;i++){
      const x=i%2?730:21,y=50+i*96;ctx.beginPath();ctx.moveTo(x,y);
      for(let j=1;j<=4;j++){const px=x+j*32,py=y+rnd()*35;ctx.lineTo(px,py);ctx.fillRect(px-2,py-2,4,4);}ctx.stroke();
    }
  }
}

export function makeBlocks(recipe,art={},cue=()=>{}) {
  const rules=recipe.puzzle, cols=rules.width, rows=rules.height;
  const rng=random(recipe.seed), palette=swatches[recipe.theme], bag=[];
  const s={phase:'playing',chapter:0,elapsed:0,score:0,lines:0,combo:0,placed:0,
    board:Array.from({length:rows},()=>Array(cols).fill(0)),active:null,nextPiece:null};
  let fall=0, lock=0, lockMoves=0, heldX=0, repeat=0, prevUp=false, prevAction=false, flash=0, lastClear=0;
  function sample(){
    if(!bag.length){
      bag.push(...rules.pieces);
      for(let i=bag.length-1;i>0;i--){const j=Math.floor(rng()*(i+1));[bag[i],bag[j]]=[bag[j],bag[i]];}
    }
    return bag.pop();
  }
  function fits(cells,x,y) {
    return cells.every(([dx,dy])=>x+dx>=0&&x+dx<cols&&y+dy>=0&&y+dy<rows&&s.board[y+dy][x+dx]===0);
  }
  function spawn() {
    const name=s.nextPiece || sample(), cells=shapes[name];
    const x=Math.floor((cols-extent(cells,0))/2);
    s.nextPiece=sample();s.active={name,cells,x,y:0,color:rules.pieces.indexOf(name)+1};
    fall=lock=lockMoves=0;
    if(!fits(cells,x,0)){s.phase='lost';s.active=null;}
  }
  function slide(dx,rotate=false){
    const a=s.active;
    const cells=rotate?turned(a.cells):a.cells;
    for(const shift of rotate?[0,-1,1,-2,2]:[dx]){
      if(!fits(cells,a.x+shift,a.y))continue;
      if(lock>0&&lockMoves<5){lock=0;lockMoves++;}
      a.x+=shift;a.cells=cells;return true;
    }
    return false;
  }
  function landY(){
    const a=s.active;
    let y=a.y;while(fits(a.cells,a.x,y+1))y++;return y;
  }
  function settle(){
    const a=s.active;
    for(const [dx,dy] of a.cells)s.board[a.y+dy][a.x+dx]=a.color;
    s.placed++;
    const rest=s.board.filter(row=>row.includes(0)), cleared=rows-rest.length;
    s.combo=cleared?s.combo+1:0;
    s.score+=a.cells.length*2;
    if(cleared){
      s.lines+=cleared;s.score+=cleared*cleared*70+(s.combo-1)*35;
      s.board=Array.from({length:cleared},()=>Array(cols).fill(0)).concat(rest);
      flash=.42;lastClear=cleared;cue('star');
    } else cue('tag');
    if(s.lines>=recipe.goal){s.active=null;s.phase='won';}
    else spawn();
  }
  spawn();

  function step(dt,input={}) {
    if(s.phase!=='playing'||!Number.isFinite(dt)||dt<=0)return;
    dt=Math.min(dt,.1);s.elapsed+=dt;flash=Math.max(0,flash-dt);
    const x=Number(Boolean(input.right||input.rightPressed))-Number(Boolean(input.left||input.leftPressed));
    if(x!==heldX || (x<0 && input.leftPressed) || (x>0 && input.rightPressed)){
      heldX=x;repeat=.17;
      if(x)slide(x);
    } else if(x){
      repeat-=dt;
      if(repeat<=0){slide(x);repeat+=.071;}
    }
    const rotate=input.upPressed||(input.up&&!prevUp),drop=input.actionPressed||(input.action&&!prevAction);
    prevUp=Boolean(input.up);prevAction=Boolean(input.action);
    if(rotate)slide(0,true);
    if(drop){
      const y=landY();s.score+=y-s.active.y;s.active.y=y;settle();return;
    }
    const a=s.active;
    if(!fits(a.cells,a.x,a.y+1)){
      lock+=dt;
      if(lock>=.34)settle();
      return;
    }
    lock=0;
    const delay=input.down?.065:Math.max(.19,gravity[recipe.pace]-.022*s.lines);
    fall+=dt/delay;
    while(fall>=1&&fits(a.cells,a.x,a.y+1)){fall--;a.y++;}
  }

  function draw(ctx) {
    backdrop(ctx,recipe.theme,recipe.light||recipe.presentation.light,recipe.seed);
    const side=Math.min(36,Math.floor(476/rows)), width=cols*side, height=rows*side;
    const bx=Math.floor((960-width)/2), by=Math.floor((540-height)/2);
    ctx.fillStyle='#152831';ctx.fillRect(bx-7,by-7,width+14,height+14);
    ctx.fillStyle='#80aaa9';ctx.fillRect(bx-4,by-4,width+8,height+8);
    ctx.fillStyle='#152a35';ctx.fillRect(bx,by,width,height);
    for(let y=0;y<rows;y++)for(let x=0;x<cols;x++){
      const v=s.board[y][x],px=bx+x*side,py=by+y*side;
      if(v)stamp(ctx,px,py,side,palette[v-1],rules.tiles,art.custom);
      else {ctx.fillStyle=(x+y)%2?'#203641':'#253b44';ctx.fillRect(px+1,py+1,side-1,side-1);}
    }
    if(s.active){
      const a=s.active,y0=landY();ctx.strokeStyle='#d2f4d48a';ctx.lineWidth=2;
      for(const [dx,dy] of a.cells)ctx.strokeRect(bx+(a.x+dx)*side+3,by+(y0+dy)*side+3,side-6,side-6);
      for(const [dx,dy] of a.cells)stamp(ctx,bx+(a.x+dx)*side,by+(a.y+dy)*side,side,palette[a.color-1],rules.tiles,art.custom);
    }
    if(flash>0){ctx.fillStyle='rgba(205,255,197,'+(flash*.16)+')';ctx.fillRect(bx,by,width,height);}
    const lx=34,rx=Math.max(754,bx+width+20);
    label(ctx,'ROW GOAL',lx,103,15,'#afd1c8');
    label(ctx,s.lines+' / '+recipe.goal,lx,148,40,'#fff6db');
    ctx.fillStyle='#546e72';ctx.fillRect(lx,164,151,5);ctx.fillStyle='#c3e8a8';ctx.fillRect(lx,164,151*Math.min(1,s.lines/recipe.goal),5);
    label(ctx,'SCORE',lx,223,15,'#afd1c8');label(ctx,String(s.score),lx,261,33,'#fff6db');
    if(flash>0)label(ctx,'+'+lastClear+(lastClear===1?' row':' rows'),lx,303,25,'#c3e8a8');
    label(ctx,'NEXT PIECE',rx,103,15,'#afd1c8');
    const color=palette[rules.pieces.indexOf(s.nextPiece)],n=25;
    for(const [dx,dy] of shapes[s.nextPiece])stamp(ctx,rx+dx*n,125+dy*n,n,color,rules.tiles,art.custom);
    label(ctx,'↑  Rotate',rx,285,18,'#f2f1db');label(ctx,'↓  Lower',rx,319,18,'#f2f1db');
    label(ctx,'Space  Drop',rx,353,18,'#f2f1db');
  }
  function stats(){
    const a=s.active;
    return {cols,rows,goal:recipe.goal,lines:s.lines,score:s.score,placed:s.placed,nextPiece:s.nextPiece,
      active:a?{name:a.name,x:a.x,y:a.y,cells:a.cells.map(p=>[...p]),landingY:landY()}:null,
      board:s.board.map(row=>[...row])};
  }
  return {s,step,draw,stats,initial:'Fill '+recipe.goal+(recipe.goal===1?' complete row':' complete rows')+' with falling tiles. The dotted outline shows where your piece will land.',
    hud:()=>[s.lines+'/'+recipe.goal+' rows',s.score+' points'],
    result:()=>s.phase==='won'?'You finished the mosaic with '+s.score+' points!':
      'The pieces reached the top. You cleared '+s.lines+' of '+recipe.goal+' rows.'};
}
