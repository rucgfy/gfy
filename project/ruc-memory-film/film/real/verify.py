import scored as s
import cut as c
from pathlib import Path
import subprocess as sp, numpy as np, wave
cv=c.cv
cap=cv.VideoCapture(s.out)
print('frames fps width height', [cap.get(k) for k in [7,5,3,4]])
assert cap.get(7)==900
def read(t):
 cap.set(cv.CAP_PROP_POS_FRAMES,round(t*30))
 ok,a=cap.read()
 assert ok
 return a
c.times=[1.,3.,6.8,9.8,11.8,13,15.8,18.1,19.78,22.85,25,28]
c.proof('score-preview.jpg',read)
cap.release()
sp.run([s.ff,'-v','error','-xerror','-i',s.out,'-f','null','-'],check=True)
x=np.frombuffer(sp.check_output([s.ff,'-v','error','-xerror','-i',s.out,'-vn','-ar','48000','-ac','2','-f','f32le','-']),np.float32)
with wave.open('clip30.wav','rb') as r:y=np.frombuffer(r.readframes(1440000),np.int16)/32768.
print('seconds decoded, peak dB, actual/source similarity per 5 s',len(x)/96000,20*np.log10(abs(x).max()),[round(float(np.corrcoef(x[i:i+480000],y[i:i+480000])[0,1]),4) for i in range(0,len(y),480000)])
print('success')

