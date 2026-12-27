// The HUD's timings, measured on jarvis/app/motion.js at 60 pictures a second. Every number may be 20% off and no more.
const {MOTION,makeMotion,seeded}=require('../jarvis/app/motion.js');
const assert=require('assert');
const DT=1/60;
const near=(got,want,what)=>assert(Math.abs(got-want)<=Math.abs(want)*.2+DT+1e-9,`${what}: ${got}, wanted ${want}`);
const quiet=extra=>Object.assign({state:'idle',mic:0,voice:0,steps:0,ok:0,fail:0,stops:0,inputIdle:0,day:null,calm:false,target:null},extra);
function run(m,seconds,input,see){let out;for(let i=0;i<Math.round(seconds/DT);i++){out=m.step(DT,quiet(input));if(see)see(out,(i+1)*DT)}return out}
const fresh=(seed=7)=>{const m=makeMotion(seeded(seed));run(m,.5,{});return m};
const checks={
 rates(){const m=fresh();let o=run(m,1,{});assert.strictEqual(o.fps,15);assert.strictEqual(o.renderScale,.6);
  for(const state of['listening','thinking','acting','speaking']){o=run(m,.5,{state});assert.strictEqual(o.fps,60,state);assert.strictEqual(o.renderScale,1,state)}
  assert.deepStrictEqual(MOTION.globe,{idle:2,asked:30});assert.strictEqual(MOTION.poll,.04)},
 breath(){const m=fresh();const tops=[];let last=0,rising=true,hi=0;run(m,60,{},(o,t)=>{hi=Math.max(hi,Math.abs(o.breath));if(rising&&o.breath<last){tops.push(t);rising=false}else if(!rising&&o.breath>last)rising=true;last=o.breath});
  near(hi,.03,'breath size');const gaps=tops.slice(2).map((t,i)=>t-tops[i+1]);assert(gaps.every(g=>g>=3.5*.8&&g<=5.5*1.2),gaps);assert(Math.max(...gaps)-Math.min(...gaps)>.3,'every cycle the same length');
  hi=0;run(m,20,{calm:true},o=>hi=Math.max(hi,Math.abs(o.breath)));near(hi,.01,'calm breath')},
 spin(){const m=fresh();let prev=m.step(DT,quiet()).spin;const rates=[];run(m,120,{},o=>{rates.push((o.spin-prev)/DT);prev=o.spin});
  assert(Math.min(...rates)>=.08*.8&&Math.max(...rates)<=.14*1.2,[Math.min(...rates),Math.max(...rates)]);assert(Math.max(...rates)-Math.min(...rates)>.01,'no drift')},
 glance(){const m=fresh();const starts=[],ends=[];let out=false,hi=0,began=0;run(m,120,{},(o,t)=>{const d=Math.hypot(...o.glance);hi=Math.max(hi,d);if(!out&&d>0){out=true;starts.push(t)}else if(out&&d===0){out=false;ends.push(t)}});
  const gaps=starts.slice(1).map((t,i)=>t-starts[i]);assert(gaps.length>5&&gaps.every(g=>g>=6*.8&&g<=14*1.2),gaps);assert(hi>=2*.8&&hi<=4*1.2,hi);near(ends[0]-starts[0]-MOTION.glance.out,1.2,'glance back')},
 away(){const m=fresh();let o;for(let i=0;i<301;i++)o=m.step(1,quiet({inputIdle:i}));assert(o.away);o=m.step(.2,quiet({inputIdle:400}));assert.strictEqual(o.fps,5);near(o.bright,.6,'away dim');
  let greeted=0;o=run(m,DT,{inputIdle:0});assert(!o.away&&o.greet);run(m,.1,{},p=>greeted=Math.max(greeted,p.bright));near(greeted-1,.15,'perk on return');
  const n=fresh();for(let i=0;i<400;i++)o=n.step(1,quiet({inputIdle:null}));assert(!o.away,'no reading must not mean away')},
 perk(){const m=fresh();let peak=0,at=0,size=0,settled=0;run(m,1,{state:'listening'},(o,t)=>{if(o.bright>peak){peak=o.bright;at=t}size=Math.max(size,o.scale-o.breath);if(Math.abs(o.bright-1)>.15*.05)settled=t});
  near(peak-1,.15,'brightness');near(size-1,.04,'size');assert(at<=.1*1.2,'peak at '+at);assert(settled<=.4*1.2,'settled at '+settled);
  run(m,1,{state:'listening'});let again=0;run(m,.1,{state:'listening',mic:.5},o=>again=Math.max(again,o.bright));near(again-1,.15,'perk when you start to speak')},
 nothingFromSoundBeforeWaking(){const a=fresh(),b=fresh();const x=run(a,2,{}),y=run(b,2,{mic:1,voice:1});assert.deepStrictEqual(x,y)},
 interrupt(){const m=fresh();run(m,2,{state:'speaking',voice:.8});let stopped=null,listening=null,held=0,prev=null;
  run(m,.5,{state:'listening',stops:1},(o,t)=>{if(prev&&stopped===null&&o.spin===prev.spin&&o.level===prev.level)stopped=t-DT;if(prev&&o.spin===prev.spin&&o.state==='speaking')held+=DT;if(listening===null&&o.state==='listening'){listening=t;assert.strictEqual(o.weight.listening,1,'no blend after an interrupt')}prev=o});
  assert(stopped!==null&&stopped<=.12*1.2,'stopped at '+stopped);near(listening,.2,'listening after the hold')},
 blend(){const m=fresh();let t1=null;run(m,1,{state:'thinking'},(o,t)=>{if(t1===null&&o.weight.thinking>=1)t1=t});near(t1,.25,'blend')},
 voice(){const m=fresh();run(m,1,{state:'speaking'});let up=null,down=null;run(m,.3,{state:'speaking',voice:1},(o,t)=>{if(up===null&&o.level>=1-1/Math.E)up=t});near(up,.03,'attack');
  run(m,1,{state:'speaking',voice:1});run(m,.6,{state:'speaking',voice:0},(o,t)=>{if(down===null&&o.level<=1/Math.E)down=t});near(down,.12,'release')},
 thinking(){const m=fresh();run(m,.5,{state:'thinking'});const jumps=[];let prev=m.step(DT,quiet({state:'thinking'})).seg,moving=false;
  run(m,20,{state:'thinking'},(o,t)=>{const d=o.seg-prev;prev=o.seg;if(d>1e-9&&!moving){jumps.push(t);moving=true}else if(d<=1e-9)moving=false});
  const gaps=jumps.slice(1).map((t,i)=>t-jumps[i]);assert(gaps.every(g=>g>=1/6*.8&&g<=1/2*1.2),gaps);assert(Math.max(...gaps)-Math.min(...gaps)>.1,'evenly spaced')},
 acting(){const m=fresh();run(m,1,{state:'acting',steps:0});let o=run(m,1,{state:'acting',steps:0});assert.strictEqual(o.stepAngle,0,'moved without a step');
  o=run(m,.5,{state:'acting',steps:1});near(o.stepAngle,Math.PI*2/18,'one step');o=run(m,.5,{state:'acting',steps:3});near(o.stepAngle,3*Math.PI*2/18,'three steps')},
 attention(){const m=fresh();run(m,1,{state:'acting'});let full=null;let o=run(m,1,{state:'acting',target:[100,0]},(p,t)=>{if(full===null&&p.lean[0]>=12-1e-9)full=t});
  near(o.lean[0],12,'lean');assert(o.arc&&o.arc[0]===1);let home=null;run(m,1.5,{state:'acting',target:null},(p,t)=>{if(home===null&&p.lean[0]===0)home=t});near(home,.6,'return');
  o=run(m,1,{state:'acting'});assert.strictEqual(o.arc,null,'no target, no arc')},
 reactions(){const m=fresh();let ringEnd=0;run(m,1,{ok:1},(o,t)=>{if(o.ring>=0)ringEnd=t});near(ringEnd,.5,'ring');
  let shake=0,amber=0,hi=0;run(m,1,{ok:1,fail:1},(o,t)=>{if(o.shake!==0)shake=t;if(o.amber)amber=t;hi=Math.max(hi,Math.abs(o.shake))});near(shake,.18,'shake');near(amber,.6,'amber');near(hi,2,'shake size');
  const o=run(m,1,{ok:1,fail:1});assert(o.ring<0&&!o.amber,'something fired with nothing new')},
 priority(){const m=fresh();run(m,.2,{fail:1});const o=run(m,DT,{fail:1,stops:1});assert(o.ring<0&&o.shake===0&&!o.amber,'an interrupt must cancel the failure');
  const n=fresh();assert.strictEqual(run(n,.1,{state:'waiting',fail:1}).amber,1)},
 daylight(){const m=fresh();near(run(m,.1,{day:0}).hue,15,'night hue');assert.strictEqual(run(m,.1,{day:1}).hue,0);assert.strictEqual(run(m,.1,{day:null}).hue,0)},
 calm(){const m=fresh();let worst=0;run(m,60,{calm:true},o=>worst=Math.max(worst,Math.hypot(...o.glance)));assert.strictEqual(worst,0);
  let o=run(m,1,{calm:true,state:'acting',target:[1,0]});assert.deepStrictEqual(o.lean,[0,0]);run(m,.1,{calm:true,fail:1},p=>assert.strictEqual(p.shake,0))},
 numbers(){const L=MOTION.labels,P=MOTION.panel;assert.deepStrictEqual([L.max,L.px,L.opacity,L.fade,L.converge,L.grow,L.from],[5,12,.7,.2,.35,.3,.9]);
  assert.deepStrictEqual([P.scale,P.bright,P.hold,P.gpuBusy,P.gpuFor,P.gpuHot],[1.06,.2,8,95,10,82])},
};
let bad=0;for(const[name,check]of Object.entries(checks)){try{check();console.log('ok   '+name)}catch(e){bad++;console.log('FAIL '+name+': '+e.message.split('\n')[0])}}
process.exit(bad?1:0);
