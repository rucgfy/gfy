using System;
using System.Collections.Generic;
using System.Windows.Forms;
using System.Drawing;
using System.IO;
using System.Diagnostics;
using RedMesa.Desktop;

namespace RedMesa.Tools
{
    // Capture the Windows renderer and game audio under scripted inputs.
    // Run as Demo.exe ffmpeg.exe workingFolder destination.mp4.
    static class Demo
    {
        const int W=1280,H=720,FPS=60;
        static readonly List<Piece> map=Site.Layout(),moving=new List<Piece>();
        static readonly Game g=new Game(new Rules(),map,Site.Start,0);
        static readonly float[] mix=new float[110*Sounds.Rate];
        static readonly RoutePilot pilot=new RoutePilot(true);
        static int frame,menuTicks;
        static Mode last;
        static void Sound(Sfx s)
        {
            int start=frame*Sounds.Rate/FPS;
            float[] data=Sounds.Samples(s);
            for(int i=0;i<data.Length&&start+i<mix.Length;i++)mix[start+i]+=data[i];
        }
        static bool Step(GraphicsDevice gl,WindowsHud hud,Stream output,byte[] pixels)
        {
            if(g.mode!=last){
                last=g.mode;
                Console.WriteLine("{0:0.00}s {1}, wave {2}, kills {3}, health {4}",frame/(float)FPS,g.mode,g.wave,g.kills,g.hp);
                menuTicks=0;
            }
            float mx=-1,my=-1;
            Controls input=new Controls();
            if(g.mode==Mode.Title){
                if(menuTicks>93){mx=166;my=455;}
                if(menuTicks==115)g.Act(Command.Accept);
            }else if(g.mode==Mode.Live)input=pilot.Input(g,1f/FPS);
            else if(g.mode==Mode.Upgrade){
                Command upgrade=RoutePilot.Upgrade(g.wave);
                if(menuTicks>49){mx=upgrade==Command.Skill1?268:upgrade==Command.Skill2?640:1012;my=415;}
                if(menuTicks==87)g.Act(upgrade);
            }else if(menuTicks>132)return false;
            menuTicks++;
            g.Tick(1f/FPS,input);
            View.Build(g,moving);gl.Begin(W,H,g.Camera,g.Fov);
            foreach(var p in map)gl.Draw(p);
            foreach(var p in moving)gl.Draw(p);
            hud.Render(g,mx,my);gl.Overlay(hud.bitmap);
            gl.ReadBgra(pixels);output.Write(pixels,0,pixels.Length);
            return true;
        }
        static Process Start(string ffmpeg,string args,bool pipe)
        {
            var info=new ProcessStartInfo(ffmpeg,args){CreateNoWindow=true,UseShellExecute=false,RedirectStandardInput=pipe};
            return Process.Start(info);
        }
        [STAThread] static int Main(string[] args)
        {
            if(args.Length!=3)return 2;
            string video=Path.Combine(args[1],"demo-silent.mp4"),audio=Path.Combine(args[1],"demo.pcm");
            string flags="-loglevel error -nostats -y ";
            g.sound=Sound;
            using(var w=new Form()){
                w.ClientSize=new Size(W,H);
                using(var gl=new GraphicsDevice(w.Handle))
                using(var hud=new WindowsHud(W,H))
                using(var enc=Start(args[0],flags+"-f rawvideo -pix_fmt bgra -video_size 1280x720 -framerate 60 -i pipe:0 -vf vflip -c:v libx264 -preset veryfast -crf 17 -pix_fmt yuv420p -an \""+video+"\"",true)){
                    byte[] pixels=new byte[W*H*4];
                    using(var output=enc.StandardInput.BaseStream){
                        for(frame=0;frame<105*FPS;frame++)if(!Step(gl,hud,output,pixels))break;
                    }
                    enc.WaitForExit();if(enc.ExitCode!=0)return 3;
                }
            }
            using(var data=new BinaryWriter(File.Create(audio))){
                int count=frame*Sounds.Rate/FPS;
                float peak=1;
                for(int i=0;i<count;i++)peak=Math.Max(peak,Math.Abs(mix[i]));
                for(int i=0;i<count;i++)data.Write((short)(mix[i]*(28000/peak)));
            }
            using(var enc=Start(args[0],flags+"-i \""+video+"\" -f s16le -ar 24000 -ac 1 -i \""+audio+"\" -c:v copy -c:a aac -b:a 96k -movflags +faststart -shortest \""+args[2]+"\"",false)){
                enc.WaitForExit();if(enc.ExitCode!=0)return 4;
            }
            Console.WriteLine("Frames: "+frame);
            return g.mode==Mode.Win?0:1;
        }
    }
}
