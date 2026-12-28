cbuffer Frame:register(b0) {float t,power,theme,meteor;float2 size,invSize;};
Texture2D artwork:register(t0);
SamplerState samp:register(s0);
float4 VS(uint i:SV_VertexID):SV_Position {return float4(i==2?3:-1,i==1?3:-1,0,1);}
#define PI 3.14159265
#define TAU 6.2831853
float3 art(float2 p){return artwork.SampleLevel(samp,p,0).rgb;}
float h(float2 p){float3 a=frac(p.xyx*.1031);a+=dot(a,a.yzx+33.33);return frac((a.x+a.y)*a.z);}
float n(float2 p){float2 i=floor(p),f=frac(p);f=f*f*(3-2*f);return lerp(lerp(h(i),h(i+float2(1,0)),f.x),lerp(h(i+float2(0,1)),h(i+1),f.x),f.y);}
float fb(float2 p){float a=.52,b=0;[unroll]for(int i=0;i<5;++i){b+=a*n(p);a*=.5;p=mul(float2x2(1.64,1.22,-1.22,1.64),p)+24.7;}return b;}
float2 rot(float2 p,float a){return float2(p.x*cos(a)-p.y*sin(a),p.y*cos(a)+p.x*sin(a));}
float sq(float a){return a*a;}
float g(float a){return exp2(-a*a);}
float3 flash(float2 p,float3 c,float r){
 float d=length(p)/r;
 return c*(.35*exp(-d*1.6)+.9*exp(-d*7)+.42*g(p.y*36/r)*exp(-abs(p.x)*.3/r));
}
float stars(float2 p,float scale,float clock){
 p*=scale;
 float2 i=floor(p),q=frac(p)-float2(.18+.64*h(i),.18+.64*h(i+8));
 float r=h(i+99);
 return pow(r,13)*(.65+.35*sin(clock*2+30*r+6*h(i)))*g(length(q)*22);
}
float shoot(float2 p,float2 start,float2 vel,float dt){
 float2 v=normalize(vel),rel=p-start-vel*dt;
 float u=dot(rel,v),w=dot(rel,float2(v.y,-v.x));
 float trail=exp(min(0,u*13))*step(u,0);
 return (trail*(.86*g(w*1330)+.19*g(w*241))+1.7*g(length(rel)*330)+.48*g(length(rel)*63))*smoothstep(0,.19,dt)*(1-smoothstep(.86,1.36,dt));
}
float3 curtain(float2 q,float T){
 float3 sum=0;
 [loop]for(int k=0;k<23;k++){
  float z=(k+.5)/23.;
  float a=q.x*(3+z*4)+.47*T+z*2.2;
  float fold=sin(a+.77*sin(a*1.81-1.05*T)+.33*sin(14*z+T*.68));
  float edge=.19+.19*z+.078*fold+.054*sin(a*.84+T*.55)+.016*sin(a*2.7-1.12*T);
  float d=edge-q.y;
  float rays=.19+.81*n(float2(88*q.x+21*z+fold*3-3*T,9*z+.8*T));
  float intensity=(.23+.77*sq(.5+.5*sin(2.6*a-1.9*T+z*14)))*rays;
  float v=(g(d*88)*.43+exp(-max(d,0)*13)*smoothstep(-.014,.008,d))*intensity;
  sum+=v*lerp(float3(.13,1,.55),float3(.55,.22,1),saturate(d*7+z*.47-.1));
 }
 return sum*.215;
}
float3 north(float2 uv,float2 p,float3 base){
 float3 c=base;
 float sky=smoothstep(.018,.17,base.g-base.r)*smoothstep(.02,.18,base.b-base.r);
 float y=uv.y;
 if(y<.58){
  float rim=.25+.26*(1-abs(p.x));
  float cover=(1-smoothstep(rim-.08,rim,y))*max(sky,.17);
  float energy=sin(t*1.22-uv.x*9+sin(y*18-t)*1.4)*.27+.81;
  c*=lerp(1,energy,cover);
  float3 glow=curtain(float2(p.x,y),t);
  c+=glow*cover*(1-c*.88);
  c+=stars(p,38,t)*float3(.8,.93,1)*.87*(1-smoothstep(.14,.38,y));
  c+=float3(.72,.91,1)*(shoot(p,float2(.82,-.45),float2(-.66,.23),t-1.15)+
   shoot(p,float2(.44,-.53),float2(-.53,.29),t-4.35)+.55*shoot(p,float2(.65,-.55),float2(-.44,.19),t-4.68)+
   shoot(p,float2(-.6,-.51),float2(.51,.15),t-6.76));
 }else{
  float depth=saturate((y-.594)*2.44);
  float2 xz=float2(p.x,1.)/(.13+depth);
  float waves=fb(xz*float2(4,37)+float2(-t*.85,t*3.9))-.48;
  float wave2=n(xz*float2(16,145)+float2(t,t*8));
  float mask=smoothstep(.593,.61,y)*smoothstep(.045,.19,base.g)*smoothstep(.03,.14,base.g-base.r);
  float3 reflection=curtain(float2(p.x+waves*.055,1.19-y*1.13+waves*.13),t);
  float shimmer=saturate(.55+waves*2+.32*wave2);
  c+=mask*(reflection*.33*shimmer+float3(.18,.83,.75)*pow(shimmer,12)*.17);
  c*=1+mask*(waves*.78+.19*sin(t*1.6-p.x*5+waves*4));
 }
 c+=flash((uv-float2(.939,.564))*float2(1.78,1),float3(1,.39,.095),.035)*(.75+.23*sin(t*2));
 return c;
}
float3 orbit(float2 p){
 float2 q=p-float2(.12,1.02-.055*(t-6));
 float r=length(q);
 float2 dir=normalize(q);
 float edge=r-.99;
 float3 sky=float3(.004,.013,.041)+float3(.1,.16,.31)*fb(p*3+4)*.4;
 sky+=stars(p,31,t*.12)+.63*stars(p,68,t*.17);
 float2 sunpos=float2(-.24,-.924);
 float3 sunlight=float3(1,.65,.28);
 float d=length(q-sunpos);
 float light=pow(saturate(dot(dir,normalize(sunpos))),11);
 float3 col=sky+float3(.12,.48,1.)*exp(-max(edge,0)*31)*(.16+.61*light);
 if(edge<0){
  float3 normal=float3(q/.99,sqrt(saturate(1-dot(q,q)/sq(.99))));
  float2 st=float2(atan2(normal.x,normal.z),asin(normal.y))+.026*t;
  float cloud=fb(st*float2(10,18)+fb(st*9)*2.4);
  float city=pow(n(st*700),9)*smoothstep(.54,.68,fb(st*33));
  col=(float3(.025,.099,.22)+float3(.57,.63,.72)*smoothstep(.47,.76,cloud))*(.12+light*exp(edge*8));
  col+=float3(1,.49,.16)*city*.7;
 }
 col+=float3(.15,.58,1)*exp(-abs(edge)*83)*(.62+light);
 col+=sunlight*exp(-abs(edge)*188)*light;
 float2 pointOnRim=normalize(sunpos)*(.971+.051*smoothstep(6.25,8.3,t));
 col+=flash(q-pointOnRim,sunlight,.21)*1.71*smoothstep(6.24,7.47,t);
 return col;
}
float3 flight(float2 p,float3 base){
 float d=max(length(p),.0001),a=atan2(p.y,p.x);
 float accel=smoothstep(.1,5.5,t);
 float dist=.3*t+.058*t*t+.015*t*t*t;
 float3 c=base*(1-.6*smoothstep(1,4.8,t));
 float3 tunnel=0;
 [unroll]for(int i=0;i<3;i++){
  float z=(.45+i*.22)/(d+.035);
  float w=a+z*.22+t*.21+i*2.;
  float2 v=float2(cos(w),sin(w));
  float f=fb(v*float2(10,14)+float2(1,.55)*(z+dist)*1.34);
  float strand=n(v*180+f*7+z*2+dist*1.8);
  float b=pow(saturate((f-.22)*1.6),3)*(.48+.9*strand);
  tunnel+=lerp(float3(.1,.35,1),float3(1,.49,.11),smoothstep(-.3,.64,sin(w*2+f*2.4)))*b;
 }
 c+=tunnel*smoothstep(.015,.26,d)*(.2+accel*1.2);
 [unroll]for(int k=0;k<5;k++){
  float rate=55+k*37;
  float sector=frac((a/TAU+.5)+t*.011+k*.315)*rate;
  float id=floor(sector),seed=h(float2(id,k));
  float z=frac(seed+dist*(.074+.015*k));
  float radius=.04/(1.039-z);
  float along=d-radius;
  float width=(.00041+.00082*d);
  float perpendicular=(frac(sector)-.5)*d*TAU/rate;
  float tail=.004+accel*radius*.45;
  float streak=g(perpendicular/width)*exp(min(0,along/tail)*3)*smoothstep(-.003,.001,-along);
  c+=lerp(float3(.24,.66,1),float3(1,.79,.48),seed)*streak*2.1*smoothstep(.045,.23,d);
 }
 float pulse=smoothstep(4.7,6.22,t);
 c+=flash(p,float3(.52,.81,1),.04+.38*pulse)*(.85+pulse);
 float reveal=(1-smoothstep(-.05,.13,d-1.28*smoothstep(5.37,6.92,t)))*smoothstep(5.32,5.78,t);
 if(t>5.32)c=lerp(c,orbit(p),reveal);
 c+=float3(.54,.8,1)*g((t-6.18)*4)*.5+float3(.34,.7,1)*g((d-1.28*smoothstep(5.37,6.92,t))*19)*g((t-6.15)*1.8);
 return c;
}
float rain(float2 p,float k){
 float2 u=p*float2(46+21*k,5.7+k*2.3);
 u.x+=p.y*6.1+.12*t;
 float x=floor(u.x);
 u.y-=t*(3.3+k*1.46)*(1+.35*h(float2(x,k)));
 float2 id=floor(u);
 float2 xy=frac(u)-float2(h(id)*.84+.08,.5);
 return g(xy.x*(19+3*k))*g(xy.y*8.6)*step(.32,h(id+5));
}
float hull(float2 q,float2 halfsize,float r){float2 b=abs(q)-halfsize;return length(max(b,0))+min(0,max(b.x,b.y))-r;}
float3 traffic(float3 col,float2 p,float2 from,float2 to,float start,float dur,float reach,float3 hue){
 float a=(t-start)/dur;if(a<0||a>1)return col;
 float z=lerp(1.,.115,a),u=a*.115/z;
 float2 at=lerp(from,to,u);
 float scale=reach/z;
 float2 q=rot(p-at,-atan2(to.y-from.y,to.x-from.x))/scale;
 if(to.x<from.x)q.y=-q.y;
 q.y-=.018*sin(t*9);
 float haze=smoothstep(0,.15,a);
 float shell=hull(float2(q.x+q.y*.22,q.y),float2(.79,.073),.056);
 float cabin=hull(float2(q.x+q.y*.65,q.y+.115),float2(.38,.054),.076);
 float shape=min(shell,cabin);
 float3 paint=lerp(float3(.012,.019,.051),float3(.19,.22,.32),smoothstep(.025,-.14,q.y));
 paint+=hue*(.51*g((shape+.026)*95)+.36*g((q.y-.03)*64));
 paint+=float3(.03,.77,1.)*step(abs(q.x),.45)*step(-.19,q.y)*step(q.y,-.095)*step(.14,frac(q.x*5));
 float aa=.001/scale;
 float3 car=lerp(col,paint,1-smoothstep(-aa,aa,shape));
 float2 beam=q-float2(.68,-.016);
 car+=hue*exp(-abs(beam.y)*12/(1+max(beam.x,0)))*exp(-abs(beam.x)*.47)*.5*step(0,beam.x);
 car+=flash(beam,hue,.38)*1.7+flash(q+float2(.76,0),float3(1,.03,.16),.24);
 car+=float3(1,.06,.18)*g(q.y*23)*exp(min(0,q.x+.75)*.58)*step(q.x,-.76)*.72;
 return lerp(col,car,haze);
}
// A patrol craft descends from the far towers and crosses the rooftop.
float3 patrol(float3 c,float2 p) {
 float phase=(t-1.15)/6.8;
 if(phase<0||phase>1)return c;
 float z=1.0-.94*phase, approach=.06*phase/z;
 float2 center=float2(.305-2.5*approach,-.156+.32*approach+.018*sin(t*2));
 float sc=.028/z;
 float2 q=rot(p-center,.12+.085*sin(t*2.4))/sc;
 float2 r=q;r.y+=.025*sin(t*6);
 float body=hull(r*float2(1,1.2),float2(.47,.063),.126);
 float cockpit=hull(float2(r.x-.5*r.y+.026,r.y+.135),float2(.24,.043),.085);
 float fin=hull(float2(abs(r.x)-.64-.48*r.y,r.y+.045),float2(.17,.034),.042);
 float2 jet=float2(abs(r.x)-.69,r.y-.018);
 float motor=hull(jet,float2(.085,.121),.078);
 float edge=min(min(body,fin),min(motor,cockpit));
 float aa=.0011/sc;
 float3 metal=lerp(float3(.018,.03,.075),float3(.21,.24,.37),saturate(.37-r.y*3));
 metal+=float3(.99,.14,.41)*g((edge+.028)*54)*saturate(1+r.x)*.74;
 metal*=.78+.18*smoothstep(.24,.4,frac(abs(r.x)*10));
 metal=lerp(metal,float3(.04,.29,.38)+float3(.19,.54,.66)*g((r.y+.189)*44),smoothstep(0,.018,-cockpit)*step(.08,abs(r.x)));
 float3 cyan=float3(.12,.85,1);
 float3 gold=float3(1,.48,.105);
 float2 lamp=float2(abs(q.x)-.37,q.y-.035);
 float3 m=lerp(c,metal,1-smoothstep(-aa,aa,edge));
 float2 beam=q-float2(-.17,.16);
 beam.x+=beam.y*(.62+.49*sin(t*1.82));
 float mist=step(0,beam.y)*g(beam.x/(.065+.26*abs(beam.y)))*exp(-abs(beam.y)*.96);
 m+=mist*float3(.26,.61,.96)*(.58+.39*n(p*23-t));
 m+=flash(beam,cyan,.24)+flash(jet-float2(0,.15),cyan,.16)*1.37+flash(lamp,gold,.22);
 m+=flash(float2(q.x,q.y+.26),float3(1,.03,.07),.22)*pow(saturate(sin(t*7)),7);
 return lerp(c,m,smoothstep(0,.13,phase));
}
float3 city(float2 uv,float2 p,float3 base){
 float3 c=base;
 float pink=saturate((c.r-c.g)*2.3),cyan=saturate((c.g-c.r)*2);
 float linewave=sin(uv.y*13+uv.x*7-t*3.8);
 float flick=.45+.27*sin(t*3)+.15*sin(t*5+.8);
 c*=1+pink*(.27*linewave+.18*sin(t*1.8))-cyan*.23*cos(uv.y*18-t*4.5);
 float2 sign=(uv-float2(.554,.189))*float2(1.778,1);
 c+=float3(.96,.012,.28)*g((length(sign)-.087)*103)*flick*.54;
 c+=flash(sign,float3(1,.04,.39),.245)*flick*.46;
 float storm=g((t-2.41)*9)+g((t-2.64)*17)*.45+g((t-6.7)*6)*.54;
 c+=storm*float3(.24,.37,.51)*(1-smoothstep(.12,.72,uv.y))*(.38+.62*fb(p*6));
 float2 xy=uv-float2(.47,.405);
 float beam=xy.x-xy.y*(.58+1.46*sin(t*1.17));
 c+=float3(.17,.63,.95)*g(beam/(.008+abs(xy.y)*.21))*smoothstep(0,.09,-xy.y)*.24;
 c+=float3(.38,.58,.74)*smoothstep(.64,.71,uv.y)*cyan*(.38+.5*n(float2(uv.x*96,uv.y*468+t*7)))*.42;
 c=traffic(c,p,float2(-.27,-.115),float2(-1.35,-.39),-.3,4.08,.018,float3(.24,.88,1));
 c=traffic(c,p,float2(.061,-.2),float2(1.37,-.4),.75,5.92,.014,float3(1,.46,.11));
 c=traffic(c,p,float2(-.06,-.015),float2(-1.52,.26),2.5,5.9,.023,float3(.24,.94,1));
 float rail=uv.y-(.475+.29*pow(saturate(1-uv.x/.38),1.5));
 float fx=smoothstep(.375,.31,uv.x)*smoothstep(.045,.1,uv.x)*g((uv.x-.35+frac(t*.35)*.34)*12);
 c+=float3(1,.085,.32)*g(rail*186)*fx*.84;
 c=patrol(c,p);
 [unroll]for(int i=0;i<3;i++)c+=float3(.58,.8,1)*rain(p,i)*(.31-.06*i);
 if(uv.x>.53 && uv.y>.69){
  float2 q=(uv-float2(.53,.69))*float2(33,97);
  float2 id=floor(q);float age=frac(t*1.36+h(id));
  float r=length(frac(q)-.5);
  c+=lerp(float3(.2,.76,1),float3(1,.18,.49),h(id+7))*.35*g((r-age*.48)*38)*sq(1-age)*smoothstep(.695,.78,uv.y)*smoothstep(.53,.64,uv.x);
 }
 return c;
}
float4 PS(float4 pos:SV_Position):SV_Target {
 float2 uv=pos.xy*invSize,p=(uv-.5)*float2(1.777778,1);
 float3 base=art(uv),col;
 [branch]if(theme<.5)col=north(uv,p,base);else if(theme<1.5)col=flight(p,base);else col=city(uv,p,base);
 col*=1-.25*smoothstep(.3,1.14,length(p));
 col*=smoothstep(0,.56,t)*(1-smoothstep(8.39,9,t));
 return float4(saturate(col),1);
}
