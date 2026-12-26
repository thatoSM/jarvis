// ---------- the reactor: one full-screen WebGL picture (backdrop, rings, voice spectrum, particles) ----------
function makeReactor(canvas){
 const gl=canvas.getContext('webgl',{antialias:false,alpha:false,powerPreference:'low-power',preserveDrawingBuffer:false});
 if(!gl)return null;
 const shader=(type,src)=>{const s=gl.createShader(type);gl.shaderSource(s,src);gl.compileShader(s);if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw new Error(gl.getShaderInfoLog(s));return s};
 const program=(v,f)=>{const p=gl.createProgram();gl.attachShader(p,shader(35633,v));gl.attachShader(p,shader(35632,f));gl.linkProgram(p);if(!gl.getProgramParameter(p,35714))throw new Error(gl.getProgramInfoLog(p));
  const u={},n=gl.getProgramParameter(p,35718);for(let i=0;i<n;i++){const name=gl.getActiveUniform(p,i).name;u[name]=gl.getUniformLocation(p,name)}return{p,u}};
 // ---- backdrop and rings: everything is a distance from the core, so it stays sharp at any size
 const back=program('attribute vec2 p;void main(){gl_Position=vec4(p,0.,1.);}',`precision highp float;
uniform vec2 res,C,par;uniform float R,T,level,spin,step_,wave,calm,dpr,think,act,speak,listen,warn,dim;uniform vec3 col,col2;uniform sampler2D hist;
const float PI=3.14159265,TAU=6.2831853;
float line(float d,float w){return 1.-smoothstep(w*.5,w*.5+1.3*dpr,abs(d));}
float glow(float d,float w){return w/(abs(d)+w);}
float arc(float a,float n,float part,float turn){float x=fract((a+turn)/TAU*n);return smoothstep(0.,.02,x)*(1.-smoothstep(part-.02,part,x));}
float h(vec2 p){return fract(sin(dot(p,vec2(12.9898,78.233)))*43758.5453);}
void main(){
 vec2 f=vec2(gl_FragCoord.x,res.y-gl_FragCoord.y),uv=f/res;
 // backdrop: deep blue, a faint grid that moves a little with the pointer, a floor running away below the core
 vec3 o=mix(vec3(.012,.030,.052),vec3(.004,.009,.018),smoothstep(0.,.95,length((f-C)/res.y)));
 vec2 g=(f+par*14.*dpr)/(46.*dpr);vec2 gg=abs(fract(g-.5)-.5)*46.*dpr;
 float fade=1.-smoothstep(.1,.85,length((f-C)/res.y));
 o+=col2*(1.-smoothstep(0.,1.2*dpr,min(gg.x,gg.y)))*.055*fade;
 vec2 dots=fract(g/4.)-.5;o+=col*(1.-smoothstep(.006,.016,length(dots)))*.20*fade;
 float hz=res.y*.70,y=f.y-hz;
 if(y>0.){float z=res.y*.12/(y+1.),x=(f.x-C.x-par.x*30.*dpr)/res.y*z*9.;
  float lx=1.-smoothstep(0.,.03+z*.05,abs(fract(x)-.5)-.0),lz=1.-smoothstep(0.,.05+z*.08,abs(fract(z*7.-T*.12*(1.-calm))-.5));
  o+=col2*(pow(max(0.,1.-abs(fract(x)-.5)*2.),26.)+pow(max(0.,1.-abs(fract(z*6.-T*.1*(1.-calm))-.5)*2.),18.))*.13*smoothstep(0.,res.y*.22,y)*(1.-smoothstep(.2,.9,abs(f.x-C.x)/res.x*1.6));}
 // the core
 vec2 d=f-C-par*5.*dpr;float r=length(d)/R,a=atan(d.y,d.x),px=1./R;
 float breathe=(1.-calm*.6)*sin(T*1.25)*.5+.5;
 float amp=level*(speak+listen);
 float core=.155+.020*breathe+.085*amp;
 vec3 e=vec3(0.);
 e+=col*glow(max(r-core,0.),.045+.05*amp)*.55*(1.-smoothstep(.5,1.35,r));
 e+=vec3(.82,.97,1.)*(1.-smoothstep(core*.45,core*1.05,r))*(.75+.25*breathe);
 e+=col*(1.-smoothstep(core,core+3.*px*dpr,r))*.55;
 e+=col*line((r-core*1.34)*R,1.4*dpr)*.8;
 // ten coils, as on the arc reactor
 float coil=arc(a,10.,.72,spin*.35)*smoothstep(.285,.295,r)*(1.-smoothstep(.405,.415,r));
 float wind=.65+.35*step(.5,fract(r*R/(5.*dpr)));
 e+=col*coil*wind*(.30+.30*breathe*.4+.9*amp+think*.25*(.5+.5*sin(a*1.+T*7.))+act*.3*step(.66,fract((a/TAU)*10.+step_*.1)));
 e+=col*line((r-.27)*R,1.*dpr)*.55+col*line((r-.43)*R,1.*dpr)*.55;
 // segmented ring: turns smoothly, or in clicks while he works
 float turn=mix(-spin*.6,-floor(step_)*.1963,act);
 e+=col*line((r-.515)*R,9.*dpr)*arc(a,3.,.80,turn)*.16+col*line((r-.548)*R,1.6*dpr)*arc(a,3.,.80,turn)*.85;
 e+=col2*line((r-.485)*R,1.*dpr)*arc(a,24.,.45,-turn*.5)*.6;
 // the voice: 96 bars, loudness over the last moment, mirrored left and right
 float n=96.,cell=floor((a+PI)/TAU*n),mid=(cell+.5)/n*TAU-PI;
 float back_=abs(abs(mid)-PI*.5)/PI; // newest at the bottom, running up both sides
 float v=texture2D(hist,vec2(back_*.92+.004,.5)).r*(speak+listen);
 v*=.75+.5*h(vec2(cell,floor(T*12.)));
 float top=.60+.012+.20*v;
 float bar=step(.22,fract((a+PI)/TAU*n))*step(fract((a+PI)/TAU*n),.78)*smoothstep(.595,.60,r)*(1.-smoothstep(top,top+px*2.,r));
 e+=mix(col2,col,clamp((r-.6)*6.,0.,1.))*bar*(.35+1.0*v);
 // fine ticks and the outer brackets
 e+=col*arc(a,180.,.18,spin*.08)*smoothstep(.835,.84,r)*(1.-smoothstep(.862,.867,r))*.30;
 e+=col*arc(a,36.,.06,spin*.08)*smoothstep(.835,.84,r)*(1.-smoothstep(.885,.89,r))*.55;
 e+=col*line((r-.93)*R,1.*dpr)*.16;
 e+=col*line((r-.975)*R,2.4*dpr)*arc(a,2.,.17,spin*.22+.5)*.9;
 e+=col2*line((r-1.02)*R,1.2*dpr)*arc(a,4.,.30,-spin*.14)*.5;
 // thinking: three comets chasing each other, two one way and one the other
 if(think>.01){for(int i=0;i<3;i++){float k=float(i),dir=i==1?-1.:1.,rr=.70+k*.075;
   float head=fract((a*dir-T*(2.6+k*.9)+k*2.1)/TAU);float tail=pow(head,5.);
   e+=col*(line((r-rr)*R,2.*dpr)*tail*1.3+glow((r-rr)*R,1.4*dpr)*pow(head,14.)*.5)*think;}}
 // acting: eight beams fire outward, one after another
 if(act>.01){float s=floor((a+PI)/TAU*8.),aa=(s+.5)/8.*TAU-PI;float side=abs(sin(a-aa))*r*R;
   float go=fract(step_*.16+s*.375);float p=.46+go*.72;
   e+=col*(1.-smoothstep(0.,3.*dpr,side))*smoothstep(p-.16,p,r)*(1.-smoothstep(p,p+.012,r))*(1.-go)*1.6*act;}
 // speaking: rings leave the core; listening: they come in
 float wv=max(speak,listen*.6);
 if(wv>.01){for(int i=0;i<3;i++){float p=fract(wave+float(i)/3.);float rr=.20+p*.95;
   e+=col*line((r-rr)*R,1.3*dpr)*sin(p*PI)*(.10+.45*level)*wv;}}
 // waiting for a yes, or a problem: a slow warm double pulse
 if(warn>.01){float beat=pow(max(0.,sin(T*3.)),8.)+.6*pow(max(0.,sin(T*3.-.55)),8.);
   e+=col*glow((r-1.08)*R,2.5*dpr)*(.25+beat)*.8*warn*(1.-smoothstep(1.1,1.3,r));}
 o+=e*(1.-dim*.55);
 // scan lines, a slow sweep, a little grain, dark corners
 o*=.93+.07*step(1.,mod(floor(f.y/dpr),3.));
 float sweep=fract(T*.055)*1.3-.15;o+=col*.028*(1.-calm)*exp(-pow((uv.y-sweep)*26.,2.));
 o+=(h(f+fract(T))-.5)*.012;
 o*=1.-.45*smoothstep(.55,1.25,length((uv-.5)*vec2(1.25,1.)));
 gl_FragColor=vec4(o,1.);}`);
 // ---- particles: a shell of dust on three tilted orbits, pushed by the voice
 const dust=program(`precision highp float;attribute vec4 s;
uniform vec2 res,C,par;uniform float R,level,flow,orbit,think,act,speak,listen,T,dpr,calm;varying float a_;
void main(){
 float amp=level*(speak+listen),k=s.z;
 float r=.56+pow(s.y,1.6)*.78;
 r=mix(r,.30+fract(s.y-flow*.22)*.95,think);                                   // thinking: spirals inward
 float ang=s.x*6.2831853+orbit*(.35+.9*(1.-s.y))*(mod(k,3.)<1.?-1.:1.);
 ang+=think*(1.25-r)*3.2;
 if(act>.0){float spoke=(floor(s.x*8.)+.5)/8.*6.2831853-3.14159265+(s.w-.5)*.09;  // acting: streams out along eight lanes
   ang=mix(ang,spoke,act);r=mix(r,.46+fract(s.y+flow*.55)*.9,act);}
 r*=1.+amp*(.10+.34*s.w)+.015*sin(T*1.25+s.w*6.28)*(1.-calm);
 vec3 p=vec3(cos(ang)*r,sin(ang)*r,(s.w-.5)*.22);
 float tilt=mod(k,3.)<1.?1.08:(mod(k,3.)<2.?-.35:.25),yaw=mod(k,3.)<1.?.25:(mod(k,3.)<2.?.95:-.7);
 tilt*=1.-act;yaw*=1.-act;
 p=vec3(p.x,p.y*cos(tilt)-p.z*sin(tilt),p.y*sin(tilt)+p.z*cos(tilt));
 p=vec3(p.x*cos(yaw)+p.z*sin(yaw),p.y,-p.x*sin(yaw)+p.z*cos(yaw));
 float persp=1./(1.-p.z*.28);
 vec2 at=C+p.xy*R*persp+par*(p.z*34.+6.)*dpr;
 gl_Position=vec4(at.x/res.x*2.-1.,1.-at.y/res.y*2.,0.,1.);
 gl_PointSize=(1.3+2.6*s.w*s.w+amp*2.6)*persp*dpr;
 a_=(.16+.55*s.w+amp*.6)*(.55+.45*persp*(p.z*.5+.5))*smoothstep(.2,.5,r)*(1.-smoothstep(1.15,1.38,r));}`,
 `precision mediump float;uniform vec3 col;uniform float dim;varying float a_;
void main(){float d=length(gl_PointCoord-.5);gl_FragColor=vec4(col,a_*(1.-smoothstep(.15,.5,d))*(1.-dim*.6));}`);
 const quad=gl.createBuffer();gl.bindBuffer(34962,quad);gl.bufferData(34962,new Float32Array([-1,-1,3,-1,-1,3]),35044);
 const N=2200,seeds=new Float32Array(N*4);let seed=7;const rnd=()=>(seed=(seed*16807)%2147483647)/2147483647;
 for(let i=0;i<N;i++)seeds.set([rnd(),rnd(),i%3+.5,rnd()],i*4);
 const cloud=gl.createBuffer();gl.bindBuffer(34962,cloud);gl.bufferData(34962,seeds,35044);
 const HN=64,history=new Uint8Array(HN),tex=gl.createTexture();gl.bindTexture(3553,tex);gl.pixelStorei(3317,1);
 gl.texImage2D(3553,0,6409,HN,1,0,6409,5121,history);for(const[k,v]of[[10241,9729],[10240,9729],[10242,33071],[10243,33071]])gl.texParameteri(3553,k,v);
 const pa=gl.getAttribLocation(back.p,'p'),sa=gl.getAttribLocation(dust.p,'s');
 let T=0,spin=0,step_=0,wave=0,flow=0,orbit=0,level=0,since=0;
 const MODES={think:0,act:0,speak:0,listen:0,warn:0,dim:0},GOAL={idle:{},listening:{listen:1},thinking:{think:1},acting:{act:1},speaking:{speak:1},waiting:{warn:1},problem:{warn:1},reconnecting:{dim:1}};
 const SPIN={idle:.11,listening:.3,thinking:1.7,acting:.6,speaking:.42,waiting:.05,problem:.05,reconnecting:-.45};
 let rate=.11;const color=[.37,.88,1];
 return{lost:()=>gl.isContextLost(),
  // o: state, level 0-1, x/y/r of the core in CSS pixels, parallax -1..1, calm
  draw(dt,o){
   const dpr=Math.min(devicePixelRatio||1,1.5),w=Math.round(canvas.clientWidth*dpr),h=Math.round(canvas.clientHeight*dpr);if(!w||!h)return;
   if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
   const calm=o.calm?1:0,slow=calm?.25:1,e=1-Math.exp(-dt*5);
   for(const k in MODES)MODES[k]+=(((GOAL[o.state]||{})[k]||0)-MODES[k])*e;
   rate+=((SPIN[o.state]??.11)-rate)*e;
   // the voice level: fast up, slower down, and remembered for the bars
   const target=o.level||0;level+=(target-level)*(1-Math.exp(-dt*(target>level?28:9)));
   since+=dt;while(since>1/48){since-=1/48;history.copyWithin(1,0,HN-1);history[0]=Math.round(Math.min(1,level)*255)}
   T+=dt;spin+=dt*rate*slow;step_+=dt*7*slow;wave+=dt*(MODES.listen>.5?-.42:.55)*slow;flow+=dt*slow;orbit+=dt*(.10+rate*.5+level*.8)*slow;
   const warm=o.state==='waiting'||o.state==='problem',goal=warm?[1,.71,.33]:[.37,.88,1];for(let i=0;i<3;i++)color[i]+=(goal[i]-color[i])*e;
   gl.viewport(0,0,w,h);
   const common=(u)=>{gl.uniform2f(u.res,w,h);gl.uniform2f(u.C,o.x*dpr,o.y*dpr);gl.uniform2f(u.par,o.px*(1-calm),o.py*(1-calm));gl.uniform1f(u.R,o.r*dpr);gl.uniform1f(u.T,T);gl.uniform1f(u.level,level*(calm?.6:1));
    gl.uniform1f(u.think,MODES.think);gl.uniform1f(u.act,MODES.act);gl.uniform1f(u.speak,MODES.speak);gl.uniform1f(u.listen,MODES.listen);gl.uniform1f(u.dpr,dpr);gl.uniform1f(u.calm,calm);gl.uniform1f(u.dim,MODES.dim);gl.uniform3fv(u.col,color)};
   gl.disable(3042);gl.useProgram(back.p);common(back.u);gl.uniform1f(back.u.spin,spin);gl.uniform1f(back.u.step_,step_);gl.uniform1f(back.u.wave,wave);gl.uniform1f(back.u.warn,MODES.warn);gl.uniform3f(back.u.col2,.23,.48,1);
   gl.activeTexture(33984);gl.bindTexture(3553,tex);gl.texSubImage2D(3553,0,0,0,HN,1,6409,5121,history);gl.uniform1i(back.u.hist,0);
   gl.bindBuffer(34962,quad);gl.enableVertexAttribArray(pa);gl.vertexAttribPointer(pa,2,5126,false,0,0);gl.drawArrays(4,0,3);gl.disableVertexAttribArray(pa);
   gl.enable(3042);gl.blendFunc(770,1);gl.useProgram(dust.p);common(dust.u);gl.uniform1f(dust.u.flow,flow);gl.uniform1f(dust.u.orbit,orbit);
   gl.bindBuffer(34962,cloud);gl.enableVertexAttribArray(sa);gl.vertexAttribPointer(sa,4,5126,false,0,0);gl.drawArrays(0,0,calm?N>>2:N);gl.disableVertexAttribArray(sa);
  }}}
