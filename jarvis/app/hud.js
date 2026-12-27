// ---------- the HUD: a reactor that moves with the voice, and panels that come only when they matter ----------
const wait=t=>new Promise(r=>setTimeout(r,t));let busy=false;
const SAID={idle:'Ready',listening:'Listening',thinking:'Thinking',acting:'Working on your PC',speaking:'Speaking',reconnecting:'Reconnecting',waiting:'Waiting for your yes',problem:'Something went wrong'};
const hud=$('hud'),SVG='http://www.w3.org/2000/svg';
let reactor=null;try{reactor=makeReactor($('fx'))}catch(e){console.error(e)}
if(!reactor)hud.classList.add('flat');
$('fx').addEventListener('webglcontextlost',e=>e.preventDefault());
$('fx').addEventListener('webglcontextrestored',()=>{reactor=makeReactor($('fx'))});
let state='idle',calm=still,paused=false,voice={mic:0,voice:0},feed_={},clockNow=()=>Date.now();
const aim={x:0,y:0},par={x:0,y:0};
hud.addEventListener('pointermove',e=>{aim.x=e.clientX/innerWidth*2-1;aim.y=e.clientY/innerHeight*2-1});
hud.addEventListener('pointerleave',()=>{aim.x=aim.y=0});
function show_state(s){if(!SAID[s])s='idle';if(s===state)return;state=s;hud.dataset.s=s;$('core').setAttribute('aria-label',SAID[s])}

// ---- panels: each one is on only while it has something to say, and stays a little after ----
const until={};
function panel(id,wanted,linger=0){const now=clockNow();if(wanted)until[id]=now+linger;const on=wanted||now<(until[id]||0),n=$(id);
 if(on!==n.classList.contains('on')){n.classList.toggle('on',on);n.setAttribute('aria-hidden',!on);n.inert=!on}return on}
// nothing left to show: off at once, never an empty frame
const gone=id=>{until[id]=0;panel(id,false)};
const changed={};
const fresh=(key,value)=>{const s=JSON.stringify(value);if(changed[key]===s)return false;changed[key]=s;return true};

// ---- his words and the answer, which types itself out ----
let answer='',shown=0;
function setAnswer(text){const a=$('ans');if(text===answer)return;
 if(!(answer&&text.startsWith(answer))){shown=0;a.classList.toggle('long',false);a.scrollTop=0}
 answer=text;a.classList.toggle('long',text.length>150);a.classList.toggle('mid',text.length>60&&text.length<=150);hud.classList.toggle('said',!!text);
 $('typed').textContent=text.slice(0,shown);$('rest').textContent=text.slice(shown);$('sr').textContent=text}
function type(dt){if(shown>=answer.length){$('ans').classList.remove('typing');return}
 shown=calm?answer.length:Math.min(answer.length,shown+Math.max(1,Math.round(dt*Math.max(45,(answer.length-shown)*1.6))));
 $('typed').textContent=answer.slice(0,shown);$('rest').textContent=answer.slice(shown);$('ans').classList.toggle('typing',shown<answer.length);
 const a=$('ans');if(a.classList.contains('long')&&shown<answer.length){const k=$('rest').offsetTop-a.clientHeight*.75;if(k>a.scrollTop)a.scrollTop=k}}

// ---- the job's steps ----
function steps(f){const busyNow=f.state==='acting'||f.state==='thinking'||f.state==='waiting',running=f.steps.some(s=>s.state==='running')&&busyNow;
 const show=f.steps.length>0&&(busyNow||running);
 if(fresh('steps',f.steps.map(s=>[s.text,s.state]))){const list=$('doing');const old=list.children.length;
  list.replaceChildren(...f.steps.slice(-5).map((s,i)=>{const li=el('li',null,i>=old?'new':'');li.dataset.s=s.state;li.append(el('i'),el('span',s.text));return li}))}
 panel('task',show,6000);
 if(f.state!=='acting')$('shot').hidden=true;else if(clockNow()-shotAt>1200){shotAt=clockNow();api().screen().then(src=>{if(state==='acting'&&src){$('shot').src=src;$('shot').hidden=false}})}}
let shotAt=0;

// ---- research: where it is and what it has read ----
const STAGE=[['waiting',.02],['planning',.1],['searching',.28],['reading',.5],['looking',.66],['writing',.84],['saving',.95]];
function research(r){const live=!!r&&(r.status==='running'||r.status==='waiting');
 if(r&&fresh('research',r)){$('topic').textContent=r.topic;const done=r.status==='done';
  $('rstep').textContent=done?'Report ready':r.status==='running'||r.status==='waiting'?r.step:'Stopped';
  $('rbar').style.setProperty('--w',(done?1:(STAGE.find(s=>(r.step||'').startsWith(s[0]))||[0,.4])[1])*100+'%');
  const src=r.sources||[];$('count').textContent=src.length?src.length+(src.length===1?' source':' sources'):'';
  // only new ones are added and old ones removed: moving a line would make it blink
  const list=$('sources'),want=src.slice(-6),keys=want.map(x=>x.site+' '+x.title);
  for(const li of[...list.children])if(!keys.includes(li.dataset.k))li.remove();
  const have=new Set([...list.children].map(n=>n.dataset.k));
  want.forEach((x,i)=>{if(have.has(keys[i]))return;const li=el('li');li.dataset.k=keys[i];li.append(el('span',x.title),el('small',x.site));list.append(li)})}
 panel('research',live,12000)}

// ---- news watches: shown when the list changes ----
function news(rows){if(!rows.length){changed.news='';return gone('news')}if(fresh('news',rows.map(r=>r.url))){$('headlines').replaceChildren(...rows.slice(0,3).map(r=>{const li=el('li'),b=el('button',r.title);
   b.onclick=()=>api().open_news&&api().open_news(r.url);li.append(b,el('small',r.topic+' · '+r.source+(r.sites>1?' and '+(r.sites-1)+' more':'')));return li}));
   until.news=clockNow()+45000}
 panel('news',($('news').matches(':hover,:focus-within')||/\bnews\b/i.test(feed_.heard||'')&&state!=='idle'),8000)}

// ---- reminders and quiet time ----
const left=s=>{s=Math.max(0,Math.round(s));const h=Math.floor(s/3600),m=Math.floor(s%3600/60),x=String(s%60).padStart(2,'0');return h?h+':'+String(m).padStart(2,'0')+':'+x:m+':'+x};
const atClock=t=>new Date(t*1000).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'});
let reminderAt={};
function reminders(rows){if(!rows.length){changed.reminders='';return gone('remind')}const now=clockNow()/1000,asked=/\b(timer|remind|reminder|alarm)/i.test(feed_.heard||'')&&state!=='idle';
 let soon=false;if(fresh('reminders',rows.map(r=>[r.label,r.ends]))){until.remind=clockNow()+12000}
 const list=$('due');while(list.children.length>Math.min(4,rows.length))list.lastChild.remove();
 rows.slice(0,4).forEach((r,i)=>{let li=list.children[i];if(!li){li=el('li');li.append(el('span'),el('b'));list.append(li)}
  const rest=r.ends-now;if(rest<600)soon=true;li.children[0].textContent=r.label||(r.at?'Reminder':'Timer');li.children[1].textContent=r.at&&rest>3600?atClock(r.ends):left(rest);li.classList.toggle('warm',rest<60)});
 panel('remind',soon||asked,4000)}
function quietly(why){if(!why){changed.quiet='';return gone('quiet')}$('why').textContent=why[0].toUpperCase()+why.slice(1);
 if(fresh('quiet',why))until.quiet=clockNow()+15000;
 panel('quiet',state!=='idle',5000)}

// ---- the PC: live arcs ----
const GAUGES=[['cpu','CPU','%',v=>v.cpu,100,90],['gpu','GPU','%',v=>(v.gpu||{}).load,100,97],['ram','RAM','GB',v=>v.ram_used,v=>v.ram_total,v=>v.ram_total*.9],
 ['ct','CPU °C','°',v=>v.cpu_temp,100,85],['gt','GPU °C','°',v=>(v.gpu||{}).temp,100,82],['fan','Fan','rpm',v=>v.fans&&v.fans.length?v.fans[0][1]:(v.gpu||{}).fan,v=>v.fans&&v.fans.length?3000:100,1e9]];
const svg=(tag,at)=>{const n=document.createElementNS(SVG,tag);for(const k in at)n.setAttribute(k,at[k]);return n};
const ARC='M 14.1 49.9 A 30 30 0 1 1 56.5 49.9';  // 270 degrees
for(const[id,label]of GAUGES){const d=el('div',null,'g'),s=svg('svg',{viewBox:'0 0 70 62','aria-hidden':'true'});d.id='g-'+id;
 s.append(svg('path',{d:ARC,class:'track',pathLength:100}),svg('path',{d:ARC,class:'val',pathLength:100}));d.append(s,el('b','-'),el('span',label));$('gauges').append(d)}
function gauges(v){let hot=false;for(const[id,,unit,get,max,warn]of GAUGES){const d=$('g-'+id),n=get(v),top=typeof max==='function'?max(v):max,limit=typeof warn==='function'?warn(v):warn;
  const none=n==null||!isFinite(n),over=!none&&n>=limit;hot=hot||over;
  d.querySelector('.val').style.strokeDashoffset=none?100:100-Math.min(100,n/top*100);d.classList.toggle('warm',over);d.classList.toggle('off',none);
  const isFanPct=id==='fan'&&!(v.fans&&v.fans.length);d.querySelector('b').textContent=none?'-':id==='ram'?n.toFixed(1):Math.round(n)+(unit==='%'||isFanPct?'%':unit==='°'?'°':'')}
 const net=v.net;$('down').textContent=net?net[0].toFixed(1):'-';$('up').textContent=net?net[1].toFixed(1):'-';return hot}
const PC=/\b(pc|computer|processor|cpu|gpu|graphics|ram|memory|fans?|temperatures?|temps?|network|internet speed|system (stats|status))\b/i,WORLD=/\b(earth|globe|world|planet|satellites?|hololab|hollow lab|holo lab)\b/i;
let hotSince=0;
function system(f){const hot=LIVE.ram_total?gauges(LIVE):false;if(!hot)hotSince=0;else if(!hotSince)hotSince=clockNow();
 const sustained=hotSince&&clockNow()-hotSince>6000,talking=f.state!=='idle';
 panel('sys',!!(f.earth||sustained||talking&&PC.test(f.heard)),f.earth?0:15000);
 const globe_=!!(f.earth||talking&&WORLD.test(f.heard));if(panel('globe',globe_,f.earth?0:15000))buildEarth()}

function camera(cam){const w=cam.watching,showCam=cam.on||!!w||!!cam.installing||!!cam.error;$('cam').classList.toggle('watching',!!w&&!w.paused);panel('cam',showCam);$('view').hidden=!cam.picture;if(cam.picture)$('view').src=cam.picture;
 $('gest').textContent=cam.installing||cam.error||(w&&(w.paused?'Watching paused: '+w.paused:'● Jarvis is watching'))||(cam.gesture?'Last hand sign: '+cam.gesture:'Camera on')}

function paint(f){feed_=f;calm=still||!!f.calm;paused=!!f.paused;hud.classList.toggle('calm',calm);hud.classList.toggle('paused',paused);
 show_state(f.state);$('who').textContent=f.name;
 if($('heard').textContent!==f.heard)$('heard').textContent=f.heard;
 setAnswer(f.answer||'');steps(f);research(f.research);news(f.news||[]);reminders(f.reminders||[]);quietly(f.quiet||'');system(f);camera(f.camera);
 if(!reactor)hud.dataset.s=state}

// ---------- the Earth (HoloLab Earth Watch's globe picture, drawn here without React) ----------
let earth=null;
function buildEarth(){if(earth||!window.THREE)return;try{
 const R=new THREE.WebGLRenderer({canvas:$('earth'),antialias:true,alpha:true,powerPreference:'low-power'}),sc=new THREE.Scene(),cam=new THREE.PerspectiveCamera(30,1,.1,10);cam.position.z=4.5;
 R.setPixelRatio(Math.min(devicePixelRatio,1.5));
 const map=new THREE.TextureLoader().load('/*EARTH*/',()=>earth&&earth.draw(0)),ball=new THREE.Mesh(new THREE.SphereGeometry(1,48,32),new THREE.MeshBasicMaterial({map,color:0x7fc8ff}));
 const air=new THREE.Mesh(new THREE.SphereGeometry(1.07,48,32),new THREE.MeshBasicMaterial({color:0x5fe0ff,transparent:true,opacity:.16,side:THREE.BackSide}));
 const wire=new THREE.LineSegments(new THREE.WireframeGeometry(new THREE.SphereGeometry(1.012,24,16)),new THREE.LineBasicMaterial({color:0x5fe0ff,transparent:true,opacity:.09}));
 const ring=(r,o)=>new THREE.Line(new THREE.BufferGeometry().setFromPoints(Array.from({length:97},(_,i)=>new THREE.Vector3(Math.cos(i/96*6.2832)*r,0,Math.sin(i/96*6.2832)*r))),new THREE.LineBasicMaterial({color:0x5fe0ff,transparent:true,opacity:o}));
 const tilt=new THREE.Group();tilt.rotation.z=.4;ball.add(wire);tilt.add(ball);const orbits=[ring(1.28,.45),ring(1.4,.22)];orbits[0].rotation.set(.5,0,.25);orbits[1].rotation.set(-.32,0,-.5);
 const sats=orbits.map((o,i)=>{const m=new THREE.Mesh(new THREE.SphereGeometry(.028,8,8),new THREE.MeshBasicMaterial({color:0xffffff}));o.add(m);return m});
 sc.add(tilt,air,...orbits);ball.rotation.y=-2;let t=0,size=0;
 earth={draw(dt){const w=$('earth').clientWidth;if(!w)return;if(w!==size){size=w;R.setSize(w,w,false)}t+=dt;ball.rotation.y+=dt*(calm?.02:.07);
  sats.forEach((m,i)=>{const r=i?1.4:1.28,a=t*(i?-.5:.7)+i*2;m.position.set(Math.cos(a)*r,0,Math.sin(a)*r)});R.render(sc,cam)}};earth.draw(0);
}catch(e){console.error(e)}}
const globe=()=>api().set_earth(!feed_.earth);
const cameraButton=()=>api().camera(!(feed_.camera&&feed_.camera.on)).then(t=>{if(t)setAnswer(t)});
const card$=t=>{$('pb').prepend(el('p',t,'d'))};

// ---------- the loop: 60 pictures a second while something happens, 30 when idle or calm, none when hidden or during a game ----------
let drawn=0,pausedDrawn=false;
const inAir=()=>$('app').classList.contains('air');
function frame(dt){
 type(dt);par.x+=(aim.x-par.x)*Math.min(1,dt*4);par.y+=(aim.y-par.y)*Math.min(1,dt*4);
 const box=$('core').getBoundingClientRect(),base=hud.getBoundingClientRect();
 if(reactor&&!reactor.lost())reactor.draw(dt,{state,calm,level:state==='speaking'?voice.voice:state==='listening'?voice.mic:0,
  x:box.left-base.left+box.width/2,y:box.top-base.top+box.height/2,r:box.height/2/(hud.classList.contains('said')?1.2:1.1),px:par.x,py:par.y});
 hud.style.setProperty('--px',calm?0:par.x.toFixed(3));hud.style.setProperty('--py',calm?0:par.y.toFixed(3));
 if(earth&&$('globe').classList.contains('on'))earth.draw(dt)}
function loop(t){requestAnimationFrame(loop);
 if(document.hidden||inAir())return;
 if(paused||LIVE.game){if(!pausedDrawn){pausedDrawn=true;shown=answer.length;frame(0);$('typed').textContent=answer;$('rest').textContent=''}return}
 pausedDrawn=false;const gap=calm||state==='idle'?32:15;if(t-drawn<gap)return;const d=Math.min(.1,(t-drawn)/1000);drawn=t;frame(d)}
if(!window.HUDTEST)requestAnimationFrame(loop);
async function feed(){if(window.HUDTEST)return;if(!document.hidden&&!inAir()){try{paint(await api().hud())}catch(e){console.error(e)}}setTimeout(feed,paused?1000:state==='idle'?250:120)}
// how loud you and he are, 25 times a second, only while one of you can be talking
async function levels(){if(window.HUDTEST)return;const talking=(state==='speaking'||state==='listening')&&!paused&&!document.hidden&&!inAir();
 if(talking){try{voice=await api().levels()}catch(e){console.error(e)}}else voice={mic:0,voice:0};setTimeout(levels,talking?40:200)}
levels();

// the recording (tools/hud_video.py) drives the picture itself, frame by frame
if(window.HUDTEST)window.HUD={paint,frame,hear:v=>{voice=v},clock:f=>{clockNow=f}};
// ---------- typed questions ----------
$('ask').onsubmit=async e=>{e.preventDefault();const q=$('q').value.trim();if(!q||busy)return;busy=true;$('q').value='';$('q').blur();show_state('thinking');
 if(!await api().ask(q)){busy=false;return}
 let job;for(;;){await wait(150);job=await api().poll();if(job.state==='done')break;const asking=job.state==='asking';$('yn').style.display=asking?'flex':'none';$('question').textContent=asking?job.question:''}
 busy=false;$('yn').style.display='none';ctl.pop=1;api().boot().then(x=>parts(x.parts));loadLine()};
$('yes').onclick=()=>api().confirm(true);$('no').onclick=()=>api().confirm(false);
