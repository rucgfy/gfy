"""Three handwritten seal figures. python film/real/cut.py proof | render | check"""
from pathlib import Path
import sys,os,subprocess
FONT_DIR = Path(os.environ.get("RUC_FONT_DIR", "C:/Windows/Fonts")).resolve()
os.chdir(Path(__file__).resolve().parent)
sys.path.insert(0,'../deps')
import numpy as np, cv2 as cv, imageio_ffmpeg as ff
from math import sin, cos, pi
from PIL import Image, ImageFont, ImageDraw
from functools import lru_cache
cv.setNumThreads(4)
W,H,F=1920,1080,30
OUT='../../万物皆有人-校园实景版.mp4'
C=(960,540)
def smooth(x):
 x=min(max(x,0.),1.)
 return x*x*(3-2*x)
def e(t,a,b):return smooth((t-a)/(b-a))
def blend(a,b,k):return cv.addWeighted(a,1-k,b,k,0)
def point(x):return tuple(int(round(z)) for z in x)
def path(pts):
 pts=np.array(pts,float)
 u=np.linspace(0,1,75)[:,None]
 p=np.concatenate([a*(1-u)**3+3*b*u*(1-u)**2+3*c*u**2*(1-u)+d*u**3 for a,b,c,d in [pts[i:i+4] for i in range(0,len(pts)-1,3)]])
 s=np.cumsum(np.hypot(*np.diff(p,axis=0,prepend=p[0:1]).T))
 return np.column_stack([np.interp(np.linspace(0,s[-1],240),s,z) for z in p.T])
# Geometry registered in the identity sheet's native coordinates.
torso=path([(432.6,89),(431,104),(433,111),(438.6,124),(444.5,137),(435.8,141),(431,153),(425.9,165),(427.9,181),(433,195)])
hand=path([(433.3,108),(432,117),(421.4,125),(411.6,132.4)])
S=3.52; R=round(113.5*S)
side=500; y0=540-side//2-27;x0=960-side//2
vi=cv.imread('../assets/vi1.png')
v=vi[:,:,1]
lbl=cv.connectedComponentsWithStats(np.uint8(v<135))[1]
center=np.uint8(lbl==lbl[100,432])*255
isolated=cv.bitwise_and(cv.subtract(255,v),cv.dilate(center,np.ones((3,3),'uint8')))
A=np.float32([[S,0,960-x0-461.5*S],[0,S,540-y0-149.5*S]])
mask=cv.warpAffine(isolated,A,(side,side),flags=cv.INTER_CUBIC)
mask=cv.GaussianBlur(mask,(5,5),.85)
mask=np.clip((mask.astype('f')-9)*1.098,0,255).astype('uint8')
def loc(p,j):
 return (p+np.array([31.36*j,0])-[461.5,149.5])*S+[960-x0,540-y0]
# Every pass is clipped to the actual silhouette rather than guessed strokes.
strokes=[]
for i,st in enumerate([1.22,7.14,13.12]):
 for p,a,b in [(torso[:49],0,.90),(hand,.89,2.14),(torso[40:],2.14,5.27)]:
  strokes.append((loc(p,i),st+a,st+b))
def trace(t):
 out=np.zeros_like(mask)
 tip=None
 for p,a,b in strokes:
  if t<=a:continue
  k=(t-a)/(b-a)
  j=max(2,min(len(p),round(len(p)*(.38*min(k,1)+.62*smooth(k)))))
  cv.polylines(out,[np.int32(p[:j]*16)],False,255,42,cv.LINE_AA,4)
  if k<1:tip=p[j-1]+[x0,y0]
 out=cv.min(mask,out)
 if t>18.38:out=blend(out,mask,e(t,18.38,18.58))
 return out,tip
rng=np.random.default_rng(37)
dots=rng.random((260,5))
Y,X=np.mgrid[-1:1:135j,-1:1:240j].astype('f')
shade=np.clip(.93-.12*(X**2+Y**2)-.21*np.exp(-5*X**2-3*Y**2),0,1)
def snow(a,t):
 layer=np.zeros_like(a)
 for x,y,d,s,f in dots:
  z=1.1+d*4
  u=(x*2048-t*156/z+21*sin(3*x+t))%2048-64
  v=(y*1250+t*442/z)%1250-85
  l=6/z
  cv.line(layer,point((u,v)),point((u-l*.5,v+l)),(125+110*f,)*3,max(1,int(5/z)),cv.LINE_AA)
 cv.addWeighted(a,1,cv.GaussianBlur(layer,(9,9),1.8),.68,0,dst=a)
def spark(a,xy,t):
 x,y=point(xy)
 z=np.arange(-68,69)
 D=z[:,None]**2+z[None,:]**2
 light=np.exp(-D/980)*.64+np.exp(-D/103)*1.45
 patch=a[y-68:y+69,x-68:x+69]
 cv.add(patch,np.uint8(np.minimum(255,light[:,:,None]*[65,158,248])),dst=patch)
 for i in range(12):
  age=(t*1.72+dots[i,0])%1
  angle=dots[i,1]*pi*2
  pt=point((x+age*56*cos(angle),y+age*56*sin(angle)+12*age*age))
  cv.circle(a,pt,1,(164,226,255),-1,cv.LINE_AA)
@lru_cache(maxsize=6)
def load(name):
 a=cv.imread(name+'.jpg')
 assert a is not None
 return a
# Time, plate, starting/ending magnification, crop bias
shots=[
 (0,'p3_18',1.04,1.14,.54,.17),
 (1.22,'p3_02',1.04,1.19,.16,.45),
 (3.45,'p3_20',1.31,1.15,.08,.51),
 (5.14,'p3_17',1.02,1.16,.13,.52),
 (7.02,'p3_14',1.16,1.04,.50,.01),
 (8.88,'p6_01',1.08,1.18,1,.54),
 (10.28,'p4_00',1.05,1.23,.78,.17),
 (11.86,'p4_09',1.17,1.02,.32,.72),
 (13.02,'p3_25',1.39,1.48,1,.04),
 (14.63,'p3_01',1.16,1.03,.30,.56),
 (15.95,'p3_04',1.01,1.16,.52,.48),
 (17.21,'p1_08',1.09,1.01,.5,.51),
 (18.53,'p1_15',1.15,1.04,.53,.65),
 (19.54,'p1_17',1.06,1.12,.4,.42),
 (19.97,'p3_16',1.05,1.12,.4,.4),
 (20.31,'p3_05',1.15,1.19,.62,.42),
 (20.61,'p1_13',1.03,1.07,.5,.5),
 (20.87,'p3_23',1.04,1.1,.50,.45),
 (21.13,'p1_10',1.14,1.08,.42,.45),
 (21.48,'p1_18',1.07,1.02,.5,.55),
 (22.1,None,0,0,0,0)]
def bg(t):
 n=max(j for j,r in enumerate(shots) if t>=r[0])
 st,key,s1,s2,bx,by=shots[n]
 u=(t-st)/(shots[n+1][0]-st)
 img=load(key)
 h,w=img.shape[:2]
 s=max(W/w,H/h)*(s1+(s2-s1)*(.52*u+.48*smooth(u)))
 a=cv.warpAffine(img,np.float32([[s,0,(W-w*s)*bx],[0,s,(H-h*s)*by]]),(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
 k=.36+.64*e(t,.6,4)
 m=cv.resize(np.uint8(255*(1-k*(1-shade))),(W,H))
 cv.multiply(a,cv.cvtColor(m,cv.COLOR_GRAY2BGR),dst=a,scale=1/255)
 if key.startswith('p1_'):snow(a,t)
 return a
def write(a,t):
 m,tip=trace(t)
 area=a[y0:y0+side,x0:x0+side]
 shadow=cv.GaussianBlur(m,(0,0),9)
 sh=np.uint8(shadow*.44)
 cv.subtract(area,cv.cvtColor(sh,cv.COLOR_GRAY2BGR),dst=area)
 alpha=m[:,:,None].astype('f')/255
 color=np.float32([224,248,255])
 area[:]=area*(1-alpha*.94)+color*(alpha*.94)
 k=min(1,max(0,(t-.7)/19.98))
 if k>0:
  theta=-90+360*k
  cv.ellipse(a,C,(R,R),0,-90,theta,(216,239,255),4,cv.LINE_AA)
 if tip is not None:spark(a,tip,t)
 if t<.76:a=cv.convertScaleAbs(a,alpha=e(t,0,.76))
 return a
# The projected emblem matches the photographed fence sign before pulling back.
def fence(t):
 a=load('p1_12')
 h,w=a.shape[:2]
 pts=np.array([[192,192],[282,79],[374,197],[282,310]],'f')*w/750
 start=np.float32([[960-R,540],[960,540-R],[960+R,540],[960,540+R]])
 normal=pts*W/w
 u=e(t,22.26,25.62)
 dst=start*(1-u)+normal*u
 trans=cv.getPerspectiveTransform(pts,dst)
 b=cv.warpPerspective(a,trans,(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
 snow(b,t)
 return b

def typeset():
 im=Image.new("L",(3840,350))
 f=ImageFont.truetype(str(FONT_DIR / "STSONG.TTF"),154)
 d=ImageDraw.Draw(im)
 for j,c in enumerate("万物皆有「人」"):
  d.text((1920+(j-3)*182,156),c,font=f,fill=255,anchor='mm')
 return np.asarray(im.resize((1920,175),Image.Resampling.LANCZOS))
title=typeset()
stock=np.uint8(np.clip(np.array([238,246,250])+rng.normal(0,1.35,(H,W,1)),0,255))
emblem=cv.resize(vi[34:266,346:578],(468,468),interpolation=cv.INTER_LANCZOS4)
emblem=np.uint8(emblem.astype('f')*np.array([238,246,250])/255)
def end(t):
 a=stock.copy()
 u=e(t,25.58,26.76)
 yy=round(466-41*u)
 a[yy-234:yy+234,726:1194]=emblem
 if t>26.05:
  k=e(t,26.05,27.32)
  y=round(733+30*(1-k))
  opacity=title[:,:,None].astype('f')*(k/255)
  b=a[y:y+175]
  b[:]=b*(1-opacity)+opacity*np.array([40,36,44])
 return a
def frame(t):
 if t>=26.32:return end(t)
 if t>=22.10:
  a=fence(t)
  if t>25.46:a=blend(a,end(t),e(t,25.46,26.32))
  return a
 a=write(bg(t),t)
 if t>=21.68:a=blend(a,fence(t),e(t,21.68,22.10))
 return a
times=[1.02,2.95,4.25,6.68,7.88,9.92,11.78,12.62,14.28,15.69,16.84,18.48,19.86,21.51,21.90,22.14,23.46,24.59,25.41,28.01]
def proof(fname,fn):
 cells=[cv.resize(fn(t),(408,230),interpolation=cv.INTER_AREA) for t in times]
 cv.imwrite(fname,np.vstack([np.hstack(cells[j:j+4]) for j in range(0,len(cells),4)]),[cv.IMWRITE_JPEG_QUALITY,91])
if __name__=='__main__':
 if sys.argv[1]=='proof':proof('real-proof.jpg',frame)
 if sys.argv[1]=='render':
  p=subprocess.Popen([ff.get_ffmpeg_exe(),'-hide_banner','-loglevel','error','-n','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r',str(F),'-i','-','-an','-c:v','libx264','-threads','6','-preset','veryfast','-crf','15','-pix_fmt','yuv420p','-vf','scale=out_color_matrix=bt709','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-movflags','+faststart',OUT],stdin=subprocess.PIPE)
  for i in range(30*F):
   p.stdin.write(frame(i/F).tobytes())
   if i%150==0:print(i,flush=True)
  p.stdin.close()
  assert p.wait()==0
 if sys.argv[1]=='check':
  cap=cv.VideoCapture(OUT)
  print([cap.get(i) for i in [7,5,3,4]])
  def read(t):
   cap.set(cv.CAP_PROP_POS_FRAMES,round(t*F))
   ok,a=cap.read()
   assert ok
   return a
  proof('成片分镜.jpg',read)
  cap.release()
  subprocess.run([ff.get_ffmpeg_exe(),'-v','error','-xerror','-i',OUT,'-f','null','-'],check=True)

