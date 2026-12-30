from pathlib import Path
import re,subprocess,sys,io,concurrent.futures
from PIL import Image,ImageOps,ImageDraw
def fetch(url):
 return subprocess.run(['curl.exe','--max-time','18','-LsS',url],capture_output=True).stdout
def sheet(images,dest):
 n=len(images); out=Image.new('RGB',(1000,125*((n+4)//5)))
 draw=ImageDraw.Draw(out)
 for j,p in enumerate(images):
  try:
   im=Image.open(p);w,h=im.size
   im.draft('RGB',(200,100));im.thumbnail((198,105))
   x=j%5*200;y=j//5*125
   out.paste(im,(x,y));draw.text((x,y+105),f'{p.stem}  {w}x{h}')
  except:pass
 out.save(dest,quality=89)
def get(urls,tag):
 def one(z):
  j,u=z
  p=Path(f'{tag}{j:02}.jpg')
  if not p.exists():
   b=fetch(u)
   try:Image.open(io.BytesIO(b)).verify();p.write_bytes(b)
   except:pass
  return p
 Path(tag+'-urls.txt').write_text('\n'.join(urls),encoding='utf8')
 with concurrent.futures.ThreadPoolExecutor(6) as pool:sheet(list(pool.map(one,enumerate(urls))),tag+'.jpg')
if __name__=='__main__':
 s=Path('../ruc.html').read_text(encoding='utf8')
 urls=list(dict.fromkeys('https://www.ruc.edu.cn'+u for u in re.findall(r'/cms-proxy/upload/[^\s\)\'\"]+?\.(?:jpg|png|jpeg)',s)))
 get(urls,'a')
