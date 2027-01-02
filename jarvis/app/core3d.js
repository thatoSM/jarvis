// ---------- the 3D core: a glass ball held in three machined rings, the voice as threads of light inside ----------
// Same shape as makeReactor in core.js: lost() and draw(dt, m, {calm,x,y,r,px,py}). motion.js says how it moves.
const CORE3D={threads:20,points:180,dist:12,
 // outer, middle, inner: radius, width, height of the cross-section
 rings:[{r:1.92,w:.15,h:.26,color:0x4a4e54,rough:.24},{r:1.60,w:.11,h:.20,color:0xd2d2d0,rough:.17},{r:1.31,w:.08,h:.14,color:0xb08352,rough:.22}],
 tilt:[1.20,0,.13],middle:-.86,inner:.95,
 slow:{active:1/20,idle:1.8,seconds:3,warmup:2,gap:.5}};

// a ring's cross-section, turned into a ring: smooth around, a hard edge between faces (bevels 18%, groove 16% of the height)
function ringGeometry(R,w,h,segments=180){
 const b=.18*Math.min(w,h),g=.16*h,d=g*.6,x=w/2,y=h/2;
 // (out from the ring's middle line, along the ring's axis), once around; the groove is on the outside face
 const p=[[-x+b,-y],[x-b,-y],[x,-y+b],[x,-g/2-d*.5],[x-d,-g/2],[x-d,g/2],[x,g/2+d*.5],[x,y-b],[x-b,y],[-x+b,y],[-x,y-b],[-x,-y+b]];
 const pos=[],nor=[],ix=[];
 for(let e=0;e<p.length;e++){const a=p[e],c=p[(e+1)%p.length],l=Math.hypot(c[0]-a[0],c[1]-a[1]),nr=(c[1]-a[1])/l,nz=-(c[0]-a[0])/l,base=pos.length/3;
  for(let i=0;i<=segments;i++){const t=i/segments*Math.PI*2,cs=Math.cos(t),sn=Math.sin(t);
   for(const q of[a,c]){pos.push((R+q[0])*cs,(R+q[0])*sn,q[1]);nor.push(nr*cs,nr*sn,nz)}}
  for(let i=0;i<segments;i++){const k=base+i*2;ix.push(k,k+2,k+1,k+1,k+2,k+3)}}
 const geo=new THREE.BufferGeometry();geo.setAttribute('position',new THREE.Float32BufferAttribute(pos,3));geo.setAttribute('normal',new THREE.Float32BufferAttribute(nor,3));geo.setIndex(ix);return geo}

// the studio he is photographed in: five soft boxes. The same directions and colours light the glass
const STUDIO=[ // direction, width, height, colour, strength
 [[-.60,.75,.45],3.0,1.1,0xffe9cf,15],[[1,.20,.35],.35,5,0xe6eeff,13],[[-1,.0,.30],.28,5,0xe0eaff,9],[[.1,-.9,.5],3.2,.22,0xffffff,3],[[.5,.25,-1],1.3,1.0,0xff8f45,11],[[.35,.9,-.35],2.4,.3,0xffffff,9]];

function studioMap(renderer){
 const room=new THREE.Scene();
 // WHY a dark ball and not room.background: r128 reads a near-black background back as bright lilac, and all the metal went flat
 room.add(new THREE.Mesh(new THREE.SphereGeometry(20,16,12),new THREE.MeshBasicMaterial({color:0x08090b,side:THREE.BackSide})));
 const n=32,data=new Uint8Array(n*n*4);  // soft edges
 for(let y=0;y<n;y++)for(let x=0;x<n;x++){const e=v=>{const t=Math.min(1,(1-Math.abs(v/(n-1)*2-1))/.35);return t*t*(3-2*t)},a=Math.round(255*e(x)*e(y));data.set([a,a,a,255],(y*n+x)*4)}
 const soft=new THREE.DataTexture(data,n,n,THREE.RGBAFormat);soft.magFilter=soft.minFilter=THREE.LinearFilter;soft.needsUpdate=true;
 for(const[dir,w,h,color,power]of STUDIO){const box=new THREE.Mesh(new THREE.PlaneGeometry(w,h),new THREE.MeshBasicMaterial({color:new THREE.Color(color).multiplyScalar(power),map:soft,side:THREE.DoubleSide}));
  box.position.set(...dir).normalize().multiplyScalar(6);box.lookAt(0,0,0);room.add(box)}
 const maker=new THREE.PMREMGenerator(renderer),target=maker.fromScene(room,.012);maker.dispose();
 room.traverse(o=>{if(o.isMesh){o.geometry.dispose();o.material.dispose()}});soft.dispose();
 return target}

function makeCore3d(canvas){
 const R=new THREE.WebGLRenderer({canvas,antialias:true,alpha:false,powerPreference:'low-power'});
 R.outputEncoding=THREE.sRGBEncoding;R.toneMapping=THREE.ACESFilmicToneMapping;R.setClearColor(0x08090a,1);
 R.shadowMap.enabled=true;R.shadowMap.type=THREE.PCFSoftShadowMap;
 const env=studioMap(R),scene=new THREE.Scene(),cam=new THREE.PerspectiveCamera(40,1,.1,60);cam.position.z=CORE3D.dist;scene.environment=env.texture;
 const root=new THREE.Group();scene.add(root);

 const metal=(color,rough)=>new THREE.MeshPhysicalMaterial({color,metalness:1,roughness:rough,clearcoat:.5,clearcoatRoughness:.12,envMapIntensity:1.75});
 const brass=metal(0xb98a57,.3),dark=metal(0x22262b,.34);
 const mesh=(geo,mat,parent)=>{const o=new THREE.Mesh(geo,mat);o.castShadow=o.receiveShadow=true;parent.add(o);return o};
 // each ring: a pivot that tips it, and inside it a wheel that turns about its own axis
 const pivots=[],wheels=[];let parent=root;
 CORE3D.rings.forEach((s,i)=>{const pivot=new THREE.Group(),wheel=new THREE.Group();parent.add(pivot);pivot.add(wheel);parent=pivot;pivots.push(pivot);wheels.push(wheel);
  mesh(ringGeometry(s.r,s.w,s.h),metal(s.color,s.rough),wheel);
  // two small pins with brass caps: where this ring is held
  for(const side of[-1,1]){const pin=new THREE.Group();pin.rotation.z=(i===1?-Math.PI/2:0)+(side<0?Math.PI:0);pivot.add(pin);
   const len=i===0?.16:CORE3D.rings[i-1].r-s.r-(CORE3D.rings[i-1].w+s.w)/2+.04,from=s.r+s.w/2-.02;
   // cylinders stand along y; the pin points out from the ring
   mesh(new THREE.CylinderGeometry(.028,.028,len,16),dark,pin).position.y=from+len/2;
   mesh(new THREE.CylinderGeometry(.052,.052,.04,20),brass,pin).position.y=from+(i===0?len:.03)}});
 pivots[0].rotation.set(...CORE3D.tilt);
 // 240 engraved ticks on the face of the outer ring, every tenth one longer
 const o=CORE3D.rings[0],ticks=new THREE.InstancedMesh(new THREE.BoxGeometry(1,.006,.004),new THREE.MeshStandardMaterial({color:0x9aa1a8,metalness:.9,roughness:.45}),240),at=new THREE.Object3D();
 for(let i=0;i<240;i++){const a=i/240*Math.PI*2,long=i%10?.035:.075,rr=o.r+o.w*.28-long/2;at.position.set(Math.cos(a)*rr,Math.sin(a)*rr,o.h/2+.002);at.rotation.z=a;at.scale.set(long,1,1);at.updateMatrix();ticks.setMatrixAt(i,at.matrix)}
 wheels[0].add(ticks);
 // one soft light running round the outer ring, for a success; the same light, still and dim, points at the window he works on
 const runner=(color)=>{const m=new THREE.Mesh(new THREE.TorusGeometry(o.r,.045,8,64,1.1),new THREE.ShaderMaterial({uniforms:{c:{value:new THREE.Color(color)},a:{value:0}},transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
   vertexShader:'varying float f;void main(){f=uv.x;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
   fragmentShader:'uniform vec3 c;uniform float a;varying float f;void main(){gl_FragColor=vec4(c,a*sin(f*3.14159));}'}));m.position.z=o.h/2+.012;m.visible=false;return m};
 const ran=runner(0xeaf8ff),toward_=runner(0x9fd2ff);pivots[0].add(ran,toward_);

 // ---- the glass: clear in the middle, the studio shows toward the edge, a thin bright rim
 const boxes=STUDIO.map(([d,w,h,color,power])=>{const v=new THREE.Vector3(...d).normalize(),c=new THREE.Color(color).multiplyScalar(power);
  const f=v=>v.toFixed(4);return `s+=vec3(${f(c.r)},${f(c.g)},${f(c.b)})*smoothstep(${f(1-w*h/90-.05)},1.,dot(d,vec3(${f(v.x)},${f(v.y)},${f(v.z)})));`}).join('');
 const glassU={warm:{value:0},bright:{value:1}};
 const glass=new THREE.Mesh(new THREE.SphereGeometry(1.02,72,48),new THREE.ShaderMaterial({uniforms:glassU,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
  vertexShader:'varying vec3 n,v,w;void main(){vec4 p=modelMatrix*vec4(position,1.);n=normalize(mat3(modelMatrix)*normal);v=cameraPosition-p.xyz;w=p.xyz;gl_Position=projectionMatrix*viewMatrix*p;}',
  fragmentShader:`uniform float warm,bright;varying vec3 n,v,w;
void main(){vec3 N=normalize(n),V=normalize(v),d=reflect(-V,N);float e=1.-max(dot(N,V),0.);vec3 s=vec3(.012);${boxes}
 vec3 c=s*(.030+.34*pow(e,2.2))+vec3(.55,.66,.80)*(pow(e,5.)*.55+pow(e,1.6)*.035);
 gl_FragColor=vec4(c*mix(vec3(1.),vec3(1.25,.95,.65),warm)*bright,1.);}`}));
 root.add(glass);

 // ---- the voice: closed threads around a small bright heart, moved on the graphics card
 const T_=CORE3D.threads,P=CORE3D.points,n=T_*P*2,a=new Float32Array(n),phase=new Float32Array(n),warmth=new Float32Array(n),e1=new Float32Array(n*3),e2=new Float32Array(n*3);
 let seed=11,k=0;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
 for(let t=0;t<T_;t++){const u=new THREE.Vector3(rnd()-.5,rnd()-.5,rnd()-.5).normalize(),v=new THREE.Vector3(rnd()-.5,rnd()-.5,rnd()-.5).cross(u).normalize(),p=rnd()*Math.PI*2;
  for(let i=0;i<P;i++)for(const d of[0,1]){a[k]=(i+d)/P*Math.PI*2;phase[k]=p;warmth[k]=t%9===8?1:0;u.toArray(e1,k*3);v.toArray(e2,k*3);k++}}
 const tg=new THREE.BufferGeometry();
 for(const[name,data,size]of[['position',e1,3],['e2',e2,3],['a',a,1],['ph',phase,1],['warmth',warmth,1]])tg.setAttribute(name,new THREE.BufferAttribute(data,size));
 const threadU={v:{value:.1},drift:{value:0},amber:{value:0},bright:{value:1},cold:{value:new THREE.Color()}};
 const threads=new THREE.LineSegments(tg,new THREE.ShaderMaterial({uniforms:threadU,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
  vertexShader:`attribute vec3 e2;attribute float a,ph,warmth;uniform float v,drift,amber,bright;uniform vec3 cold;varying vec4 o;
void main(){float p=ph+drift,r=.40+.10*sin(3.*a+2.1*p)*v+.13*sin(5.*a-1.3*p)*v+.05*sin(9.*a+p)*v;
 vec3 at=(position*cos(a)+e2*sin(a))*r;vec4 mv=modelViewMatrix*vec4(at,1.);
 vec3 c=mix(cold,vec3(1.,.66,.34),max(warmth,amber));
 o=vec4(c,(.62+.38*v)*bright*(.65+.35*smoothstep(-.4,.4,at.z)));gl_Position=projectionMatrix*mv;}`,
  fragmentShader:'varying vec4 o;void main(){gl_FragColor=o;}'}));
 threads.frustumCulled=false;root.add(threads);
 const heart=new THREE.Mesh(new THREE.SphereGeometry(.07,24,16),new THREE.MeshBasicMaterial({color:0xeaf6ff,toneMapped:false}));root.add(heart);
 const haloU={c:{value:new THREE.Color(0x9fd2ff)},a:{value:.3}};  // very little glow: more of it looks fake
 const halo=new THREE.Mesh(new THREE.PlaneGeometry(1.5,1.5),new THREE.ShaderMaterial({uniforms:haloU,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
  vertexShader:'varying vec2 q;void main(){q=uv*2.-1.;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
  fragmentShader:'uniform vec3 c;uniform float a;varying vec2 q;void main(){float d=max(0.,1.-length(q));gl_FragColor=vec4(c,a*d*d*d);}'}));root.add(halo);

 // ---- lights: a warm spot with soft shadows, a cool point in the heart
 const WHITE=new THREE.Color(0xffd9ac),AMBER=new THREE.Color(0xff9a36),COOL=new THREE.Color(0x8fc4ff),BLUE=new THREE.Color(0xa8d4ff);
 const spot=new THREE.SpotLight(WHITE,1.1,0,.55,.7);spot.position.set(-4,6,7);spot.castShadow=true;spot.shadow.mapSize.set(1024,1024);spot.shadow.bias=-.0008;spot.shadow.radius=4;
 spot.shadow.camera.near=5;spot.shadow.camera.far=16;scene.add(spot);
 const inside=new THREE.PointLight(COOL,.9,4,2);root.add(inside);

 // ---- a floor, so that he stands somewhere: a soft pool of light with his shadow in it
 const poolU={warm:{value:0},b:{value:1}};
 const pool=new THREE.Mesh(new THREE.PlaneGeometry(13,13),new THREE.ShaderMaterial({uniforms:poolU,transparent:true,depthWrite:false,blending:THREE.AdditiveBlending,
  vertexShader:'varying vec2 q;void main(){q=uv*2.-1.;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
  fragmentShader:`uniform float warm,b;varying vec2 q;float n(vec2 p){return fract(sin(dot(p,vec2(12.99,78.23)))*43758.5);}
void main(){float d=length(q),l=exp(-d*d*9.)*(1.-smoothstep(.6,1.,d)),r=abs(d-.30),sh=exp(-d*d*60.)*.55+exp(-r*r*900.)*.42;
 vec3 c=mix(vec3(.30,.34,.40),vec3(.46,.30,.15),warm)*l*(1.-sh)*b*.20;
 gl_FragColor=vec4(max(vec3(0.),c+(n(gl_FragCoord.xy)-.5)*.008*smoothstep(0.,.08,l)),1.);}`}));
 pool.rotation.x=-1.36;pool.position.set(0,-2.55,-.4);scene.add(pool);

 let T=0,drift=0;
 return{lost:()=>R.getContext().isContextLost(),
  dispose(){env.dispose();scene.traverse(x=>{if(x.geometry)x.geometry.dispose();if(x.material)x.material.dispose()});R.dispose()},
  draw(dt,m,s){
   const W=canvas.clientWidth,H=canvas.clientHeight;
   // WHY no m.renderScale: drawn small at rest the edges were jagged, and a picture costs under a millisecond
   const dpr=Math.min((devicePixelRatio||1)*1.5,2,Math.sqrt(3.2e6/Math.max(1,W*H)));if(!W||!H||!Math.round(W*dpr))return;
   const size=R.getSize(new THREE.Vector2());if(size.x!==W||size.y!==H||R.getPixelRatio()!==dpr){R.setPixelRatio(dpr);R.setSize(W,H,false)}
   const calm=s.calm?1:0,go=m.move,W_=m.weight,level=Math.min(1,m.level)*(W_.speaking+W_.listening)*(calm?.6:1),breath=.5+m.breath*16;
   T+=go;drift+=go*(.25+level*2.2+W_.thinking*.5)*(calm?.3:1);
   // the camera sees one unit of the scene as r/1.95 pixels, and puts the core where the page wants it
   const ppu=s.r*m.scale/1.95;cam.fov=2*Math.atan(H/2/(ppu*CORE3D.dist))*180/Math.PI;cam.aspect=W/H;
   const cx=s.x+m.lean[0]+m.shake+m.glance[0],cy=s.y+m.lean[1]+m.glance[1];cam.setViewOffset(W,H,W/2-cx,H/2-cy,W,H);
   root.rotation.set(calm?0:s.py*.07,calm?0:s.px*.10,0);
   // acting: one turn of the rings for each real step. Thinking: the inner ring moves in uneven steps
   const step=m.stepAngle,rest=calm?0:Math.sin(T*.23)*.06;
   wheels[0].rotation.z=m.spin*.25+step;wheels[1].rotation.z=-m.spin*.35-step;wheels[2].rotation.z=m.spin*.5+step;
   pivots[1].rotation.set(CORE3D.middle+rest+step*.5,0,0);pivots[2].rotation.set(0,CORE3D.inner-rest+m.seg-step*.5,0);
   threads.rotation.set(T*.07,T*.11,0);
   const dim=1-.55*W_.reconnecting,v=Math.min(1,.10+.10*breath+level*.95);
   threadU.v.value=v;threadU.drift.value=drift;threadU.amber.value=m.amber;threadU.bright.value=m.bright*dim;threadU.cold.value.copy(BLUE).offsetHSL(m.hue/360,0,0);
   glassU.warm.value=m.amber;glassU.bright.value=m.bright*dim;
   spot.color.copy(WHITE).lerp(AMBER,m.amber);inside.color.copy(COOL).lerp(AMBER,m.amber);haloU.c.value.copy(inside.color);
   inside.intensity=(.7+.5*breath*.3+1.4*level)*dim;haloU.a.value=(.20+.06*breath+.20*level)*dim;halo.quaternion.copy(root.quaternion).invert();
   heart.scale.setScalar(1+.08*breath+.5*level);
   ran.visible=m.ring>=0;if(ran.visible){ran.rotation.z=1.57-m.ring*Math.PI*2;ran.material.uniforms.a.value=Math.sin(m.ring*Math.PI)}
   toward_.visible=!!m.arc;if(m.arc){toward_.rotation.z=Math.atan2(-m.arc[1],m.arc[0])-.45;toward_.material.uniforms.a.value=.45}
   poolU.warm.value=m.amber;poolU.b.value=(.85+.5*level)*dim*m.bright;
   R.toneMappingExposure=m.bright*dim;
   R.render(scene,cam);
   if(R.info.programs.some(p=>p.diagnostics&&!p.diagnostics.runnable))throw new Error('a shader did not start on this card');
  }}}

// ---------- the way back: the old core, if this one cannot start, breaks, or draws too slowly for 3 seconds ----------
{const makeOld=makeReactor;let old=false,built=null,builtOn=null;
 // one line in the log, sent when the app is ready to take it
 const tell=why=>{const api=window.pywebview&&window.pywebview.api;if(api&&api.core_fallback)Promise.resolve(api.core_fallback(why)).catch(()=>{});else if(tell.tries++<40)setTimeout(()=>tell(why),500)};tell.tries=0;
 makeReactor=function(canvas){
  if(built&&builtOn===canvas){built.dispose();built=null}
  let now=canvas,slow=0,last=null,shown=0,previous=null;
  // a canvas keeps the kind of drawing it was first given, so the old core needs a new one
  const fresh=()=>{const c=now.cloneNode(false);now.replaceWith(c);now=c;c.addEventListener('webglcontextlost',e=>e.preventDefault());return c};
  const back=why=>{if(old)return;old=true;console.warn('3D core off: '+why);tell(why);
   if(built){built.dispose();built=null}const c=fresh();try{previous=makeOld(c)}catch(e){console.error(e)}
   c.addEventListener('webglcontextrestored',()=>{previous=makeOld(c)});
   if(!previous)document.getElementById('hud').classList.add('flat')};
  if(window.HUD_CORE==='old')return makeOld(canvas);
  if(!old)try{built=makeCore3d(canvas);builtOn=canvas}catch(e){back('could not start: '+e.message)}
  else previous=makeOld(canvas);
  if(!built&&!previous)return null;
  canvas.addEventListener('webglcontextlost',()=>setTimeout(()=>{if(built&&built.lost())back('the graphics context was lost')},3000));
  document.addEventListener('visibilitychange',()=>{last=null;slow=0});
  return{lost:()=>old?!previous||previous.lost():!built||built.lost(),
   draw(dt,m,o){
    if(old){if(previous)previous.draw(dt,m,o);return}
    const S=CORE3D.slow,t=clockNow();
    if(last!==null){const gap=Math.min(S.gap,(t-last)/1000),limit=Math.max(S.active,S.idle/m.fps);shown+=gap;
     // slow time adds up, a good picture takes some of it away
     slow=shown<S.warmup?0:gap>limit?slow+gap:Math.max(0,slow-gap*2)}
    last=t;
    if(slow>=S.seconds){back('too slow for '+S.seconds+' seconds');if(previous)previous.draw(dt,m,o);return}
    try{built.draw(dt,m,o)}catch(e){back('stopped drawing: '+e.message);if(previous)previous.draw(dt,m,o)}
   }}}}
