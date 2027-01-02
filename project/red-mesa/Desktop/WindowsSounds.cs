using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace RedMesa.Desktop
{
    // A few independent PCM voices let impacts and shots overlap.
    sealed class WindowsSounds : IDisposable
    {
        [StructLayout(LayoutKind.Sequential,Pack=2)]
        struct Format
        {
            public ushort type,channels;
            public int rate,byteRate;
            public ushort align,bits,extra;
        }
        [StructLayout(LayoutKind.Sequential)]
        struct Header
        {
            public IntPtr data;
            public int length,recorded;
            public IntPtr user;
            public int flags,loops;
            public IntPtr next,reserved;
        }
        [DllImport("winmm.dll")] static extern int waveOutOpen(out IntPtr h,int id,ref Format f,IntPtr cb,IntPtr u,int flags);
        [DllImport("winmm.dll")] static extern int waveOutClose(IntPtr h);
        [DllImport("winmm.dll")] static extern int waveOutReset(IntPtr h);
        [DllImport("winmm.dll")] static extern int waveOutPrepareHeader(IntPtr h,IntPtr buffer,int size);
        [DllImport("winmm.dll")] static extern int waveOutUnprepareHeader(IntPtr h,IntPtr buffer,int size);
        [DllImport("winmm.dll")] static extern int waveOutWrite(IntPtr h,IntPtr buffer,int size);
        readonly int size=Marshal.SizeOf(typeof(Header));
        readonly Dictionary<Sfx,short[]> pcm=new Dictionary<Sfx,short[]>();
        sealed class Voice {public IntPtr device,buffer,header;public bool used;}
        readonly List<Voice> voices=new List<Voice>();
        int index;
        public WindowsSounds()
        {
            foreach(Sfx id in Enum.GetValues(typeof(Sfx))){
                float[] source=Sounds.Samples(id);
                short[] bytes=new short[source.Length];
                for(int i=0;i<source.Length;i++)bytes[i]=(short)(source[i]*32767);
                pcm.Add(id,bytes);
            }
            Format f=new Format{type=1,channels=1,rate=Sounds.Rate,byteRate=2*Sounds.Rate,align=2,bits=16};
            for(int n=0;n<7;n++){
                var voice=new Voice();
                if(waveOutOpen(out voice.device,-1,ref f,IntPtr.Zero,IntPtr.Zero,0)!=0)break;
                voice.buffer=Marshal.AllocHGlobal(2*Sounds.Rate);
                voice.header=Marshal.AllocHGlobal(size);
                voices.Add(voice);
            }
        }
        public void Play(Sfx id)
        {
            if(voices.Count==0)return;
            // Do not synchronously reset an active audio device in the
            // render loop. Reuse a finished buffer or skip a saturated cue.
            Voice v=null;
            for(int n=0;n<voices.Count;n++){
                Voice candidate=voices[index];
                index=(index+1)%voices.Count;
                if(candidate.used&&waveOutUnprepareHeader(candidate.device,candidate.header,size)!=0)continue;
                v=candidate;v.used=false;
                break;
            }
            if(v==null)return;
            short[] data=pcm[id];
            Marshal.Copy(data,0,v.buffer,data.Length);
            Marshal.StructureToPtr(new Header{data=v.buffer,length=data.Length*2},v.header,false);
            if(waveOutPrepareHeader(v.device,v.header,size)==0){
                v.used=true;
                waveOutWrite(v.device,v.header,size);
            }
        }
        public void Dispose()
        {
            foreach(Voice v in voices){
                waveOutReset(v.device);
                if(v.used)waveOutUnprepareHeader(v.device,v.header,size);
                waveOutClose(v.device);Marshal.FreeHGlobal(v.header);Marshal.FreeHGlobal(v.buffer);
            }
        }
    }
}
