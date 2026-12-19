(function(){
const reduceMotion=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
const $=id=>document.getElementById(id);
const {lam,box,cyl,LEVELS,kibble,bowl,bob}=window.ZoomiesThings;
const {LANES,MAX_LIVES,BASE_Y,JUMP_VY,LEVEL_BONUS,INVULN_SECS,score,levelSpeed,rampSpeed,nextSpawnGap,onGround,stepJump,collides,reward,planRow,levelProgress}=window.ZoomiesRules;
const {makeInside,makeGarden,makeRooftops}=window.ZoomiesEnvs;

let best=0;
try{best=parseInt(localStorage.getItem('zoomies-best')||'0',10)||0}catch(e){}
function saveBest(){try{localStorage.setItem('zoomies-best',String(best))}catch(e){}}
$('best').textContent=best?'Best '+best:'';

// ---------- Sound (public/sound.js) ----------
const sound=window.ZoomiesSound,{sfx}=sound;
let muted=false;
try{muted=localStorage.getItem('zoomies-muted')==='1'}catch(e){}
sound.setMuted(muted);
function setMuteUI(){const b=$('mute');b.textContent=muted?'🔇':'🔊';b.setAttribute('aria-label',muted?'Turn sound on':'Mute sound');}
setMuteUI();
$('mute').addEventListener('click',()=>{
  muted=!muted;try{localStorage.setItem('zoomies-muted',muted?'1':'0')}catch(e){}
  sound.init();sound.setMuted(muted);setMuteUI();
});

// ---------- Renderer / scene ----------
const stage=$('stage');
const renderer=new THREE.WebGLRenderer({antialias:true});
renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,2));
stage.appendChild(renderer.domElement);
const scene=new THREE.Scene();
scene.fog=new THREE.Fog(0xf1d9bb,28,95);
const camera=new THREE.PerspectiveCamera(62,1,0.1,400);
const camBase=new THREE.Vector3(0,3.4,7);
const hemi=new THREE.HemisphereLight(0xfff0dc,0x8a5a3a,0.95);scene.add(hemi);
const sunL=new THREE.DirectionalLight(0xffd6a0,0.75);sunL.position.set(3,9,4);scene.add(sunL);

const ENVS=[makeInside(),makeGarden(),makeRooftops()];
ENVS.forEach(e=>{e.root.visible=false;scene.add(e.root);});
let env=null;
function setEnv(i){
  ENVS.forEach((e,j)=>e.root.visible=j===i);env=ENVS[i];
  scene.background=env.bg;scene.fog.color.setHex(env.fog);scene.fog.near=env.near;scene.fog.far=env.far;
  hemi.color.setHex(env.hemi[0]);hemi.groundColor.setHex(env.hemi[1]);hemi.intensity=env.light[0];sunL.color.setHex(env.light[1]);sunL.intensity=env.light[2];
  document.body.style.background='#'+scene.fog.color.getHexString();
}
setEnv(0);

// ---------- Ginger & white cat ----------
const ginger=lam(0xe0853a),stripe=lam(0xb8612a),white=lam(0xfaf5ec),pink=lam(0xf2a3a8),dark=lam(0x2b1a12);
const cat=new THREE.Group();
cat.add(new THREE.Mesh(new THREE.BoxGeometry(0.72,0.55,1.25),ginger));
const belly=new THREE.Mesh(new THREE.BoxGeometry(0.74,0.22,1.05),white);belly.position.y=-0.2;cat.add(belly);
[-0.3,0.05,0.4].forEach(z=>{const s=new THREE.Mesh(new THREE.BoxGeometry(0.74,0.08,0.12),stripe);s.position.set(0,0.25,z);cat.add(s);});
const head=new THREE.Group();head.position.set(0,0.32,-0.72);cat.add(head);
head.add(new THREE.Mesh(new THREE.BoxGeometry(0.62,0.52,0.5),ginger));
const muzzle=new THREE.Mesh(new THREE.BoxGeometry(0.38,0.22,0.12),white);muzzle.position.set(0,-0.12,-0.28);head.add(muzzle);
const nose=new THREE.Mesh(new THREE.BoxGeometry(0.08,0.06,0.04),pink);nose.position.set(0,-0.04,-0.35);head.add(nose);
[-0.14,0.14].forEach(x=>{const e=new THREE.Mesh(new THREE.BoxGeometry(0.08,0.1,0.04),dark);e.position.set(x,0.08,-0.26);head.add(e);});
[-0.2,0.2].forEach(x=>{
  const ear=new THREE.Mesh(new THREE.ConeGeometry(0.14,0.28,4),ginger);ear.position.set(x,0.36,0.02);ear.rotation.y=Math.PI/4;head.add(ear);
  const inner=new THREE.Mesh(new THREE.ConeGeometry(0.07,0.16,4),pink);inner.position.set(x,0.33,-0.07);inner.rotation.y=Math.PI/4;head.add(inner);
});
const legs=[];
[[-0.24,-0.42],[0.24,-0.42],[-0.24,0.42],[0.24,0.42]].forEach(([x,z],i)=>{
  const pivot=new THREE.Group();pivot.position.set(x,-0.2,z);
  const leg=new THREE.Mesh(new THREE.BoxGeometry(0.16,0.4,0.16),i<2?white:ginger);leg.position.y=-0.2;
  const paw=new THREE.Mesh(new THREE.BoxGeometry(0.18,0.1,0.2),white);paw.position.y=-0.38;
  pivot.add(leg,paw);cat.add(pivot);legs.push(pivot);
});
const tail=new THREE.Group();tail.position.set(0,0.15,0.6);cat.add(tail);
const tailSeg=new THREE.Mesh(new THREE.CylinderGeometry(0.07,0.09,0.9,6),ginger);tailSeg.position.y=0.45;tail.add(tailSeg);
const tailTip=new THREE.Mesh(new THREE.SphereGeometry(0.1,6,6),white);tailTip.position.y=0.92;tail.add(tailTip);
scene.add(cat);
const shadow=new THREE.Mesh(new THREE.CircleGeometry(0.75,20),new THREE.MeshBasicMaterial({color:0x3a2014,transparent:true,opacity:.3}));
shadow.rotation.x=-Math.PI/2;shadow.position.y=0.03;scene.add(shadow);

let things=[];
const CENTRE_LANE=1;
const ENTRIES={
  tall:(L,sub)=>L.tall[sub],
  low:(L,sub)=>L.low[sub],
  kibble:()=>({build:kibble}),
  bowl:()=>({build:bowl}),
  finish:L=>({build:L.finish}),
};
function add(type,sub,lane,z){
  const {build,label}=ENTRIES[type](LEVELS[levelIdx%LEVELS.length],sub),m=build();
  m.position.x=LANES[lane];m.position.z=z;scene.add(m);
  things.push({type,label,mesh:m});
}
function spawnRow(z){planRow(LEVELS[levelIdx%LEVELS.length],Math.random).forEach(p=>add(p.type,p.sub,p.lane,z+p.dz));}
function clearThings(){things.forEach(t=>scene.remove(t.mesh));things=[];}

// ---------- State ----------
let state='menu',lane=1,py=BASE_Y,vy=0,speed=9,dist=0,eaten=0,bonus=0,nextSpawn=0,shake=0,t=0,run=0;
let lives=MAX_LIVES,invuln=0,levelIdx=0,levelDist=0,finishSpawned=false,transitioning=false,token=0;
function updateHud(){
  $('kibble').textContent=eaten+' kibble';
  $('lives').textContent='♥'.repeat(lives)+'♡'.repeat(MAX_LIVES-lives);
  $('lives').setAttribute('aria-label',lives+' lives left');
  $('lvlLabel').textContent='Level '+(levelIdx+1);
}
function showBanner(n,name){
  $('bLvl').textContent='Level '+n;$('bName').textContent=name;
  $('banner').classList.add('show');setTimeout(()=>$('banner').classList.remove('show'),1900);
}

function start(){
  token++;clearThings();lane=1;cat.position.x=0;py=BASE_Y;vy=0;dist=0;eaten=0;bonus=0;nextSpawn=28;
  lives=MAX_LIVES;invuln=0;levelIdx=0;levelDist=0;finishSpawned=false;transitioning=false;cat.visible=true;
  setEnv(0);sound.setTune(0);speed=levelSpeed(levelIdx);
  updateHud();state='play';$('menu').hidden=true;$('over').hidden=true;
  sound.init();sound.startMusic(()=>speed);showBanner(1,LEVELS[0].name);
}
function nextLevel(){
  const my=++token;transitioning=true;bonus+=LEVEL_BONUS;sfx.level();
  $('fade').style.opacity=1;
  setTimeout(()=>{
    if(my!==token)return;
    levelIdx++;clearThings();const L=LEVELS[levelIdx%LEVELS.length];
    setEnv(L.env);sound.setTune(L.tune);levelDist=0;finishSpawned=false;nextSpawn=30;speed=levelSpeed(levelIdx);
    updateHud();$('fade').style.opacity=0;
    const lap=Math.floor(levelIdx/LEVELS.length);
    showBanner(levelIdx+1,L.name+(lap?' (faster!)':''));
    transitioning=false;
  },420);
}
function pickupFx(){const k=$('kibble');k.classList.remove('pop');void k.offsetWidth;k.classList.add('pop');}
function hit(what){
  lives--;updateHud();
  $('flash').style.opacity=.45;setTimeout(()=>$('flash').style.opacity=0,110);
  shake=reduceMotion?0:0.35;
  if(lives<=0){gameOver(what);return;}
  sfx.hit();invuln=INVULN_SECS;
}
function gameOver(what){
  sfx.crash();sound.stopMusic();state='dying';shake=reduceMotion?0:0.45;token++;
  const s=score({dist,eaten,bonus});const nb=s>best;if(nb){best=s;saveBest();}
  setTimeout(()=>{
    state='over';cat.visible=true;
    $('overMsg').textContent='Your ninth life ended on '+what+', on level '+(levelIdx+1)+', after '+eaten+' kibble';
    $('finalScore').textContent=s;
    $('overBest').textContent=nb?'New best!':'Best '+best;
    $('best').textContent='Best '+best;
    $('over').hidden=false;$('againBtn').focus();
  },650);
}

function steer(d){if(state!=='play')return;lane=Math.max(0,Math.min(2,lane+d));}
function jump(){if(state!=='play')return;if(onGround(py)){vy=JUMP_VY;sfx.jump();}}

$('playBtn').addEventListener('click',()=>{start();sound.meow(0.05,1.1);});
$('againBtn').addEventListener('click',start);
window.addEventListener('keydown',e=>{
  const k=e.key;
  if(k==='ArrowLeft'||k==='a'){steer(-1);e.preventDefault();}
  else if(k==='ArrowRight'||k==='d'){steer(1);e.preventDefault();}
  else if(k==='ArrowUp'||k==='w'||k===' '){jump();e.preventDefault();}
  else if(k==='Enter'&&(state==='menu'||state==='over'))start();
});
let sx=0,sy=0,handled=false,down=false;
stage.addEventListener('pointerdown',e=>{down=true;sx=e.clientX;sy=e.clientY;handled=false;});
stage.addEventListener('pointermove',e=>{
  if(!down||handled)return;
  const dx=e.clientX-sx,dy=e.clientY-sy;
  if(Math.abs(dx)>28&&Math.abs(dx)>Math.abs(dy)){steer(dx>0?1:-1);handled=true;}
  else if(dy<-28&&Math.abs(dy)>Math.abs(dx)){jump();handled=true;}
});
stage.addEventListener('pointerup',()=>{if(down&&!handled)jump();down=false;});
stage.addEventListener('pointercancel',()=>{down=false;});

function resize(){
  const w=window.innerWidth,h=window.innerHeight,a=w/h;
  renderer.setSize(w,h,false);
  camera.aspect=a;camera.fov=a<1?62+(1-a)*42:62;camera.updateProjectionMatrix();
}
window.addEventListener('resize',resize);resize();
updateHud();

// ---------- Loop ----------
let last=performance.now();
function frame(now){
  const dt=Math.min((now-last)/1000,0.05);last=now;t+=dt;
  const spd=state==='play'?speed:(state==='dying'?0:8);
  const d=spd*dt;
  if(state==='play')advanceRun(dt,d);
  env.update(d);
  animateCat(dt,spd);
  moveThings(dt,d);
  followCamera(dt);
  renderer.render(scene,camera);
  requestAnimationFrame(frame);
}
function advanceRun(dt,d){
  speed=rampSpeed(speed,dt);
  dist+=d;levelDist+=d;
  if(!transitioning&&!finishSpawned)spawnIfDue(d);
  ({py,vy}=stepJump(py,vy,dt));
  if(invuln>0){invuln-=dt;cat.visible=invuln<=0||Math.floor(invuln*12)%2===0;}
  $('score').textContent=score({dist,eaten,bonus});
  $('fill').style.width=levelProgress(levelDist).percent+'%';
}
function spawnIfDue(d){
  const p=levelProgress(levelDist);
  if(p.spawning){nextSpawn-=d;if(nextSpawn<=0){spawnRow(-110);nextSpawn=nextSpawnGap(speed,Math.random);}}
  if(p.finishDue){add('finish',null,CENTRE_LANE,-110);finishSpawned=true;}
}
function animateCat(dt,spd){
  run+=spd*dt*0.9;
  const air=!onGround(py);
  legs.forEach((l,i)=>{l.rotation.x=air?(i<2?-0.8:0.8):Math.sin(run+(i%2?Math.PI:0)+(i<2?0:Math.PI/2))*0.9*Math.min(1,spd/10);});
  tail.rotation.z=Math.sin(t*6)*0.35;tail.rotation.x=0.5+(air?0.5:0);
  head.rotation.x=air?-0.15:Math.sin(run*2)*0.04;
  const tx=LANES[lane];
  cat.position.x+=(tx-cat.position.x)*Math.min(1,dt*13);
  cat.position.y=py+(air?0:Math.abs(Math.sin(run))*0.07);
  cat.rotation.z=(cat.position.x-tx)*0.25;cat.rotation.y=(cat.position.x-tx)*0.3;cat.rotation.x=vy*0.02;
  shadow.position.x=cat.position.x;
  const s=Math.max(.4,1-(py-BASE_Y)*0.25);shadow.scale.set(s,s,s);
}
function moveThings(dt,d){
  for(let i=things.length-1;i>=0;i--){
    const m=things[i].mesh;
    m.position.z+=d;
    if(m.userData.bob)bob(m,dt,t);
    if((state==='play'&&touch(things[i]))||m.position.z>9){scene.remove(m);things.splice(i,1);}
  }
}
// Acts on the cat touching thing o; true when o is used up.
function touch(o){
  const pos=o.mesh.position,r=reward(o.type);
  if(o.type==='finish'){if(!transitioning&&collides('finish',pos,cat.position.x,py))nextLevel();return false;}
  if(!r&&invuln>0)return false;
  if(!collides(o.type,pos,cat.position.x,py))return false;
  if(r)collect(o.type,r);else hit(o.label);
  return true;
}
function collect(type,r){
  eaten+=r.eaten;bonus+=r.bonus;
  if(type==='bowl')sfx.bowl();else sfx.crunch();
  pickupFx();updateHud();
}
function followCamera(dt){
  camera.position.set(camBase.x+cat.position.x*0.45,camBase.y+(py-BASE_Y)*0.25,camBase.z);
  if(shake>0){shake-=dt;camera.position.x+=(Math.random()-.5)*shake;camera.position.y+=(Math.random()-.5)*shake;}
  camera.lookAt(cat.position.x*0.6,1,-8);
}
requestAnimationFrame(frame);
})();
