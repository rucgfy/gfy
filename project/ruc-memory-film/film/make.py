"""万物皆有「人」. Run python film/make.py render | proof | check."""
import os,sys,math,subprocess
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
sys.path.insert(0,'deps')
import numpy as np,cv2 as cv,imageio_ffmpeg
from PIL import Image, ImageFont,ImageDraw
from math import sin,cos,pi
cv.setNumThreads(4)
W,H=1920,1080
C=(960,540)
FPS=24
output='../万物皆有人.mp4'
rng=np.random.default_rng(1937)
def smooth(x):
    x=max(0,min(1,x))
    return x*x*(3-2*x)
def ramp(t,a,b): return smooth((t-a)/(b-a))
def pt(p): return tuple(np.rint(p).astype(int))
def line(img,p,q,c,w=2):cv.line(img,pt(p),pt(q),c,w,cv.LINE_AA)
def mix(a,b,k):return cv.addWeighted(a,1-k,b,k,0)
panels=[]
for i in range(4):
    a=cv.imread('assets/p%d.png'%i)
    panels.extend([a[3:661],a[668:-3]])
particles=rng.uniform(0,1,(148,6))
gy,gx=np.mgrid[-1:1:135j,-1:1:240j].astype('f')
vignette=np.clip(1.04-.15*gx**2-.12*gy**2,0,1)
texture=rng.normal(0,1.1,(H,W)).astype('f')
paper=np.uint8(np.clip(np.array([235,245,250])+texture[:,:,None],0,255))
red=(49,10,179)
def glow(a,x,y,r,intensity=1):
    x,y,r=round(x),round(y),int(r)
    xa,xb,ya,yb=max(0,x-r),min(W,x+r),max(0,y-r),min(H,y+r)
    if xb<=xa or yb<=ya:return
    yy,xx=np.ogrid[ya-y:yb-y,xa-x:xb-x]
    d=(xx*xx+yy*yy)/r**2
    mask=np.exp(-6*d)+np.exp(-90*d)
    cv.add(a[ya:yb,xa:xb],np.clip(mask[:,:,None]*np.array([55,107,169])*intensity,0,255).astype('uint8'),dst=a[ya:yb,xa:xb])
def flock(a,t):
    # Oblique view of articulated wings. The leader moves up through the apex.
    for j in range(-7,8):
        n=abs(j)
        phase=2*pi*(t*(1.31+.03*cos(j*9))+j*.37)
        x=960+j*(57+6*t)+10*sin(.85*t+j*33)
        y=407-37*t+n*(40+4*t)+8*sin(j*11)+2*sin(phase)
        s=(1+.087*t)*(1-.031*n)
        col=(39+2*n,34+3*n,33+4*n)
        cv.ellipse(a,(round(x),round(y)),(round(s*3),round(s*9)),0,0,360,col,-1,cv.LINE_AA)
        for sign in [-1,1]:
            elbow=-9-10*sin(phase)
            tip=elbow-13*sin(phase-.85)
            shape=[(0,-2),(7,elbow*.7),(14,elbow-3),(20,elbow-2),(33,tip),(25,tip+5),(16,elbow+4),(9,elbow*.5+5),(0,4)]
            p=np.int32([[x+sign*s*xx,y+s*yy] for xx,yy in shape])
            cv.fillPoly(a,[p],col,cv.LINE_AA)
def motes(a,t,fall):
    # Project rotating ginkgo fans and out-of-focus points at different depths.
    layer=np.zeros_like(a)
    for k,(u,v,w,r,d,f) in enumerate(particles):
        z=1.5+4*d
        x=(u*2200+95*t/z+45*sin(t*1.1+15*v))%2180-130
        y=(v*1400+((395 if fall else -62)*t/z)+19*cos(7*u+t))%1400-140
        if fall and k<39:
            th=r*10+t*(1+f*3)
            rx,ry=cos(th),sin(th)
            verts=[]
            for phi in np.linspace(-1.21,1.21,19):
                px=sin(phi)*cos(.66*th)*32/z
                py=cos(phi)*(1-.18*math.exp(-phi*phi*75))*35/z
                verts.append([x+rx*px-ry*py,y+ry*px+rx*py])
            b=(int(22+50*w),int(100+119*w),int(207+45*w))
            cv.fillPoly(a,[np.int32([[x,y]]+verts)],b,cv.LINE_AA)
            line(a,(x,y),(x+ry*13/z,y-rx*13/z),b,1)
        elif not fall:
            br=(.5+.48*sin(8*u+t*1.5))*w
            cv.circle(layer,pt((x,y)),max(1,round(7/z)),(80*br,145*br,190*br),-1,cv.LINE_AA)
    if not fall: cv.add(a,cv.GaussianBlur(layer,(7,7),1.4),dst=a)
# lens scales, landmark x/y in source, vertical registration at 1080p
key=[(591,181,348,2.17,1.96),(590,290,355,2.62,2.44),(590,146,310,2.20,2.51),
     (590,172,335,2.26,2.02),(568,146,295,2.13,2.28),(591,90,222,2.48,2.79),
     (590,190,528,2.85,3.05),(596,25,50,1.74,1.94)]
def shot(i,t,u):
    x,y,cy,s1,s2=key[i]
    s=s1+(s2-s1)*u
    cy=min(s*(y-1),cy)
    frame=cv.warpAffine(panels[i],np.float32([[s,0,960-s*x],[0,s,cy-s*y]]),(W,H),flags=cv.INTER_LINEAR,borderMode=cv.BORDER_REPLICATE)
    light=.073*np.exp(-((gx+.4*gy-1.9*u+1.1)/.39)**2)
    if i==2:light+=.13*np.exp(-((gy+1.3-2.2*u)/.6)**2)
    mask=cv.resize(np.uint8(np.clip(220*(vignette+light),0,255)),(W,H))
    cv.multiply(frame,cv.cvtColor(mask,cv.COLOR_GRAY2BGR),dst=frame,scale=1/220)
    if i==6:flock(frame,t)
    elif i in (1,3):motes(frame,t,True)
    elif i in (0,5,7):motes(frame,t,False)
    if i in (0,3,5,7):glow(frame,630+970*u,180+145*u,460,.35*sin(pi*u))
    return frame
def orbit(a,t):
    k=max(0,min(1,(t-.5)/18.28))
    if not k:return
    angle=-90+360*k
    # a single unbroken line kept in screen coordinates across cuts
    for w,col in ((7,(90,83,86)),(5,(228,248,255))):
        cv.ellipse(a,C,(352,352),0,-90,angle,col,w,cv.LINE_AA)
    if k<1:
        x=960+352*cos(angle*pi/180);y=540+352*sin(angle*pi/180)
        glow(a,x,y,61,.85)
        cv.circle(a,pt((x,y)),5,(250,255,255),-1,cv.LINE_AA)
def bez(points):
    a,b,c,d=np.array(points,float)
    u=np.linspace(0,1,65)[:,None]
    return a*(1-u)**3+3*b*u*(1-u)**2+3*c*u*u*(1-u)+d*u**3
def curve(points):
    return np.vstack([bez(points[j:j+4]) for j in range(0,len(points)-1,3)])
# Original stroke animation bridges a page arch and the seal-script figures.
left=curve([(0,-184),(-18,-50),(-100,105),(-251,172)])
right=curve([(0,-184),(8,-116),(25,-50),(56,2),(97,78),(155,129),(251,172)])
arm=curve([(0,-34),(-2,-24),(-10,-17),(-20,-10)])
body=curve([(0,-52),(-3,-32),(10,-21),(8,-9),(6,3),(-12,8),(0,51)])
seal=cv.imread('assets/vi1.png')[35:265,347:577]
seal=cv.resize(seal,(460,460),interpolation=cv.INTER_LANCZOS4)
seal=np.uint8(np.clip(seal*(np.array([235,245,250])/255),0,255))
def title(txt,size,space):
    font=ImageFont.truetype('C:/Windows/Fonts/STSONG.TTF',size*2)
    img=Image.new('L',(1920*2,320))
    draw=ImageDraw.Draw(img)
    for n,char in enumerate(txt):
        draw.text((1920+(2*n-len(txt)+1)*(size+space),145),char,fill=255,font=font,anchor='mm')
    return np.array(img.resize((1920,160),Image.Resampling.LANCZOS))
letters=title('万物皆有「人」',73,12)
def stroke(a,p,color,w,k=1):
    if k<=0:return
    pts=np.rint(p[:max(2,int(k*len(p)))]*16).astype('int32')
    cv.polylines(a,[pts],False,color,w,cv.LINE_AA,4)
def outro(t):
    ct=ramp(t,21.04,21.91)
    morph=ramp(t,21.36,22.57)
    split=ramp(t,22.44,23.43)
    reveal=ramp(t,23.28,24.25)
    lift=ramp(t,24.15,25.42)
    yy=round(540-95*lift)
    if ct<1:
        a=shot(0,t,.74+.26*ramp(t,20.24,21.95))
        orbit(a,t)
        a=mix(a,paper,ct)
    else:a=paper.copy()
    if reveal<1:
        if ct>0:
            b=a.copy()
            cv.circle(b,C,round(352-127*ramp(t,21.91,23.49)),red,5,cv.LINE_AA)
            a=mix(a,b,ct)
        col=tuple(float(v) for v in np.array([224,250,255])*(1-ct)+np.array(red)*ct)
        scale=3.65-1.62*ramp(t,22.26,23.45)
        w=round(7+24*ramp(t,20.5,21.9)-14*ramp(t,22.22,23.5))
        for j in ([0] if split==0 else [-1,1,0]):
            shift=np.array([960+4*morph+j*63*split,yy-15*morph])
            stroke(a,left*(1-morph)+arm*scale*morph+shift,col,w,ramp(t,20.29,20.92))
            stroke(a,right*(1-morph)+body*scale*morph+shift,col,w,ramp(t,20.62,21.23))
    if reveal>0:
        b=paper.copy()
        b[yy-230:yy+230,730:1190]=seal
        a=mix(a,b,reveal)
    if t>24.74:
        f=ramp(t,24.74,26.06)
        pos=round(753+25*(1-f))
        strip=a[pos:pos+160]
        alpha=letters[:,:,None]*(f/255)
        strip[:]=np.uint8(strip*(1-alpha)+np.array([40,31,38])*alpha)
    return a

edits=[(0,6),(3.33,0),(6.08,3),(8.58,1),(11.08,2),(13.50,5),(15.83,7),(17.33,4),
       (18.45,3),(18.79,0),(19.12,5),(19.42,1),(19.67,7),(19.88,4),(20.08,2),(20.29,None)]
def frame(t):
    if t>=20.29:return outro(t)
    n=max(k for k,(s,i) in enumerate(edits) if t>=s)
    s,i=edits[n]
    u=(t-s)/(edits[n+1][0]-s)
    if n>=8:u=.47+u*.2
    a=shot(i,t,u)
    orbit(a,t)
    if t<.84:a=cv.convertScaleAbs(a,alpha=ramp(t,0,.84))
    return a
samples=[2,4.8,7.1,9.3,12,14.6,16.34,17.8,19.53,20.85,21.6,22,22.8,23.35,24.16,27]
def proof(fn,name):
    cells=[cv.resize(fn(t),(432,243),interpolation=cv.INTER_AREA) for t in samples]
    cv.imwrite(name,np.vstack([np.hstack(cells[i:i+4]) for i in range(0,len(cells),4)]))
if __name__=='__main__':
    if sys.argv[1]=='proof':proof(frame,'proof.jpg')
    if sys.argv[1]=='render':
        ff=imageio_ffmpeg.get_ffmpeg_exe()
        proc=subprocess.Popen([ff,'-hide_banner','-loglevel','error','-n','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','24','-i','-','-i',str(next(Path('assets').glob('*.wav'))),'-c:v','libx264','-threads','6','-preset','veryfast','-crf','16','-pix_fmt','yuv420p','-vf','scale=out_color_matrix=bt709','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-c:a','aac','-b:a','256k','-af','afade=t=out:st=28.7:d=1.3','-movflags','+faststart',output],stdin=subprocess.PIPE)
        for i in range(720):
            proc.stdin.write(frame(i/24).tobytes())
            if i%120==0:print(i,flush=True)
        proc.stdin.close()
        assert proc.wait()==0
    if sys.argv[1]=='check':
        c=cv.VideoCapture(output)
        def read(t):
            c.set(cv.CAP_PROP_POS_FRAMES,round(t*24))
            ok,im=c.read()
            assert ok
            return im
        proof(read,'final.jpg')
        print('frames/fps/width/height',*[c.get(k) for k in [7,5,3,4]])
        c.release()
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-hide_banner','-v','error','-xerror','-i',output,'-f','null','-'],check=True)
