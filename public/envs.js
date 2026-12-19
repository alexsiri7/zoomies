(function(){
// The three levels' scenery: each builder returns {root,bg,fog,near,far,hemi,light,update}, and game.js shows one at a time.
const {lam,box}=window.ZoomiesThings;

function canvasTex(w,h,draw){const c=document.createElement('canvas');c.width=w;c.height=h;draw(c.getContext('2d'));const t=new THREE.CanvasTexture(c);t.wrapS=t.wrapT=THREE.RepeatWrapping;return t;}
function strip(w,tex,y){const m=new THREE.Mesh(new THREE.PlaneGeometry(w,400),new THREE.MeshLambertMaterial({map:tex}));m.rotation.x=-Math.PI/2;m.position.set(0,y||0,-150);return m;}
// Mirrored walls down both sides of the track, each with its own texture so the two can scroll in opposite directions.
function sideWalls(root,texFactory,height,y,matOpts){
  const geo=new THREE.PlaneGeometry(400,height);
  return [-1,1].map(side=>{
    const tex=texFactory(),m=new THREE.Mesh(geo,new THREE.MeshLambertMaterial(Object.assign({map:tex},matOpts)));
    m.rotation.y=-side*Math.PI/2;m.position.set(side*5,y,-150);root.add(m);return tex;
  });
}
function skyGradient(stops){
  return canvasTex(2,256,g=>{const gr=g.createLinearGradient(0,0,0,256);stops.forEach(([at,c])=>gr.addColorStop(at,c));g.fillStyle=gr;g.fillRect(0,0,2,256);});
}
// The per-frame update for scenery that scrolls past and is placed again far ahead once it is behind the camera.
function scrollingDecor(items,place,resetZ){
  return d=>items.forEach(g=>{g.position.z+=d;if(g.position.z>resetZ)place(g,-200-Math.random()*20);});
}

// ===== Environment 1: inside =====
function makeInside(){
  const root=new THREE.Group();
  const floorTex=canvasTex(128,128,g=>{
    const woods=['#b07a4f','#a36f47','#bb8658','#9d6a44'];
    for(let i=0;i<4;i++){g.fillStyle=woods[i];g.fillRect(i*32,0,32,128);}
    g.fillStyle='rgba(60,35,20,.45)';
    for(let i=0;i<4;i++){g.fillRect(i*32,0,2,128);g.fillRect(i*32,(i*37)%128,32,2);}
  });floorTex.repeat.set(3,60);root.add(strip(10,floorTex));
  const rugTex=canvasTex(128,128,g=>{
    g.fillStyle='#b4443a';g.fillRect(0,0,128,128);
    g.fillStyle='#e9c46a';g.fillRect(0,0,6,128);g.fillRect(122,0,6,128);
    g.fillStyle='rgba(251,239,224,.6)';[128/3,256/3].forEach(x=>g.fillRect(x-2,0,4,60));
    g.fillStyle='rgba(233,196,106,.5)';g.beginPath();g.moveTo(64,70);g.lineTo(76,94);g.lineTo(64,118);g.lineTo(52,94);g.fill();
  });rugTex.repeat.set(1,50);root.add(strip(7,rugTex,0.01));
  const wp=()=>canvasTex(128,128,g=>{
    g.fillStyle='#9bb89a';g.fillRect(0,0,128,128);
    g.fillStyle='#b3cbb0';g.fillRect(0,0,40,128);g.fillRect(64,0,40,128);
    g.fillStyle='#fbefe0';for(let y=12;y<128;y+=32){g.fillRect(50,y,4,4);g.fillRect(114,y+16,4,4);}
  });
  const [wL,wR]=sideWalls(root,wp,7,3.5);wL.repeat.set(100,1.5);wR.repeat.set(100,1.5);
  const skirtGeo=new THREE.BoxGeometry(0.1,0.35,400),skirtMat=lam(0xfbefe0);
  [-4.95,4.95].forEach(x=>{const s=new THREE.Mesh(skirtGeo,skirtMat);s.position.set(x,0.17,-150);root.add(s);});
  const frameColors=[0xe9c46a,0xe07a5f,0x3d5a80,0xf4a261,0x81b29a];
  const decor=[];
  function place(g,z){const side=Math.random()<.5?-1:1;g.position.x=side*4.93;g.position.z=z;}
  for(let i=0;i<24;i++){
    const g=new THREE.Group(),kind=i%3;
    if(kind===0){g.add(new THREE.Mesh(new THREE.BoxGeometry(0.12,1.1,1.4),lam(0x6b4226)),new THREE.Mesh(new THREE.BoxGeometry(0.14,0.8,1.1),lam(frameColors[i%5])));g.position.y=2.6;}
    else if(kind===1){const k=new THREE.Mesh(new THREE.SphereGeometry(0.09,8,8),lam(0xe9c46a));k.position.set(0,-0.1,0.55);g.add(new THREE.Mesh(new THREE.BoxGeometry(0.12,3,1.6),lam(0xfbefe0)),k);g.position.y=1.5;}
    else{g.add(new THREE.Mesh(new THREE.BoxGeometry(0.12,1.6,1.8),lam(0xfbefe0)),new THREE.Mesh(new THREE.BoxGeometry(0.14,1.3,1.5),new THREE.MeshBasicMaterial({color:0x2f3f6b})),new THREE.Mesh(new THREE.BoxGeometry(0.16,1.3,0.08),lam(0xfbefe0)));g.position.y=2.8;}
    place(g,-i*9-Math.random()*4);root.add(g);decor.push(g);
  }
  const scrollDecor=scrollingDecor(decor,place,12);
  return {root,bg:new THREE.Color(0xf1d9bb),fog:0xf1d9bb,near:28,far:95,hemi:[0xfff0dc,0x8a5a3a],light:[0.95,0xffd6a0,0.75],
    update(d){floorTex.offset.y+=d/(400/60);rugTex.offset.y+=d/8;wL.offset.x+=d/4;wR.offset.x-=d/4;scrollDecor(d);}};
}

// ===== Environment 2: garden =====
function makeGarden(){
  const root=new THREE.Group();
  const ground=new THREE.Mesh(new THREE.PlaneGeometry(400,400),new THREE.MeshLambertMaterial({color:0x6fa35a}));
  ground.rotation.x=-Math.PI/2;ground.position.set(0,-0.03,-150);root.add(ground);
  const grassTex=canvasTex(64,64,g=>{g.fillStyle='#7fb069';g.fillRect(0,0,64,64);
    for(let i=0;i<70;i++){g.fillStyle=i%2?'#6a9a55':'#94c47a';g.fillRect(Math.random()*64,Math.random()*64,2,5);}});
  grassTex.repeat.set(8,80);root.add(strip(40,grassTex,-0.01));
  const pathTex=canvasTex(128,128,g=>{
    g.fillStyle='#d9cbb0';g.fillRect(0,0,128,128);
    g.fillStyle='#c4b394';g.fillRect(0,0,128,3);g.fillRect(0,64,128,3);g.fillRect(64,0,3,64);g.fillRect(20,64,3,64);g.fillRect(100,64,3,64);
    g.fillStyle='#8a7a5c';g.fillRect(0,0,5,128);g.fillRect(123,0,5,128);
    g.fillStyle='rgba(255,255,255,.55)';[128/3,256/3].forEach(x=>g.fillRect(x-2,20,4,30));
  });pathTex.repeat.set(1,50);root.add(strip(7,pathTex,0.01));
  const fence=()=>canvasTex(64,64,g=>{
    g.fillStyle='#f5efe2';
    for(let x=4;x<64;x+=16){g.fillRect(x,14,10,50);g.beginPath();g.moveTo(x,14);g.lineTo(x+5,4);g.lineTo(x+10,14);g.fill();}
    g.fillRect(0,24,64,5);g.fillRect(0,48,64,5);
  });
  const [fL,fR]=sideWalls(root,fence,1.5,0.75,{transparent:true,alphaTest:.5,side:THREE.DoubleSide});fL.repeat.set(200,1);fR.repeat.set(200,1);
  const decor=[];
  function place(g,z){const side=Math.random()<.5?-1:1;g.position.x=side*(7+Math.random()*14);g.position.z=z;const s=0.8+Math.random()*0.8;g.scale.set(s,s,s);}
  const leafMats=[lam(0x4f7d4a),lam(0x5f9a52),lam(0x3f6b3c)];
  for(let i=0;i<30;i++){
    const g=new THREE.Group();
    const trunk=new THREE.Mesh(new THREE.CylinderGeometry(0.25,0.35,2.4,6),lam(0x7a4a2c));trunk.position.y=1.2;g.add(trunk);
    const top=new THREE.Mesh(new THREE.IcosahedronGeometry(1.6,0),leafMats[i%3]);top.position.y=3.3;g.add(top);
    if(i%3===0){const f=new THREE.Mesh(new THREE.SphereGeometry(0.2,6,6),lam(0xe07a5f));f.position.set(0.8,3.6,0.9);g.add(f);}
    place(g,-Math.random()*210);root.add(g);decor.push(g);
  }
  const scrollDecor=scrollingDecor(decor,place,14);
  return {root,bg:skyGradient([[0,'#6ec0e0'],[.75,'#bfe6ee'],[1,'#e6f5f0']]),fog:0xd9eff0,near:32,far:115,hemi:[0xfffbe8,0x4f7d4a],light:[1.0,0xfff2d0,0.8],
    update(d){grassTex.offset.y+=d/5;pathTex.offset.y+=d/8;fL.offset.x+=d/2;fR.offset.x-=d/2;scrollDecor(d);}};
}

// ===== Environment 3: rooftops at night =====
function makeRooftops(){
  const root=new THREE.Group();
  const slate=()=>canvasTex(128,128,g=>{
    g.fillStyle='#4a5468';g.fillRect(0,0,128,128);
    for(let r=0;r<4;r++){const off=r%2?16:0;for(let c=-1;c<4;c++){
      g.fillStyle=['#525d73','#46506a','#58637a'][(r+c+3)%3];g.fillRect(c*32+off+1,r*32+1,30,30);}}
  });
  const roofTex=slate();roofTex.repeat.set(1,50);
  const path=strip(7,roofTex);
  const lanesTex=canvasTex(128,128,g=>{g.fillStyle='rgba(255,236,170,.35)';[128/3,256/3].forEach(x=>g.fillRect(x-2,10,4,40));g.fillStyle='#8a4a3a';g.fillRect(0,0,6,128);g.fillRect(122,0,6,128);});
  lanesTex.repeat.set(1,50);
  root.add(path);
  const lanes=strip(7,lanesTex,0.01);lanes.material.transparent=true;root.add(lanes);
  const slopeTexL=slate(),slopeTexR=slate();slopeTexL.repeat.set(1,50);slopeTexR.repeat.set(1,50);
  [[-1,slopeTexL],[1,slopeTexR]].forEach(([side,tex])=>{
    const grp=new THREE.Group();grp.position.set(side*3.5,0,0);grp.rotation.z=-side*0.6;
    const m=strip(6,tex);m.position.x=side*3;grp.add(m);root.add(grp);
  });
  const street=new THREE.Mesh(new THREE.PlaneGeometry(400,400),new THREE.MeshLambertMaterial({color:0x1d2238}));
  street.rotation.x=-Math.PI/2;street.position.set(0,-9,-150);root.add(street);
  // Moon and stars
  const moon=new THREE.Mesh(new THREE.CircleGeometry(9,40),new THREE.MeshBasicMaterial({color:0xfff4d6,fog:false}));
  moon.position.set(-40,45,-280);root.add(moon);
  const sg=new THREE.BufferGeometry(),pts=[];
  for(let i=0;i<300;i++)pts.push((Math.random()-.5)*500,15+Math.random()*160,-160-Math.random()*150);
  sg.setAttribute('position',new THREE.Float32BufferAttribute(pts,3));
  root.add(new THREE.Points(sg,new THREE.PointsMaterial({color:0xffffff,size:2,sizeAttenuation:false,fog:false})));
  // Neighbouring houses with lit windows
  const wallCols=[0x6b5a7a,0x5a6a8a,0x7a5a5a,0x5a7a72].map(c=>lam(c));
  const roofMat=lam(0x3a4258),winOn=new THREE.MeshBasicMaterial({color:0xffd27a}),winOff=lam(0x2a3048),brick=lam(0x8a4a3a);
  const decor=[];
  function place(g,z){const side=Math.random()<.5?-1:1;g.userData.side=side;g.position.x=side*(9+Math.random()*9);g.position.z=z;g.position.y=-4-Math.random()*2;}
  for(let i=0;i<22;i++){
    const g=new THREE.Group();
    g.add(box(4,5,5,wallCols[i%4],0,0));
    const r=box(3.5,3.5,5.2,roofMat,0,2.5);r.rotation.z=Math.PI/4;g.add(r);
    g.add(box(0.8,2,0.8,brick,0.9,4.2,1));
    for(let wy=0;wy<2;wy++)for(let wz=0;wz<2;wz++){
      const lit=Math.random()<.55;[-1,1].forEach(sd=>{const w=box(0.1,0.9,0.8,lit?winOn:winOff,sd*2.02,-0.8+wy*1.8,-1.2+wz*2.4);g.add(w);});
    }
    place(g,-Math.random()*210);root.add(g);decor.push(g);
  }
  const scrollDecor=scrollingDecor(decor,place,16);
  return {root,bg:skyGradient([[0,'#0b1030'],[.7,'#26295a'],[1,'#4a3f6b']]),fog:0x2e2f5c,near:26,far:100,hemi:[0x9fb0e8,0x2a2440],light:[0.85,0xc8d4ff,0.6],
    update(d){roofTex.offset.y+=d/8;lanesTex.offset.y+=d/8;slopeTexL.offset.y+=d/8;slopeTexR.offset.y+=d/8;scrollDecor(d);}};
}

window.ZoomiesEnvs={makeInside,makeGarden,makeRooftops};
})();
