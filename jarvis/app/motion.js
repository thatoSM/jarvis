// ---------- how the HUD moves: every number is in MOTION, everything runs on seconds (dt), never on frame counts ----------
// No drawing here: makeMotion() turns "what is happening" into numbers that core.js and hud.js draw, so the timings are testable.
// Priority when two want the same thing: interrupt > failure > waiting for yes > state > attention > glance > breath.
const MOTION={
 fps:{idle:15,active:60,away:5},scale:{idle:.6,active:1},globe:{idle:2,asked:30},poll:.04,
 breath:{size:.03,calm:.01,min:3.5,max:5.5},
 spin:{min:.08,max:.14,listening:.3,thinking:.11,acting:.11,speaking:.3,waiting:.05,reconnecting:-.45},
 glance:{min:6,max:14,px:[2,4],out:.25,back:1.2},
 away:{after:300,dim:.4,greet:4},
 perk:{bright:.15,size:.04,rise:.08,damping:.6,freq:22,speech:.15,quiet:.05,gap:.5},
 interrupt:{stop:.12,hold:.08},
 blend:.25,
 think:{min:2,max:6,ease:.07},
 step:{parts:18,ease:.2},
 voice:{attack:.03,release:.12},
 lean:{px:12,out:.25,back:.6},
 success:{ring:.5},
 failure:{shake:.18,px:2,hz:16,amber:.6},
 daylight:{hue:15},
 labels:{max:5,px:12,opacity:.7,fade:.2,converge:.35,grow:.3,from:.9},
 panel:{scale:1.06,bright:.2,hold:8,gpuBusy:95,gpuFor:10,gpuHot:82,due:5}};

// random motion can be seeded, so a recording or a test plays the same every time
function seeded(seed){let a=seed>>>0;return()=>{a=(a+0x6D2B79F5)|0;let t=Math.imul(a^a>>>15,1|a);t=(t+Math.imul(t^t>>>7,61|t))^t;return((t^t>>>14)>>>0)/4294967296}}

const STATES=['listening','thinking','acting','speaking','waiting','reconnecting','idle'];
const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
const toward=(v,goal,max)=>v+clamp(goal-v,-max,max);   // at a steady speed, arriving exactly

// the bump when he wakes: up in `rise`, then a spring home
function perkShape(t){const p=MOTION.perk;if(t<0)return 0;if(t<p.rise){const x=t/p.rise;return x*x*(3-2*x)}
 const u=t-p.rise,z=p.damping,w=p.freq,wd=w*Math.sqrt(1-z*z);return Math.exp(-z*w*u)*(Math.cos(wd*u)+z/Math.sqrt(1-z*z)*Math.sin(wd*u))}

function makeMotion(rnd=Math.random){
 const between=(a,b)=>a+rnd()*(b-a),M=MOTION;
 const weight=Object.fromEntries(STATES.map(s=>[s,s==='idle'?1:0]));
 let state='idle',seen=null,breathT=0,breathLen=between(M.breath.min,M.breath.max),spin=0,rate=between(M.spin.min,M.spin.max),drift=rate,driftLeft=4;
 let glanceIn=between(M.glance.min,M.glance.max),glanceT=1e9,glanceDir=[0,0],perkT=1e9,stopT=1e9,ringT=1e9,failT=1e9;
 let open=0,thinkLeft=0,seg=0,segGoal=0,stepGoal=0,stepAt=0,level=0,quietFor=1e9,away=false,quietIdle=0,greetT=1e9;
 const lean=[0,0];let dir=null;
 function step(dt,i){
  const st=STATES.includes(i.state)?i.state:'idle';open+=dt;
  // counters from the voice program: only a change means something happened, and the first reading is only the start
  const count={steps:i.steps,ok:i.ok,fail:i.fail,stops:i.stops},did=k=>seen&&count[k]!=null&&seen[k]!=null&&count[k]>seen[k]?count[k]-seen[k]:0;
  if(did('stops')){stopT=0;ringT=failT=perkT=1e9}
  const stopping=stopT<M.interrupt.stop+M.interrupt.hold;
  // everything that moves runs on `go`: it slows to nothing within 120 ms of an interrupt and holds there
  const go=stopping?dt*Math.max(0,1-(stopT+dt)/M.interrupt.stop):dt;stopT+=dt;
  if(!stopping){if(did('ok'))ringT=0;if(did('fail'))failT=0;const n=did('steps');if(n)stepGoal+=n*Math.PI*2/M.step.parts}
  seen=count;
  const was=state;if(!stopping)state=st;
  // perk up on waking, and when you start to speak while he listens
  const mic=state==='listening'?i.mic||0:0;
  if(was==='idle'&&state==='listening')perkT=0;
  if(state==='listening'){if(mic>M.perk.speech&&quietFor>=M.perk.gap&&perkT>.5)perkT=0;quietFor=mic<M.perk.quiet?quietFor+dt:0}else quietFor=1e9;
  // away: nothing from mouse, keyboard or voice for five minutes. No reading of the mouse and keyboard = never away
  quietIdle=state==='idle'?quietIdle+dt:0;
  // inputIdle = seconds since the mouse or keyboard moved; quietIdle = seconds since his last conversation (as long as the page has been open)
  const gone=i.inputIdle!=null&&state==='idle'&&i.inputIdle>=M.away.after&&(away||quietIdle>=Math.min(M.away.after,open-dt));
  if(away&&!gone){perkT=0;greetT=0}away=gone;
  // states cross-fade in 250 ms; after an interrupt, listening is there at once
  for(const s of STATES){const goal=s===state?1:0;weight[s]=was!==state&&stopT<=M.interrupt.stop+M.interrupt.hold+dt*2?goal:toward(weight[s],goal,go/M.blend)}
  // the voice, attack 30 ms and release 120 ms
  const heard=state==='speaking'?i.voice||0:mic;
  level+=(heard-level)*(1-Math.exp(-go/(heard>level?M.voice.attack:M.voice.release)));
  // breath: every cycle a new length, so it never ticks like a clock
  breathT+=go/breathLen;if(breathT>=1){breathT-=1;breathLen=between(M.breath.min,M.breath.max)}
  const breath=(i.calm?M.breath.calm:M.breath.size)*-Math.cos(breathT*Math.PI*2)*weight.idle;
  driftLeft-=go;if(driftLeft<=0){driftLeft=between(3,8);drift=between(M.spin.min,M.spin.max)}
  const want=state==='idle'?drift:M.spin[state]??M.spin.min;rate=toward(rate,want,go*(state==='idle'?.03:2));spin+=go*rate*(i.calm?.25:1);
  // a glance, only at rest
  glanceT+=go;glanceIn-=go;
  if(glanceIn<=0){glanceIn=between(M.glance.min,M.glance.max);if(state==='idle'&&!i.calm&&!away){glanceT=0;const a=between(0,Math.PI*2),r=between(...M.glance.px);glanceDir=[Math.cos(a)*r,Math.sin(a)*r]}}
  let g=glanceT<M.glance.out?glanceT/M.glance.out:clamp(1-(glanceT-M.glance.out)/M.glance.back,0,1);g=g*g*(3-2*g);
  if(state!=='idle'||i.calm)g=0;
  // thinking: the segments step unevenly, 2 to 6 times a second
  if(state==='thinking'){thinkLeft-=go;if(thinkLeft<=0){thinkLeft+=1/between(M.think.min,M.think.max);segGoal+=between(.12,.42)}}else thinkLeft=0;
  seg=toward(seg,segGoal,go*.42/M.think.ease);
  stepAt=toward(stepAt,stepGoal,Math.max(go*Math.PI*2/M.step.parts/M.step.ease,(stepGoal-stepAt)*go/M.step.ease));
  // attention: lean toward the window being worked on. Unknown target = no lean
  const t=state==='acting'&&!i.calm&&i.target?i.target:null;
  if(t){const n=Math.hypot(t[0],t[1]);dir=n>1?[t[0]/n,t[1]/n]:null}else dir=null;
  for(let k=0;k<2;k++)lean[k]=toward(lean[k],dir?dir[k]*M.lean.px:0,go*M.lean.px/(dir?M.lean.out:M.lean.back));
  perkT+=dt;ringT+=go;failT+=go;greetT+=dt;
  const perk=perkShape(perkT),ring=ringT<M.success.ring?ringT/M.success.ring:-1,failing=failT<M.failure.amber;
  const shake=failT<M.failure.shake&&!i.calm?M.failure.px*Math.sin(failT*M.failure.hz*Math.PI*2)*(1-failT/M.failure.shake):0;
  const busy=state!=='idle'||stopping||perkT<.4||ring>=0||failing;
  return{state,weight,level,spin,seg,stepAngle:stepAt,breath,stopping,
   scale:1+breath+M.perk.size*perk,bright:(1+M.perk.bright*perk)*(away?1-M.away.dim:1),
   glance:[glanceDir[0]*g,glanceDir[1]*g],lean:[lean[0],lean[1]],arc:dir,ring,shake,
   amber:failing?1:state==='waiting'?weight.waiting:0,
   hue:i.day==null?0:M.daylight.hue*(1-clamp(i.day,0,1)),
   away,greet:greetT<M.away.greet,move:go,
   fps:away?M.fps.away:busy?M.fps.active:M.fps.idle,
   renderScale:state==='idle'?M.scale.idle:M.scale.active}}
 return{step}}
if(typeof module!=='undefined')module.exports={MOTION,makeMotion,seeded,perkShape};
