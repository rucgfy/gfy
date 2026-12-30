from pathlib import Path
import sys, subprocess, math
root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root/'film/deps'))
import imageio_ffmpeg
video=root/'万物皆有人-校园实景版.mp4'
def attach(song,start,output):
 if not song.is_file() or song.suffix.lower() not in {'.mp3','.wav','.m4a','.aac','.flac','.ogg','.wma'}:
  raise ValueError('需要可播放的音频文件。LRC 只包含歌词。')
 if not math.isfinite(start) or start<0:raise ValueError('起点需要是非负秒数')
 ff=imageio_ffmpeg.get_ffmpeg_exe()
 r=subprocess.run([ff,'-v','error','-nostdin','-ss',str(start),'-i',str(song),'-t','30','-vn','-ar','8000','-ac','1','-f','s16le','-'],stdout=subprocess.PIPE,check=True)
 if len(r.stdout)<29.95*16000:raise ValueError('所选起点后可播放的音频不足30秒，请选择更早的起点。')
 subprocess.run([ff,'-v','error','-n','-i',str(video),'-ss',str(start),'-i',str(song),'-map','0:v:0','-map','1:a:0','-c:v','copy','-c:a','aac','-b:a','256k','-ar','48000','-af','afade=t=in:d=0.28,afade=t=out:st=28.45:d=1.55,apad','-t','30','-movflags','+faststart',str(output)],check=True)
 subprocess.run([ff,'-v','error','-xerror','-i',str(output),'-f','null','-'],check=True)
if __name__=='__main__':
 from tkinter import Tk, simpledialog, filedialog, messagebox
 tk=Tk();tk.withdraw()
 try:
  f=sys.argv[1] if len(sys.argv)>1 else filedialog.askopenfilename(title='选择你提供的音频文件',initialdir=root,filetypes=[('音频','*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.wma')])
  if not f:sys.exit()
  t=simpledialog.askfloat('配乐','从歌曲的第几秒开始？将使用接下来的 30 秒。',initialvalue=0,minvalue=0)
  if t is None:sys.exit()
  out=root/'万物皆有人-实景配乐版.mp4'
  i=2
  while out.exists():
   out=root/f'万物皆有人-实景配乐版-{i}.mp4';i+=1
  attach(Path(f),t,out)
  messagebox.showinfo('完成',str(out))
 except Exception as ex:messagebox.showerror('导出未完成',str(ex))

