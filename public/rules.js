(function(){
// The game's rules over plain numbers and objects. No DOM, THREE, storage or audio, so tests/rules.mjs can run them.
const LANES=[-2.3,0,2.3];
const LEVEL_LEN=650;
const MAX_LIVES=9;
const BASE_Y=0.62;
const JUMP_VY=9.5;
const GRAVITY=26;
const LEVEL_BONUS=100;
const INVULN_SECS=1.6;

const score=({dist,eaten,bonus})=>Math.floor(dist/2)+eaten*10+bonus;
const levelSpeed=levelIdx=>Math.min(30,17+levelIdx*2.5);
const rampSpeed=(speed,dt)=>Math.min(44,speed+0.3*dt);
const nextSpawnGap=(speed,rand)=>Math.max(9,17-speed*0.18)+rand()*5;

const onGround=py=>py<=BASE_Y+0.01;
function stepJump(py,vy,dt){vy-=GRAVITY*dt;py+=vy*dt;if(py<BASE_Y){py=BASE_Y;vy=0;}return {py,vy};}

// Whether a thing at pos ({x,y,z}, the cat at z=0) touches the cat at catX, py. The finish counts once it reaches the cat.
function collides(type,pos,catX,py){
  const dz=Math.abs(pos.z),dx=Math.abs(pos.x-catX);
  if(type==='finish')return pos.z>-0.5;
  if(type==='kibble')return dz<1&&dx<1&&Math.abs(pos.y-py)<1.2;
  if(type==='bowl')return dz<1&&dx<1&&py<1.6;
  if(type==='tall')return dz<0.95&&dx<1.2;
  return dz<0.7&&dx<1.2&&py<1.3;
}
// What eating a collectable adds to the run; null for anything that is not one.
const REWARDS={kibble:{eaten:1,bonus:0},bowl:{eaten:5,bonus:25}};
const reward=type=>REWARDS[type]||null;

// One row of things to spawn: one free lane that may hold a bowl or a line of kibble, obstacles from level in the others.
// dz is each thing's offset from the row's z.
function planRow(level,rand){
  const pick=o=>{const k=Object.keys(o);return k[Math.floor(rand()*k.length)];};
  const row=[],free=Math.floor(rand()*3);
  for(let lane=0;lane<3;lane++){
    if(lane===free){
      if(rand()<.12)row.push({type:'bowl',sub:null,lane,dz:-1});
      else if(rand()<.65)for(let k=0;k<3;k++)row.push({type:'kibble',sub:null,lane,dz:-k*2.2});
      continue;
    }
    const r=rand();
    if(r<.45)row.push({type:'tall',sub:pick(level.tall),lane,dz:0});
    else if(r<.78)row.push({type:'low',sub:pick(level.low),lane,dz:0});
  }
  return row;
}

// Rows spawn until shortly before the level's end, where the finish appears.
const levelProgress=levelDist=>({spawning:levelDist<LEVEL_LEN-15,finishDue:levelDist>=LEVEL_LEN,percent:Math.min(100,levelDist/LEVEL_LEN*100)});

window.ZoomiesRules={LANES,MAX_LIVES,BASE_Y,JUMP_VY,LEVEL_BONUS,INVULN_SECS,
  score,levelSpeed,rampSpeed,nextSpawnGap,onGround,stepJump,collides,reward,planRow,levelProgress};
})();
