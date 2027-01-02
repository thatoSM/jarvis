// Every way back to the old core (jarvis/app/core3d.js), with a pretend page: no browser and no graphics card needed.
const vm=require('vm'),fs=require('fs'),assert=require('assert'),path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../jarvis/app/core3d.js'),'utf8');
const idle={fps:15},busy={fps:60};
function world({setting,start='ok',drawFails=false}={}){
 const w={now:0,logged:[],oldDraws:0,newDraws:0,canvases:[],disposed:0,lost:false,flat:false,timers:[],listeners:{}};
 const canvas=()=>{const c={on:{},addEventListener:(k,f)=>c.on[k]=f,cloneNode:()=>canvas(),replaceWith:n=>w.canvases.push(n)};return c};
 const ctx={console:{warn(){},error(){}},setTimeout:f=>w.timers.push(f),clockNow:()=>w.now,
  document:{addEventListener:(k,f)=>w.listeners[k]=f,getElementById:()=>({classList:{add:()=>w.flat=true}})},
  window:{HUD_CORE:setting,pywebview:{api:{core_fallback:async why=>w.logged.push(why)}}},
  makeReactor:()=>({lost:()=>false,draw:()=>w.oldDraws++})};
 vm.createContext(ctx);vm.runInContext(source,ctx);
 ctx.makeCore3d=()=>{if(start!=='ok')throw new Error(start);return{lost:()=>w.lost,dispose:()=>w.disposed++,draw:()=>{if(drawFails)throw new Error('boom');w.newDraws++}}};
 w.first=canvas();w.core=ctx.makeReactor(w.first);w.again=c=>ctx.makeReactor(c);
 // `seconds` of pictures, one every `gap` seconds
 w.run=(seconds,gap,m=busy)=>{for(let t=0;t<seconds-1e-9;t+=gap){w.now+=gap*1000;w.core.draw(gap,m,{})}};
 return w}
const checks={
 new_core_at_normal_speed(){const w=world();w.run(60,1/60);w.run(60,1/15,idle);w.run(60,.2,{fps:5});assert.strictEqual(w.oldDraws,0);assert.deepStrictEqual(w.logged,[])},
 forced_old(){const w=world({setting:'old'});w.run(1,1/60);assert(w.oldDraws&&!w.newDraws);assert.deepStrictEqual(w.logged,[]);assert.strictEqual(w.canvases.length,0)},
 cannot_start(){const w=world({start:'no WebGL'});w.run(1,1/60);assert(w.oldDraws&&!w.newDraws);assert.strictEqual(w.logged.length,1);assert(/could not start: no WebGL/.test(w.logged[0]));assert.strictEqual(w.canvases.length,1,'the old core needs a fresh canvas')},
 breaks_while_drawing(){const w=world({drawFails:true});w.run(1,1/60);assert(w.oldDraws>=59);assert.strictEqual(w.logged.length,1);assert(/stopped drawing/.test(w.logged[0]))},
 too_slow_for_three_seconds(){const w=world();w.run(3,1/60);w.run(2.5,.1);assert.strictEqual(w.oldDraws,0,'gave up before 3 seconds');w.run(1,.1);assert(w.oldDraws);assert.strictEqual(w.disposed,1);
  w.run(5,.1);assert.strictEqual(w.logged.length,1,'one line only');assert(/too slow/.test(w.logged[0]))},
 slow_at_rest_too(){const w=world();w.run(3,1/15,idle);w.run(5,.3,idle);assert(w.oldDraws)},
 a_hiccup_is_not_slow(){const w=world();w.run(3,1/60);for(let i=0;i<20;i++){w.run(.8,.1);w.run(3,1/60)}w.run(30,30);assert.strictEqual(w.oldDraws,0,'one long stall must not count as 3 seconds')},
 hidden_and_back_is_not_slow(){const w=world();for(let i=0;i<20;i++){w.run(3,1/60);w.listeners.visibilitychange();w.now+=60000}assert.strictEqual(w.oldDraws,0)},
 context_lost_and_not_back(){const w=world();w.lost=true;w.first.on.webglcontextlost();w.timers.shift()();w.run(1,1/60);assert(w.oldDraws);assert(/context was lost/.test(w.logged[0]))},
 context_restored_builds_again(){const w=world();const next=w.again(w.first);assert.strictEqual(w.disposed,1);assert(!next.lost())},
};
// the real draw(), with a pretend three.js that takes anything and notes the size it is drawn at
checks.at_rest_as_large_as_speaking=()=>{const ratios=[];
 const any=()=>{const store={};const f=function(){};return new Proxy(f,{get:(t,k)=>k===Symbol.toPrimitive?()=>0:k==='programs'?[]:k in store?store[k]:store[k]=any(),set:(t,k,v)=>(store[k]=v,true),apply:()=>any(),construct:()=>any()})};
 function Renderer(){const r=any();r.setPixelRatio=v=>ratios.push(v);r.getPixelRatio=()=>0;return r}
 const THREE=new Proxy({WebGLRenderer:Renderer},{get:(t,k)=>k in t?t[k]:t[k]=any()});
 const ctx={THREE,devicePixelRatio:1.25,makeReactor:()=>null,window:{},document:{}};vm.createContext(ctx);vm.runInContext(source,ctx);
 const core=ctx.makeCore3d({clientWidth:1084,clientHeight:681});
 const m=(renderScale,speaking)=>({renderScale,move:.016,weight:{speaking,listening:0,thinking:0,reconnecting:0},level:speaking,breath:0,scale:1,lean:[0,0],glance:[0,0],shake:0,spin:0,stepAngle:0,seg:0,amber:0,bright:1,hue:0,ring:-1,arc:null});
 for(const[scale,speaking]of[[.6,0],[1,1]])core.draw(.016,m(scale,speaking),{calm:false,x:540,y:260,r:170,px:0,py:0});
 assert.strictEqual(ratios.length,2);assert.strictEqual(ratios[0],ratios[1],'smaller at rest');assert(ratios[0]>1.5,'not sharp: '+ratios[0])};
let bad=0;for(const[name,check]of Object.entries(checks)){try{check();console.log('ok   '+name)}catch(e){bad++;console.log('FAIL '+name+': '+e.message.split('\n')[0])}}
process.exit(bad?1:0);
