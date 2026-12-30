"""RUC / slow cut 0.8. Run with proof, render or check as argument."""
import cut as c
from cut import *
from math import sqrt
out='../../万物皆有人-先圆后人-0.8降调版.mp4'
ff=imageio_ffmpeg.get_ffmpeg_exe() if 'imageio_ffmpeg' in globals() else c.ff.get_ffmpeg_exe()
def lin(x):return np.clip(x,0,1)
def drive(u):return .40*u+.60*smooth(u)
@lru_cache(maxsize=5)
def read(name):
 return cv.imread(name+('.png' if name.startswith('sim') else '.jpg'))
def lens(name,px,py,x,y,s,sy=None,angle=0):
 # Source landmarks use 836px or 536px review widths.
 sy=sy or s
 a=read(name)
 k=(836 if name.startswith('sim') else 536)/a.shape[1]
 a0=cos(angle);a1=sin(angle)
 M=np.float32([[a0*s,-a1*sy],[a1*s,a0*sy]])
 b=[x,y]-M@[px,py]
 T=np.column_stack((M*k,b))
 im=cv.warpAffine(a,T,(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REFLECT_101)
 return im,lambda p:np.float32(p)@M.T+b
def still(name,u,s1,s2,x=.5,y=.5):
 im=read(name);h,w=im.shape[:2]
 s=max(W/w,H/h)*(s1+(s2-s1)*drive(u))
 return cv.warpAffine(im,np.float32([[s,0,(W-w*s)*x],[0,s,(H-h*s)*y]]),(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
def tone(im,q=1.0,b=0.):
 gain=np.clip((1.016-.165*X**2-.112*Y**2+b)*q,0,1.25)
 g=cv.resize(np.uint8(200*gain),(W,H))
 cv.multiply(im,cv.cvtColor(g,cv.COLOR_GRAY2BGR),dst=im,scale=1/200)
 return im
def flare(a,xy,r,k):
 x,y=point(xy);l=max(x-r,0);m=min(W,x+r);u=max(0,y-r);v=min(y+r,H)
 if l>=m or u>=v:return
 yy,xx=np.ogrid[u-y:v-y,l-x:m-x]
 d=(xx**2+yy**2)/(r*r)
 w=np.exp(-5*d)+1.35*np.exp(-75*d)
 cv.add(a[u:v,l:m],np.uint8(np.clip(w[:,:,None]*np.array([74,141,216])*k,0,255)),dst=a[u:v,l:m])
def leaves(im,t):
 # Perspective projection of slowly tumbling ginkgo fans.
 for i,(u,v,w,g,j) in enumerate(dots[:67]):
  depth=1.5+w*6
  x=(u*2280+450*t/depth+60*sin(2*t+20*j))%2260-160
  y=(v*1650+690*t/depth+36*cos(3*t+8*j))%1510-180
  r=(36+26*g)/depth
  if x<-40 or y<-40 or x>W+40 or y>H+40:continue
  phi=2*t+6*u; theta=3*j+sin(t*3.6+i)
  m,n=cos(theta),sin(theta)
  p=[]
  for z in np.linspace(-1.27,1.27,14):
   ax=sin(z)*r*cos(phi);ay=cos(z)*r*(1-.13*(abs(z)<.15))
   p.append([x+ax*m-n*ay,y+n*ax+m*ay])
  fill=(int(15+20*w),int(139+89*j),int(218+37*g))
  cv.fillPoly(im,[np.int32([[x,y]]+p)],fill,cv.LINE_AA)
  cv.line(im,point((x,y)),point((x+n*r*.43,y-m*r*.43)),fill,1,cv.LINE_AA)
# Extract the university's actual circular inscription, leaving the middle blank.
D=820
Yg,Xg=np.indices((D,D),dtype=np.float32);Xg-=410;Yg-=410
dist=np.hypot(Xg,Yg)
phase=np.mod(np.arctan2(Xg,-Yg)/(2*pi),1)
ring=cv.warpAffine(255-v,np.float32([[S,0,410-461.5*S],[0,S,410-149.5*S]]),(D,D),flags=cv.INTER_CUBIC)
ring[dist<260]=0
ring[dist>405]=0
imprint=ring.astype('f')/255
def tint(region,m,color):
 alpha=m[:,:,None].astype('f')
 region[:]=np.uint8(region*(1-alpha)+np.float32(color)*alpha)
def seal_edge(a,t,strength=1.,ink=False,zoom=1.):
 k=lin((t-1.5)/6.)
 if k<=0:return
 fg=(31,29,43) if ink else (210,234,255)
 q=(.0 if t<6.5 else e(t,6.5,7.5))
 part=imprint*(.36*strength+.42*e(t,25.3,27.4))*q
 if q:
  if q<1:part*=lin((q-phase)*30)
  h=round(410*zoom)
  if h!=410:part=cv.resize(part,(2*h,2*h))
  tint(a[540-h:540+h,960-h:960+h],part,fg)
 arc=a.copy()
 theta=-90+360*k
 cv.ellipse(arc,C,(round(400*zoom),)*2,0,-90,theta,fg,5,cv.LINE_AA)
 cv.ellipse(arc,C,(round(381*zoom),)*2,0,-90,-90+max(0,(k-.06)/.94*360),fg,2,cv.LINE_AA)
 cv.addWeighted(a,1-.85*strength,arc,.85*strength,0,dst=a)
 if k<1:
  xy=np.array(C)+400*np.array([cos(theta*pi/180),sin(theta*pi/180)])
  spark(a,xy,t)
def line_mask(a,paths,progress,w,col,alpha,glint=True):
 m=np.zeros((H,W),np.uint8);tip=None
 for p,k in zip(paths,progress):
  if k<=0:continue
  j=max(2,round(lin(k)*len(p)))
  cv.polylines(m,[np.int32(p[:j]*16)],False,255,w,cv.LINE_AA,4)
  if k<1:tip=p[j-1]
 x,y,ww,hh=cv.boundingRect(m)
 if ww>0:
  sl=np.s_[y:y+hh,x:x+ww]
  tint(a[sl],m[sl]*(alpha/255.),col)
 if tip is not None and glint:flare(a,tip,89,.83)
 return m
def std(i):
 return [loc(z,i)+[x0,y0] for z in (torso[:49],hand,torso[40:])]
def parts(body,arm,num=48):
 return [body[:num],arm,body[num-3:]]
def tween(p,q,k):
 def resample(s,n):
  x=np.linspace(0,len(s)-1,n)
  return np.column_stack([np.interp(x,np.arange(len(s)),s[:,i]) for i in range(2)])
 return [resample(z,200)*(1-k)+resample(r,200)*k for z,r in zip(p,q)]
def cutmask(a,n,alpha=1.,dark=False):
 if n<=0 or alpha<=0:return
 m=trace([0,6.7,12.8,19.][n])[0]
 r=a[y0:y0+side,x0:x0+side]
 shadow=cv.GaussianBlur(m,(33,33),7)
 if not dark:
  cv.subtract(r,cv.cvtColor(np.uint8(shadow*.51*alpha),cv.COLOR_GRAY2BGR),dst=r)
 tint(r,m*(alpha/255.),(36,27,30) if dark else (222,246,255))
gold=(175,225,255)
ivory=(226,248,255)
def steps(t,x,y,z,w):
 return [drive(lin((t-u)/(v-u))) for u,v in [(x,y),(y,z),(z,w)]]
def opening(t):
 if t<1.5:
  a=still('n2_11',t/1.5,1.02,1.15,.57,.51)
  a=cv.convertScaleAbs(a,alpha=e(t,0,.65))
 elif t<3.5:
  u=(t-1.5)/2
  a,P=lens('sim0',413,220,960,540,2.50-.14*drive(u),angle=.055*(1-u))
  for b in (1.5,2.5,3.0):
   if t-b<0 or t-b>.45:continue
   tt=(t-b)/.45
   glow=a.copy()
   cv.circle(glow,point(P([344 if b!=2.5 else 495,199])),int(145*sqrt(tt)),(222,244,255),3,cv.LINE_AA)
   a=blend(a,glow,.31*(1-tt))
   flare(a,P([344 if b!=2.5 else 495,199]),210,.38*(1-tt)**2)
 elif t<5.5:
  u=drive((t-3.5)/2)
  a,P=lens('p4_04',207.5,88,960,540,13.22+.44*u,15.8+.22*u,-.1+.13*u)
 else:
  u=drive((t-5.5)/2)
  a,P=lens('sim4',413,221,960,540,2.48+.025*u)
  leaves(a,t)
  flare(a,P([508,103]),218,.26+.14*sin(3*t))
 tone(a)
 seal_edge(a,t)
 return a
def brush(t):
 # Camera motion registered to the tip of the actual brush.
 k=drive((t-7.5)/2)
 p=std(0)[0]
 tip=p[round(k*(len(p)-1))]
 a,P=lens('n6_09',225,205,*tip,8.05-.9*k)
 tone(a,.98)
 seal_edge(a,t,.74)
 line_mask(a,[p],[k],18,gold,.87)
 return a
def ink(t):
 u=drive((t-9.5)/4)
 a,P=lens('sim1',362,122,858,296,2.52-.10*u,2.48-.045*u)
 # Reveal the existing ink through travelling stroke mattes on the paper.
 bod=path([(362,122),(359,158),(365,167),(376,191),(384,210),(354,233),(352,258),(350,280),(355,303),(361,314)])
 arm=path([(362,157),(354,174),(336,187),(323,197)])
 p=parts(P(bod),P(arm),46)
 prog=steps(t,8.,9.5,10.7,12.96)
 m=np.zeros((H,W),np.uint8)
 for z,k in zip(p,prog):
  if k>0:cv.polylines(m,[np.int32(z[:max(2,round(k*len(z)))]*16)],False,255,64,cv.LINE_AA,4)
 # Moving paper layer occludes unrevealed brush marks.
 if t<13.1:
  roi=np.s_[218:902,692:979]
  hidden=np.zeros_like(m)
  for z in p:cv.polylines(hidden,[np.int32(z*16)],False,255,95,cv.LINE_AA,4)
  matte=cv.GaussianBlur(hidden[roi],(47,47),10).astype('f')/255
  matte=lin(matte*1.22)*(1-cv.GaussianBlur(m[roi],(11,11),2)/255)*(1-e(t,12.8,13.1))
  a[roi]=np.uint8(a[roi]*(1-matte[:,:,None])+a[218:902,992:1279]*matte[:,:,None])
 tone(a)
 seal_edge(a,t,.74,True,1.105)
 k=e(t,12.76,13.5)
 line_mask(a,tween(p,std(0),k),prog,4+round(24*k),gold,.24+.73*k)
 return a

def walk(t):
 u=drive((t-15.5)/4)
 # Fly up the footpath. Refit the physical bend to the precise seal at the cut.
 a,P=lens('sim2',414,212,979,511,2.55-.17*u,angle=.019*(1-u))
 body=path([(409,76),(411,109),(422,109),(428,144),(434,181),(390,210),(394,258),(397,298),(417,318),(420,337)])
 arm=path([(411,107),(400,125),(383,136),(372,145)])
 paths=parts(P(body),P(arm),31)
 tone(a,.93)
 leaves(a,t)
 seal_edge(a,t,.68,False,1.25-.25*e(t,18.89,19.5))
 cutmask(a,1,.78+.10*e(t,18.9,19.5))
 prog=steps(t,15.5,16.27,17.02,18.93)
 k=e(t,18.89,19.5)
 line_mask(a,tween(paths,std(1),k),prog,11+round(19*k),ivory,.88)
 return a
def relay(t):
 # Same direction as the third seal figure, starting at the shoulder.
 k=drive((t-19.5)/2)
 a,P=lens('n4_04',224,109,1078,426,4.54-.41*k)
 p=path([(225,109),(204,113),(203,130),(185,164)])
 tone(a,.88)
 original=a.copy()
 seal_edge(a,t,.76)
 silhouette=np.zeros((H,W),np.uint8)
 outline=[[201,140],[208,118],[215,110],[225,105],[246,99],[240,83],[243,74],[246,68],[255,64],[268,70],[272,76],[269,85],[266,97],[263,104],[278,110],[286,122],[294,115],[293,108],[299,103],[304,107],[303,118],[296,136],[290,147],[285,150],[275,140],[267,149],[265,176],[250,184],[214,157],[213,131]]
 cv.fillPoly(silhouette,[np.int32(P(outline))],255,cv.LINE_AA)
 patch=np.s_[150:805,888:1500]
 alpha=cv.GaussianBlur(silhouette[patch],(23,23),4)[:,:,None].astype('f')/255
 a[patch]=np.uint8(alpha*original[patch]+(1-alpha)*a[patch])
 cutmask(a,2,.67)
 line_mask(a,[P(p)],[k],9,ivory,.93)
 return a
def dancers(t):
 u=drive(lin((t-21.5)/4))
 a,P=lens('sim3',416,210,961,518,3.28-.55*u)
 tone(a,.89)
 snow(a,t)
 seal_edge(a,t,.48+.35*e(t,24.5,25.88),False,1.20-.20*e(t,24.55,25.82))
 # Anatomical anchors along shoulder, hip, knee and ankle. Project the lines
 # first, then converge to the seal curves without deforming the people.
 for i,(nx,ny,sx,sy,hx,hy,kx,ky,ax,ay,ex,ey) in enumerate([
 (347,155,354,175,385,207,356,237,373,282,305,229),
 (409,142,417,164,445,202,416,235,434,281,367,192),
 (469,145,474,166,505,202,474,235,493,281,427,189)]):
  body=path([(nx,ny),(sx,sy),(hx-1,hy-7),(hx,hy),(hx-2,hy+10),(kx+5,ky-6),(kx,ky),(kx+6,ky+13),(ax,ay-5),(ax,ay)])
  arm=path([(sx,sy),(sx-14,sy+15),(ex+10,ey-3),(ex,ey)])
  p=parts(P(body),P(arm),41)
  s=std(i)
  z=e(t,24.85,25.7)
  if i<2:
   vis=.35+.22*(1-e(t,21.5,22.12))+.47*e(t,24.27,25.08)
   pr=[1.]*3
  else:
   vis=.91
   pr=steps(t,21.51,22.,22.02,24.6)
   pr[1]=1.
  if vis>0:line_mask(a,tween(p,s,z),pr,9+round(z*22),ivory,vis,i==2)
 return a
# Imagery timeline. Times are the measured half-second pulses after varispeed.
beats=[(0,'n2_11'),(1.5,'sim0'),(3.5,'p4_04'),(5.5,'sim4'),(7.5,'n6_09'),(9.5,'sim1'),(13.5,'p3_20'),(14.5,'p3_25'),(15.5,'sim2'),(19.5,'n4_04'),(21.5,'sim3'),(26,'p1_15'),(26.5,'p3_16'),(27,'p3_17'),(27.5,'p3_04'),(28,'p1_08'),(28.5,'p1_18'),(29,'p1_12')]
def rapid(t):
 j=max(i for i,v in enumerate(beats) if t>=v[0])
 st,key=beats[j]
 u=(t-st)/(beats[j+1][0]-st)
 if key=='p3_20':a=still(key,u,1.18,1.28,.15,.46)
 elif key=='p3_25':a=still(key,u,1.41,1.32,.98,.12)
 else:a=still(key,u,1.028,1.064)
 tone(a,.87)
 if key.startswith('p1_'):snow(a,t)
 if key.startswith('p3_2'):leaves(a,t)
 seal_edge(a,t,.87)
 cutmask(a,1 if t<15.5 else 3,.89)
 return a
def film(t):
 if t<7.5:return opening(t)
 if t<9.5:return brush(t)
 if t<13.5:return ink(t)
 if t<15.5:return rapid(t)
 if t<19.5:return walk(t)
 if t<21.5:return relay(t)
 if t<26:return dancers(t)
 if t<28.67:return rapid(t)
 if t<32.58:
  a=c.fence(float(np.interp(t,[28.67,29.5,32.08,32.58],[22.10,22.26,25.62,25.68])))
  if t<29:a=blend(rapid(t),a,e(t,28.67,29))
  if t>31.69:a=blend(a,c.end(t-6.21),e(t,31.69,32.58))
  return a
 return c.end(t-6.21)
sample=[.9,2.9,4.9,7.44,8.85,9.64,10.91,12.78,13.84,14.99,16.52,18.64,20.6,22.22,23.77,24.72,25.85,27.22,29.48,35.12]
def board(fn,name):
 cells=[cv.resize(fn(t),(384,216),interpolation=cv.INTER_AREA) for t in sample]
 cv.imwrite(name,np.vstack([np.hstack(cells[j:j+4]) for j in range(0,len(cells),4)]),[cv.IMWRITE_JPEG_QUALITY,92])
def render():
 args=[ff,'-hide_banner','-loglevel','error','-n','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-i','clip30.wav','-c:v','libx264','-threads','6','-preset','veryfast','-crf','15','-pix_fmt','yuv420p','-vf','scale=out_color_matrix=bt709','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-af','asetrate=38400,aresample=48000,volume=-5dB,afade=t=in:d=1.1,afade=t=out:st=35.7:d=1.8','-c:a','aac','-b:a','256k','-movflags','+faststart',out]
 proc=subprocess.Popen(args,stdin=subprocess.PIPE)
 for j in range(1125):
  proc.stdin.write(film(j/30).tobytes())
  if j%150==0:print(j,flush=True)
 proc.stdin.close()
 assert proc.wait()==0
if __name__=='__main__':
 if sys.argv[1]=='proof':board(film,'slow-proof.jpg')
 if sys.argv[1]=='render':render()

if __name__=='__main__' and sys.argv[1]=='check':
 import wave
 from scipy.signal import resample_poly
 import subprocess as sp
 cap=cv.VideoCapture(out)
 print('frames fps width height', [cap.get(k) for k in [7,5,3,4]])
 assert cap.get(7)==1125
 def take(t):
  cap.set(cv.CAP_PROP_POS_FRAMES,round(t*30))
  ok,img=cap.read()
  assert ok
  return img
 board(take,'slow-final.jpg')
 cap.release()
 sp.run([ff,'-v','error','-xerror','-i',out,'-f','null','-'],check=True)
 x=np.frombuffer(sp.check_output([ff,'-v','error','-xerror','-i',out,'-vn','-ar','48000','-ac','2','-f','f32le','-']),np.float32)
 with wave.open('clip30.wav','rb') as r:
  y=np.frombuffer(r.readframes(1440000),np.int16).reshape(-1,2)/32768.
 ref=resample_poly(y,5,4,axis=0).ravel()
 print('decoded seconds, peak dB, waveform correlation to 0.8 resample',len(x)/96000,20*np.log10(abs(x).max()),np.corrcoef(x[192000:3456000],ref[192000:3456000])[0,1])
 print('OK')
