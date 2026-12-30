"""Re-time the photo cut to the supplied cici_ recording."""
import cut as c
from pathlib import Path
import numpy as np
import subprocess
import wave
audio=next(p for p in Path('../..').glob('*.flac') if '把回忆拼好给你' in p.name and 'cici' in p.name.lower())
out='../../万物皆有人-实景配乐版-cici.mp4'
ff=c.ff.get_ffmpeg_exe()
beats=[0,1.2,3.6,5.2,7.6,9.2,10.8,12.4,13.999,15.6,16.8,18,19.2,20.4,20.8,21.2,21.6,21.8,22,22.4,22.8,25.2,26,27.3,30]
timeline=[s[0] for s in c.shots]+[25.46,26.32,27.32,30]
def synced(t):
 return c.frame(float(np.interp(t,beats,timeline)))
def render():
 r=subprocess.run([ff,'-v','error','-xerror','-i',str(audio),'-ss','173.1','-t','30','-vn','-ac','2','-ar','48000','-f','f32le','-'],stdout=subprocess.PIPE,check=True)
 x=np.frombuffer(r.stdout,np.float32).reshape(-1,2)
 assert len(x)==1440000 and np.isfinite(x).all()
 assert np.max(abs(x))<1.1 and np.min(np.std(x[:1200000].reshape(250,-1),axis=1))>1e-5
 with wave.open('clip30.wav','wb') as w:
  w.setparams((2,2,48000,0,'NONE','not compressed'))
  w.writeframes(np.int16(x*32767).tobytes())
 p=subprocess.Popen([ff,'-hide_banner','-loglevel','error','-n','-f','rawvideo','-pix_fmt','bgr24','-s','1920x1080','-r','30','-i','-','-i','clip30.wav','-c:v','libx264','-threads','6','-preset','veryfast','-crf','15','-pix_fmt','yuv420p','-vf','scale=out_color_matrix=bt709','-colorspace','bt709','-color_trc','bt709','-color_primaries','bt709','-af','volume=-5dB,afade=t=in:d=0.95,afade=t=out:st=28.6:d=1.4','-c:a','aac','-b:a','256k','-movflags','+faststart',out],stdin=subprocess.PIPE)
 for i in range(900):
  p.stdin.write(synced(i/30).tobytes())
  if i%150==0:print(i,flush=True)
 p.stdin.close()
 assert p.wait()==0
if __name__=='__main__':render()

