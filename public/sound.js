(function(){
// All the game's sound, synthesised live with the Web Audio API (no audio files). It reads no DOM, storage or game
// state: game.js passes in the tune, the tempo and the mute setting.
let actx=null,master=null,musicGain=null,noiseBuf=null,muted=false;
function init(){
  if(!actx){
    const AC=window.AudioContext||window.webkitAudioContext;if(!AC)return;
    actx=new AC();master=actx.createGain();master.gain.value=muted?0:0.8;master.connect(actx.destination);
    musicGain=actx.createGain();musicGain.gain.value=0.2;musicGain.connect(master);
  }
  if(actx.state==='suspended')actx.resume();
}
function tone(freq,dur,type,vol,when,dest,slideTo){
  if(!actx)return;const t0=when||actx.currentTime;
  const o=actx.createOscillator(),g=actx.createGain();
  o.type=type||'sine';o.frequency.setValueAtTime(freq,t0);
  if(slideTo)o.frequency.exponentialRampToValueAtTime(slideTo,t0+dur);
  g.gain.setValueAtTime(0.0001,t0);g.gain.exponentialRampToValueAtTime(vol,t0+0.01);g.gain.exponentialRampToValueAtTime(0.0001,t0+dur);
  o.connect(g);g.connect(dest||master);o.start(t0);o.stop(t0+dur+0.02);
}
function noise(dur,vol,freq,q,delay){
  if(!actx)return;
  if(!noiseBuf){noiseBuf=actx.createBuffer(1,actx.sampleRate*0.5,actx.sampleRate);const d=noiseBuf.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1;}
  const t0=actx.currentTime+(delay||0);const src=actx.createBufferSource();src.buffer=noiseBuf;
  const f=actx.createBiquadFilter();f.type='bandpass';f.frequency.value=freq;f.Q.value=q||1;
  const g=actx.createGain();g.gain.setValueAtTime(vol,t0);g.gain.exponentialRampToValueAtTime(0.0001,t0+dur);
  src.connect(f);f.connect(g);g.connect(master);src.start(t0);src.stop(t0+dur);
}
function meow(delay,pitch){
  if(!actx)return;const t0=actx.currentTime+(delay||0),p=pitch||1;
  const o=actx.createOscillator();o.type='sawtooth';
  const f=actx.createBiquadFilter();f.type='bandpass';f.Q.value=3;
  const g=actx.createGain();
  o.frequency.setValueAtTime(520*p,t0);o.frequency.linearRampToValueAtTime(840*p,t0+0.13);
  o.frequency.linearRampToValueAtTime(760*p,t0+0.32);o.frequency.exponentialRampToValueAtTime(420*p,t0+0.62);
  f.frequency.setValueAtTime(900,t0);f.frequency.linearRampToValueAtTime(2300,t0+0.15);f.frequency.linearRampToValueAtTime(1100,t0+0.62);
  g.gain.setValueAtTime(0.0001,t0);g.gain.exponentialRampToValueAtTime(0.35,t0+0.05);
  g.gain.setValueAtTime(0.3,t0+0.42);g.gain.exponentialRampToValueAtTime(0.0001,t0+0.66);
  o.connect(f);f.connect(g);g.connect(master);o.start(t0);o.stop(t0+0.7);
}
const sfx={
  crunch(){noise(0.06,0.55,2000+Math.random()*900,2);noise(0.05,0.35,1600+Math.random()*600,2,0.05);tone(1568,0.09,'triangle',0.12);},
  bowl(){if(!actx)return;[784,988,1175,1568].forEach((f,i)=>tone(f,0.28,'triangle',0.2,actx.currentTime+i*0.07));noise(0.08,0.5,2400,2,0.05);noise(0.08,0.4,1900,2,0.13);},
  jump(){tone(360,0.18,'sine',0.22,null,null,760);},
  hit(){noise(0.25,0.6,160,0.7);tone(130,0.25,'sine',0.4,null,null,55);meow(0.12,1.15);},
  crash(){noise(0.3,0.7,160,0.7);tone(130,0.3,'sine',0.45,null,null,50);meow(0.2,0.85);},
  level(){if(!actx)return;[523,659,784,1047,1319].forEach((f,i)=>tone(f,0.3,'triangle',0.22,actx.currentTime+i*0.09));meow(0.5,1.25);}
};
const N={C5:523,D5:587,E5:659,G5:784,A5:880,C6:1047};
const MEL=['E5','G5','A5',0,'G5','E5','D5',0,'C5','D5','E5','G5','A5',0,'G5',0,
           'A5','C6','A5','G5','E5',0,'D5','E5','G5',0,'E5','D5','C5',0,0,0].map(n=>n?N[n]:0);
const BASS=[[131,110,87,98],[98,131,110,87],[110,87,98,82]];
let musicOn=false,mStep=0,nextNote=0,mTimer=null,tune=0,gameSpeed=null;
// The beat follows the game speed, which getSpeed returns.
function startMusic(getSpeed){if(!actx||musicOn)return;musicOn=true;gameSpeed=getSpeed;mStep=0;nextNote=actx.currentTime+0.08;mTimer=setInterval(schedule,25);}
function stopMusic(){musicOn=false;clearInterval(mTimer);}
function schedule(){
  const bpm=128+Math.min(48,Math.max(0,(gameSpeed()-17)*2));const sd=60/bpm/2;
  const tr=[1,1.122,0.84][tune],bass=BASS[tune],wave=['triangle','square','sine'][tune],vol=[0.32,0.12,0.4][tune];
  while(nextNote<actx.currentTime+0.12){
    const m=MEL[mStep%MEL.length];if(m)tone(m*tr,sd*0.9,wave,vol,nextNote,musicGain);
    if(mStep%8===0)tone(bass[Math.floor(mStep/8)%4],sd*7,'sine',0.55,nextNote,musicGain);
    if(mStep%8===4)tone(bass[Math.floor(mStep/8)%4]*1.5,sd*3,'sine',0.3,nextNote,musicGain);
    nextNote+=sd;mStep++;
  }
}
function setTune(i){tune=i;}
function setMuted(m){muted=m;if(master)master.gain.setTargetAtTime(muted?0:0.8,actx.currentTime,0.02);}

window.ZoomiesSound={init,sfx,meow,startMusic,stopMusic,setTune,setMuted};
})();
