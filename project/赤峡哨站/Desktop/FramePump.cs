using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

namespace RedMesa.Desktop
{
    // Bound the work before each live frame. Using Application.DoEvents in
    // combat lets a stream of mouse messages postpone rendering indefinitely.
    static class FramePump
    {
        [StructLayout(LayoutKind.Sequential)]
        struct NativeMessage
        {
            public IntPtr window;
            public uint id;
            public IntPtr wParam,lParam;
            public uint time;
            public int x,y;
            public uint reserved;
        }
        [DllImport("user32.dll",EntryPoint="PeekMessageW")]
        static extern bool PeekMessage(out NativeMessage message,IntPtr hwnd,uint first,uint last,uint flags);
        [DllImport("user32.dll")]
        static extern bool TranslateMessage(ref NativeMessage message);
        [DllImport("user32.dll",EntryPoint="DispatchMessageW")]
        static extern IntPtr DispatchMessage(ref NativeMessage message);
        public static bool Poll(MouseMotion mouse)
        {
            mouse.Drain();
            long until=Stopwatch.GetTimestamp()+Stopwatch.Frequency/1000;
            NativeMessage message;
            for(int i=0;i<128&&PeekMessage(out message,IntPtr.Zero,0,0,1);i++){
                if(message.id==0x0012)return false;
                TranslateMessage(ref message);
                DispatchMessage(ref message);
                if((i&7)==7&&Stopwatch.GetTimestamp()>=until)break;
            }
            return true;
        }
    }

    sealed class FrameStats
    {
        readonly float[] intervals=new float[512];
        int frames,packets;
        float elapsed;
        string report="";
        public void Reset(){frames=packets=0;elapsed=0;report="";}
        public string Sample(float dt,bool raw,int moves)
        {
            intervals[frames++]=dt*1000;packets+=moves;elapsed+=dt;
            if(elapsed>=.75f||frames==intervals.Length){
                Array.Sort(intervals,0,frames);
                float p95=intervals[(int)Math.Ceiling(frames*.95)-1];
                report=String.Format("{0:0} FPS   P95 {1:0.0} ms   {2}",frames/Math.Max(elapsed,.001f),p95,
                    raw?"RAW "+(int)(packets/Math.Max(.001f,elapsed))+"/s":"兼容输入");
                elapsed=0;packets=frames=0;
            }
            return report.Length==0?"帧时间采样中…":report;
        }
    }
}
