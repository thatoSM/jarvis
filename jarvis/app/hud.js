// ---------- the HUD: a reactor core whose motion is his state, your words, his answer ----------
const wait=t=>new Promise(r=>setTimeout(r,t));let busy=false;
// speed: rings; flow: particles (+ out, - in); wave: rings leaving (+) or arriving (-); tick: the ring steps like a clock
const CORE_STATE={idle:{speed:.12,flow:0,wave:0,tick:0,glow:.45},listening:{speed:.3,flow:-.5,wave:-.55,tick:0,glow:.8},thinking:{speed:2.2,flow:0,wave:0,tick:0,glow:.85},
 acting:{speed:.6,flow:.7,wave:0,tick:1,glow:1},speaking:{speed:.45,flow:.2,wave:.9,tick:0,glow:1},reconnecting:{speed:-.5,flow:0,wave:0,tick:1,glow:.3},
 waiting:{speed:.06,flow:0,wave:.35,tick:0,glow:1},problem:{speed:.06,flow:0,wave:.3,tick:0,glow:.9}};
const SAID={idle:'Ready',listening:'Listening',thinking:'Thinking',acting:'Working on your PC',speaking:'Speaking',reconnecting:'Reconnecting',waiting:'Waiting for your yes',problem:'Something went wrong'};
const rc=$('rc'),rx2=rc.getContext('2d'),dots=Array.from({length:90},(_,i)=>({a:i*2.39996,r:(i*.618)%1}));
let state='idle',ease={speed:.12,flow:0,wave:0,tick:0,glow:.45},turn=0,flow=0,wave=0,drawn=0;
function core(dt){const w=rc.clientWidth;if(!w)return;const d=Math.min(devicePixelRatio||1,1.5);if(rc.width!==Math.round(w*d))rc.width=rc.height=Math.round(w*d);
 const goal=CORE_STATE[state]||CORE_STATE.idle,e=still?1:1-Math.exp(-dt*6);for(const k in ease)ease[k]+=(goal[k]-ease[k])*e;
 if(!still){turn+=dt*ease.speed;flow+=dt*ease.flow;wave+=dt*ease.wave}
 const x=rx2,R=rc.width/2,c=getComputedStyle($('hud')).getPropertyValue('--c').trim()||'#8fe3ee',breath=still?0:Math.sin(performance.now()/1300)*.03;
 x.clearRect(0,0,2*R,2*R);x.save();x.translate(R,R);x.strokeStyle=x.fillStyle=c;
 const g=x.createRadialGradient(0,0,0,0,0,R*(.42+breath));g.addColorStop(0,'#fff');g.addColorStop(.18,c);g.addColorStop(1,'transparent');
 x.globalAlpha=.35+.6*ease.glow;x.fillStyle=g;x.beginPath();x.arc(0,0,R*(.42+breath),0,7);x.fill();x.fillStyle=c;
 const ring=(r,n,part,spin,width,alpha)=>{x.lineWidth=width*d;x.globalAlpha=alpha;for(let i=0;i<n;i++){const a=spin+i/n*6.2832;x.beginPath();x.arc(0,0,R*r,a,a+6.2832/n*part);x.stroke()}};
 const step=ease.tick>.5?Math.floor(turn*9)*.1745:turn;
 ring(.34,3,.72,turn*1.6,2,.9);ring(.5,1,1,0,1,.25);ring(.56,10,.55,-step*.8,7,.2+.5*ease.glow);ring(.68,36,.3,step*.5,3,.45);ring(.78,2,.3,turn*2.4,1.5,.8*Math.min(1,Math.abs(ease.speed)));ring(.86,120,.2,-turn*.2,5,.18);
 if(Math.abs(ease.wave)>.02)for(let i=0;i<3;i++){const p=(((wave+i/3)%1)+1)%1;x.lineWidth=1.5*d;x.globalAlpha=Math.sin(p*3.1416)*.6;x.beginPath();x.arc(0,0,R*(.42+p*.56),0,7);x.stroke()}
 if(Math.abs(ease.flow)>.02)for(const p of dots){const q=(((p.r+flow*.6)%1)+1)%1,r=R*(.2+q*.76);x.globalAlpha=Math.sin(q*3.1416)*.8;x.fillRect(Math.cos(p.a)*r,Math.sin(p.a)*r,2*d,2*d)}
 x.restore()}
function show_state(s){if(!CORE_STATE[s])s='idle';if(s===state)return;state=s;$('hud').dataset.s=s;rc.setAttribute('aria-label',SAID[s]);core(1)}
let lastAnswer=null,shotAt=0,statsAt=0;
function paint(f){show_state(f.state);$('who').textContent=f.name;
 $('heard').textContent=f.heard;
 if(f.answer!==lastAnswer){const a=$('ans'),fresh=!lastAnswer||!f.answer.startsWith(lastAnswer.slice(0,20));lastAnswer=f.answer;a.textContent=f.answer;a.classList.toggle('long',f.answer.length>160);if(fresh&&!still){a.classList.add('new');void a.offsetWidth;a.classList.remove('new')}}
 const working=f.state==='acting';$('doing').replaceChildren(...(working||f.state==='thinking'?f.steps.slice(-3):[]).map(s=>{const li=el('li',s.text);li.dataset.s=s.state;return li}));
 if(!working)$('shot').hidden=true;else if(Date.now()-shotAt>1200){shotAt=Date.now();api().screen().then(src=>{if(state==='acting'&&src){$('shot').src=src;$('shot').hidden=false}})}
 const cam=f.camera,showCam=cam.on||!!cam.installing||!!cam.error;$('cam').hidden=!showCam;$('view').hidden=!cam.picture;if(cam.picture)$('view').src=cam.picture;
 $('gest').textContent=cam.installing||cam.error||(cam.gesture?'Last hand sign: '+cam.gesture:'Camera on');
 news(f.news||[]);
 if(f.earth!==!$('globe').hidden){$('globe').hidden=$('stats').hidden=!f.earth;if(f.earth)buildEarth()}
 if(f.earth&&Date.now()-statsAt>2000){statsAt=Date.now();api().live().then(stats)}}
let newsShown='';
function news(rows){const key=JSON.stringify(rows);if(key===newsShown)return;newsShown=key;$('news').hidden=!rows.length;
 $('news').querySelector('ul').replaceChildren(...rows.map(r=>{const li=el('li'),b=el('button',r.title);b.onclick=()=>api().open_news(r.url);
  li.append(b,el('small',r.topic+' · '+r.source+(r.sites>1?' and '+(r.sites-1)+' more':'')+' · '+new Date(r.when*1000).toLocaleDateString(undefined,{day:'numeric',month:'short'})));return li}))}
function stats(v){LIVE=v;const pct=n=>n==null?'-':Math.round(n)+'%',deg=n=>n==null?'-':Math.round(n)+' °C',g=v.gpu||{};
 $('stats').replaceChildren(...[['CPU',pct(v.cpu)+(v.cpu_temp==null?'':'  '+deg(v.cpu_temp))],['GPU',pct(g.load)+'  '+deg(g.temp)],['RAM',v.ram_used.toFixed(1)+' / '+v.ram_total.toFixed(0)+' GB'],
  ['Down',v.net?v.net[0].toFixed(1)+' MB/s':'-'],['Up',v.net?v.net[1].toFixed(1)+' MB/s':'-']].flatMap(r=>[el('dt',r[0]),el('dd',r[1])]))}
// ---------- the Earth (HoloLab Earth Watch's globe picture, drawn here without React) ----------
let earth=null;
function buildEarth(){if(earth||!window.THREE)return;try{
 const R=new THREE.WebGLRenderer({canvas:$('earth'),antialias:true,alpha:true,powerPreference:'low-power'}),sc=new THREE.Scene(),cam=new THREE.PerspectiveCamera(30,1,.1,10);cam.position.z=4.1;
 R.setPixelRatio(Math.min(devicePixelRatio,1.5));
 const map=new THREE.TextureLoader().load('/*EARTH*/',()=>earth&&earth.draw(0)),ball=new THREE.Mesh(new THREE.SphereGeometry(1,48,32),new THREE.MeshBasicMaterial({map}));
 const air=new THREE.Mesh(new THREE.SphereGeometry(1.06,48,32),new THREE.MeshBasicMaterial({color:0x4cc9f0,transparent:true,opacity:.14,side:THREE.BackSide}));
 const tilt=new THREE.Group();tilt.rotation.z=.4;tilt.add(ball);sc.add(tilt,air);ball.rotation.y=-2;
 earth={draw(dt){const w=$('earth').clientWidth;if(!w)return;R.setSize(w,w,false);ball.rotation.y+=dt*.06;R.render(sc,cam)}};earth.draw(0);
}catch(e){console.error(e)}}
const globe=()=>api().set_earth($('globe').hidden);
const cameraButton=()=>api().camera($('cam').hidden).then(t=>{if(t)$('ans').textContent=t});
const card$=t=>{$('pb').prepend(el('p',t,'d'))};
// ---------- the loops: 30 pictures a second at most, fewer when nothing moves, none when hidden or during a game ----------
if(!still){const spin=t=>{requestAnimationFrame(spin);const gap=state==='idle'?66:33;if(document.hidden||LIVE.game||$('app').classList.contains('air')||t-drawn<gap)return;const d=Math.min(.1,(t-drawn)/1000);drawn=t;core(d);if(earth&&!$('globe').hidden)earth.draw(d)};requestAnimationFrame(spin)}
core(1);addEventListener('resize',()=>core(0));
async function feed(){if(!document.hidden&&!$('app').classList.contains('air')){try{paint(await api().hud())}catch(e){console.error(e)}}setTimeout(feed,state==='idle'?250:120)}
// ---------- typed questions ----------
$('ask').onsubmit=async e=>{e.preventDefault();const q=$('q').value.trim();if(!q||busy)return;busy=true;$('q').value='';$('q').blur();show_state('thinking');
 if(!await api().ask(q)){busy=false;return}
 let job;for(;;){await wait(150);job=await api().poll();if(job.state==='done')break;const asking=job.state==='asking';$('yn').style.display=asking?'flex':'none';$('question').textContent=asking?job.question:''}
 busy=false;$('yn').style.display='none';ctl.pop=1;api().boot().then(x=>parts(x.parts));loadLine()};
$('yes').onclick=()=>api().confirm(true);$('no').onclick=()=>api().confirm(false);
