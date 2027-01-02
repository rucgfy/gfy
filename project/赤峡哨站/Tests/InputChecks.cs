using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Windows.Forms;
using RedMesa.Desktop;

namespace RedMesa.Tests
{
    static class InputChecks
    {
        static int checks;
        static void Check(bool ok,string test)
        {
            checks++;
            if(!ok)throw new Exception("Input test failed: "+test);
        }
        static void Batch()
        {
            var m=new MouseMotion();
            // 8 kHz mouse, 16 ms of input. Each packet includes an x64
            // RAWINPUTHEADER followed by RAWMOUSE. Non-mouse packets are skipped.
            byte[] data=new byte[128*48];
            for(int i=0;i<128;i++){
                int k=i*48;
                data[k+4]=48;
                BitConverter.GetBytes(20).CopyTo(data,k+36);
                BitConverter.GetBytes(-7).CopyTo(data,k+40);
            }
            data[0]=1;data[48+24]=1;
            m.ReadBatch(data,128,200);
            V motion=m.Consume();
            Check(m.LastPackets==126,"non-mouse and absolute mixed with relative packets");
            Check((motion-new V(126*20,126*7,0)*CameraControls.RadiansPerCount).Sqr<1e-10f,"batched x64 deltas");
            Check(m.Consume().Sqr==0,"no duplicate read");
            m.PacketMotion(0,97,100,202);
            m.PacketMotion(1,5000,2000,203);
            Check(m.Relative&&m.Consume().x>0,"pen report cannot erase a swipe");
            m.PacketMotion(1,5000,2000,999);
            Check(!m.Relative,"absolute device fallback");
            m.PacketMotion(0,-44,22,1000);
            Check(m.Relative&&m.Consume().x<0,"mouse resumes without re-locking");
            m.Stop();m.PacketMotion(0,33,17,Int32.MaxValue-10);
            m.Consume();m.PacketMotion(1,4,3,Int32.MinValue+8);
            Check(m.Relative,"millisecond clock wrap");
            m.Stop();m.ReadBatch(data,1,800);
            Check(m.Consume().Sqr==0,"non-mouse input ignored");
            m.ReadBatch(new byte[12],2,800);m.ReadBatch(new byte[48],2,800);
            Check(m.Consume().Sqr==0,"truncated or zero stride");
            var sw=Stopwatch.StartNew();
            for(int i=0;i<1000;i++){m.ReadBatch(data,128,i+900);m.Consume();}
            Console.WriteLine("Synthetic 128,000 packets in {0:0.00} ms",sw.Elapsed.TotalMilliseconds);
        }
        static void Reverse()
        {
            foreach(int hz in new[]{30,60,120,144,165,240}){
                foreach(float gain in new[]{.05f,.15f,.4f}){
                    var g=new Game(new Rules{mouseSensitivity=gain,smoothingMs=6,horizontalFov=100},Site.Layout(),Site.Start,0);
                    g.Start();
                    float dt=1f/hz;
                    float step=100000f*CameraControls.RadiansPerCount*dt;
                    for(int i=0;i<hz/5;i++)g.Tick(dt,new Controls{turn=step});
                    float before=g.yaw;
                    g.Tick(dt,new Controls{turn=-step});
                    float delta=g.yaw-before;
                    Check(delta<0&&Math.Abs(delta+step*gain)<.00001f,"instant first reverse "+hz+" Hz "+gain);
                    float stopped=g.yaw;
                    for(int i=0;i<8;i++)g.Tick(dt,new Controls());
                    Check(g.yaw==stopped,"no high-speed drift "+hz+" Hz "+gain);
                    if(gain==.15f)Console.WriteLine("0.15x {0} fps / reverse {1:F3} deg, drift {2:F3}",hz,delta/M.Deg,(g.yaw-stopped)/M.Deg);
                }
            }
            var filter=new LookFilter();
            V micro=filter.Apply(.001f,0,1/165f,6);
            Check(micro.x>0&&micro.x<.001f,"small movement still damped");
            filter.Reset();
            V net=V.Zero;
            float total=0;
            for(int i=0;i<300;i++){
                float dt=(i%5==0?.019f:.005f);
                float travel=dt*(i%40)*.3f*M.Sin(i*.13f);
                total+=travel;net+=filter.Apply(travel,0,dt,6);
            }
            net+=filter.Apply(0,0,.1f,6);
            Check(Math.Abs(net.x-total)<.00001f,"no gain change across varying frame times and velocities");
        }
        [DllImport("user32.dll",EntryPoint="PostMessageW")]
        static extern bool PostMessage(IntPtr h,uint message,IntPtr w,IntPtr l);
        public static int Queue(Form window,Game game)
        {
            // Post to this hidden test form only. No global keyboard hooks or
            // cursor injection, no movement or input sent to other applications.
            var input=new MouseMotion();
            bool before=game.muted;
            for(int i=0;i<240;i++)if(!PostMessage(window.Handle,0x8001,IntPtr.Zero,IntPtr.Zero))throw new Exception("local queue");
            if(!PostMessage(window.Handle,0x100,(IntPtr)Keys.M,IntPtr.Zero)||
                !PostMessage(window.Handle,0x101,(IntPtr)Keys.M,IntPtr.Zero))throw new Exception("local keyboard");
            int count=0;
            if(!FramePump.Poll(input)||game.muted!=before)throw new Exception("unbounded pump");count++;
            for(int i=0;i<40&&game.muted==before;i++)FramePump.Poll(input);
            if(game.muted==before)throw new Exception("input not dispatched");count++;
            return count;
        }
        public static int Run()
        {
            checks=0;
            Reverse();Batch();
            var stats=new FrameStats();
            string label="";
            for(int i=0;i<48;i++)label=stats.Sample(1f/60,true,10);
            Check(label.Contains("60 FPS")&&label.Contains("P95")&&label.Contains("RAW"),"performance HUD");
            return checks;
        }
    }
}
