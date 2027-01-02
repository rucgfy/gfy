using System;
using System.IO;
using System.Collections.Generic;
using System.Drawing;
using System.Windows.Forms;
using System.Diagnostics;
using System.Reflection;
using RedMesa.Desktop;
using RedMesa.Tools;

namespace RedMesa.Tests
{
    public static class Playtest
    {
        static int assertions;
        static void Expect(bool ok,string label)
        {
            assertions++;
            if(!ok)throw new Exception("FAILED: "+label);
        }
        static Game Fresh(){return new Game(new Rules(),Site.Layout(),Site.Start,0){mission=1};}
        static void Idle(Game g,int frames){for(int i=0;i<frames;i++)g.Tick(1/60f,new Controls());}
        static void CheckMouse()
        {
            var mouse=new MouseMotion();
            mouse.Push(2,5);mouse.Push(7,-9);
            V motion=mouse.Consume();
            Expect((motion-new V(9,4,0)*CameraControls.RadiansPerCount).Sqr<1e-12f,"combine relative packets");
            Expect(mouse.Consume().Sqr==0,"no old motion on next frame");
            float travel=1000*CameraControls.RadiansPerCount;
            foreach(int fps in new[]{30,60,144,240}){
                foreach(float filter in new[]{0f,6f,30f}){
                    var test=Fresh();test.Start();test.rules.smoothingMs=filter;
                    for(int i=0;i<fps;i++)test.Tick(1f/fps,new Controls{turn=travel/fps});
                    for(int i=0;i<fps;i++)test.Tick(1f/fps,new Controls());
                    float expected=travel*test.rules.mouseSensitivity;
                    Expect(Math.Abs(test.yaw-expected)<.00002f,"integrated angle "+fps+" / "+filter);
                    if(filter==6)Console.WriteLine("1000 counts at "+fps+" fps = "+(test.yaw/M.Deg).ToString("F4")+" degrees");
                }
            }
            var g=Fresh();g.Start();
            Expect(Math.Abs(2*M.Atan(M.Tan(g.Fov*M.Deg*.5f)*16/9f,1)/M.Deg-106)<.01,"16:9 horizontal FOV");
            float initial=g.Fov;
            g.Tick(.01f,new Controls{shooting=true});
            Expect(g.Fov==initial&&g.Camera.f.y==M.Sin(g.pitch),"no shot FOV pulses");
            g.Tick(.008f,new Controls{dash=true});
            Expect(g.Fov==initial,"dash projection stable");
            g.Start();g.rules.smoothingMs=0;
            g.aim=1;g.Tick(.01f,new Controls{turn=1,zoom=true});
            Expect(Math.Abs(g.yaw-.40f*.65f)<.00001f&&g.Fov<initial,"aim sensitivity");
            float normalScope=g.Fov, normalGain=g.Sensitivity;
            g.Act(Command.Skill3);
            Expect(g.Fov==normalScope&&g.Sensitivity==normalGain,"no instant zoom or gain jump when equipping rail");
            g.Tick(.01f,new Controls{zoom=true});
            float intermediate=g.Fov;
            for(int i=0;i<20;i++)g.Tick(.01f,new Controls{zoom=true});
            Expect(normalScope>intermediate&&intermediate>g.Fov&&g.Fov<initial*.49f&&g.Sensitivity<normalGain*.66f,"rail settles into scope");
            float railScope=g.Fov;
            g.Act(Command.Skill1);
            Expect(g.Fov==railScope,"no zoom jump when holstering rail");
            for(int i=0;i<22;i++)g.Tick(.01f,new Controls{zoom=true});
            Expect(g.Fov>normalScope*.98f&&g.Fov<=normalScope,"return smoothly to rifle scope");
            g.Start();g.Act(Command.CameraSwitch);
            Expect(g.Shoulder&&g.Camera.p.x>g.player.x,"right shoulder offset");
            g.player=new V(-5.2f,1.68f,-2.8f);
            Expect(g.Camera.p.z>-3.55f&&g.Camera.p.z<=g.player.z,"camera avoids crates");
            g.Start();g.pitch=0;g.cover.Clear();g.bots.Clear();
            g.cover.Add(new Piece(Model.Crate,new Pose(new V(.05f,1.5f,-8)),new V(.8f,3,1)));
            g.bots.Add(new Bot{p=new V(.71f,1.99f,0),anchor=new V(.71f,1.99f,0),size=1,hp=150,cooldown=30});
            g.Tick(.01f,new Controls{shooting=true});
            Expect(g.shots==1&&g.hits==0,"cannot fire through cover from shoulder");
            g.cover.Clear();Idle(g,8);g.Tick(.01f,new Controls{shooting=true});
            Expect(g.hits==1,"same shoulder shot without cover");
            g.Act(Command.Pause);g.Act(Command.Defaults);
            Expect(!g.rules.thirdPerson&&g.rules.mouseSensitivity==.4f,"reset profile");
            string file=Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),"CameraRoundtrip.ini");
            g.rules.mouseSensitivity=.55f;g.rules.thirdPerson=true;g.rules.horizontalFov=118;
            Expect(CameraControls.Save(g.rules,file),"save camera settings");
            Rules other=new Rules();
            Expect(CameraControls.Load(other,file)&&other.mouseSensitivity==.55f&&other.thirdPerson&&other.horizontalFov==118,"restore settings");
        }
        static void Checks()
        {
            Game g=Fresh();
            Expect(g.mode==Mode.Title,"start screen");
            g.Act(Command.Difficulty);Expect(g.difficulty==2,"difficulty");
            g.Act(Command.Accept);Expect(g.bots.Count==4&&g.hp==100,"start");
            g.Tick(.016f,new Controls{shooting=true});
            Expect(g.ammo==15&&g.shots==1&&g.hits==1,"initial reticle ray");
            g.Act(Command.Pause);float before=g.time;Idle(g,60);
            Expect(before==g.time&&g.mode==Mode.Pause,"pause freezes simulation");
            g.Act(Command.Accept);g.Tick(.01f,new Controls{reload=true});
            Expect(g.reload>0,"reload starts");Idle(g,90);
            Expect(g.ammo==16&&g.reload==0,"reload completes");
            g.Tick(.01f,new Controls{jump=true});
            Expect(g.player.y>g.spawn.y,"jump");
            Idle(g,60);Expect(g.player.y==g.spawn.y,"landing");
            g.Act(Command.Pause);g.Act(Command.Restart);
            g.Tick(.1f,new Controls{dash=true,right=1});
            Expect(g.player.x>2&&g.dashing>0&&g.dashWait>2,"dash length and cooldown");
            for(int i=0;i<120;i++)g.Tick(1/60f,new Controls{right=1});
            Expect(Math.Abs(g.player.x-Site.Limit)<.001f,"boundary");
            g.Start();g.player=new V(-5.2f,1.68f,-9);
            Expect(Math.Abs(g.Wall(g.player,V.Z,20)-2.95f)<.01f,"wall blocks fire");
            for(int i=0;i<60;i++)g.Tick(1/60f,new Controls{forward=1,dash=i==0});
            Expect(g.player.z<=-6.47f&&g.player.z>-6.5f,"cover blocks dash");
            g.Start();g.bots.Clear();
            g.bots.Add(new Bot{p=new V(0,2,10),anchor=new V(0,2,10),hp=2000,size=1,cooldown=200});
            g.yaw=M.Pi;
            for(int i=0;i<125;i++)g.Tick(1/60f,new Controls{shooting=true});
            Expect(g.reload>0&&g.ammo==0,"automatic reload");
            Idle(g,90);Expect(g.ammo==16,"full after automatic reload");
            g.Start();Idle(g,60*80);
            Expect(g.mode==Mode.Loss&&g.hp==0,"standing still can lose");
            g.Act(Command.Accept);
            Expect(g.hp==100&&g.wave==1&&g.kills==0&&g.mode==Mode.Live,"retry clears stats");
            g.Act(Command.Pause);g.Act(Command.Menu);Expect(g.mode==Mode.Title,"return to title");
            foreach(var id in Enum.GetValues(typeof(Model))){
                var mesh=Models.Make((Model)id);
                Expect(mesh.Length>0&&mesh.Length%3==0,"triangles "+id);
                foreach(Vertex v in mesh)if(float.IsNaN(v.point.Sqr)||float.IsInfinity(v.point.Sqr))throw new Exception("invalid geometry");
            }
            foreach(Sfx id in Enum.GetValues(typeof(Sfx))){
                float[] data=Sounds.Samples(id);float peak=0;
                foreach(float v in data)peak=Math.Max(peak,Math.Abs(v));
                Expect(peak>.01f&&peak<1&&data.Length<Sounds.Rate,"PCM "+id);
            }
        }

        // This input driver uses the exact public control path. It has access
        // to target positions, so its results do not measure human difficulty.
        static void Complete(int fps,int difficulty,Command skill)
        {
            var g=Fresh();g.difficulty=difficulty;g.Start();
            for(int i=0;i<fps*100;i++){
                if(g.mode==Mode.Upgrade){
                    g.Act(skill);
                    if(skill==Command.Skill1)Expect(g.damage==28+7*(g.wave-1),"firepower upgrade");
                    else Expect(g.maxHp==100+25*(g.wave-1),"armour upgrade");
                }
                if(g.mode!=Mode.Live)break;
                Controls input=new Controls();
                if(g.bots.Count>0){
                    V offset=g.bots[0].p-g.Camera.p;
                    float x=M.Atan(offset.x,offset.z)-g.yaw,y=M.Atan(offset.y,offset.Flat.Length)-g.pitch;
                    float limit=3.7f/fps;
                    input.turn=M.Clamp(x,-limit,limit);input.look=M.Clamp(y,-limit,limit);
                    input.shooting=Math.Abs(x)+Math.Abs(y)<.045f;
                }
                g.Tick(1f/fps,input);
            }
            Console.WriteLine("AI {0} fps, tier {1}, {2}: {3}, {4} kills, {5:0.00}s, {6} HP",fps,difficulty,skill,g.mode,g.kills,g.time,g.hp);
            // This legacy driver never moves, uses EMP, or changes weapon.
            // Recruit remains forgiving. Elite must punish standing still.
            if(difficulty==0)Expect(g.mode==Mode.Win&&g.kills==15&&g.wave==3,"recruit can clear with rifle");
            if(difficulty==1)Expect((g.mode==Mode.Win&&g.hp<25)||(g.mode==Mode.Loss&&g.kills>=6),"stationary rifle faces pressure");
            if(difficulty==2)Expect(g.mode==Mode.Loss&&g.hp==0&&g.kills<15,"elite defeats stationary rifle");
            g.Act(Command.Restart);
            Expect(g.shots==0&&g.maxHp==100&&g.capacity==16,"reset after win");
        }
        static void Capture(GraphicsDevice gl,WindowsHud hud,Game g,string name)
        {
            var moving=new List<Piece>();
            View.Build(g,moving);gl.Begin(hud.bitmap.Width,hud.bitmap.Height,g.Camera,g.Fov);
            foreach(var p in Site.Layout())gl.Draw(p);
            foreach(var p in moving)gl.Draw(p);
            hud.Render(g,-1,-1);gl.Overlay(hud.bitmap);
            if(name!=null)gl.Screenshot(name+".png");
        }
        static void Rendering(string folder)
        {
            using(var window=new Form()){
                window.ClientSize=new Size(1600,900);
                using(var gl=new GraphicsDevice(window.Handle))
                using(var hud=new WindowsHud(1600,900)){
                    Console.WriteLine("GPU: "+gl.Driver);
                    MouseMotion raw=new MouseMotion();
                    Expect(raw.Start(window.Handle),"register foreground raw mouse");
                    raw.Drain();raw.Stop();
                    Console.WriteLine("Foreground raw mouse registration OK. VSync: "+gl.Synced);
                    Game g=Fresh();g.mission=0; Idle(g,20);
                    g.Act(Command.Options);
                    hud.Render(g,1141*1.25f,380*1.25f);
                    Expect(hud.Sliders(g,true,true,0)&&g.rules.horizontalFov==120,"FOV slider max");
                    hud.Render(g,671*1.25f,380*1.25f);
                    hud.Sliders(g,false,true,0);
                    Expect(g.rules.horizontalFov==80,"FOV drag");
                    hud.Sliders(g,false,false,1);
                    Expect(g.rules.horizontalFov==81,"FOV wheel");
                    g.Act(Command.Defaults);g.Act(Command.Pause);
                    Expect(g.mode==Mode.Title&&g.rules.horizontalFov==106,"settings close");
                    Capture(gl,hud,g,folder+"/Title");
                    hud.Render(g,210,571);Expect(hud.hover==Command.Accept,"click start");
                    g.Act(hud.hover);
                    Idle(g,28);Capture(gl,hud,g,folder+"/Outpost");
                    g.Act(Command.CameraSwitch);
                    Capture(gl,hud,g,folder+"/Shoulder");
                    g.Act(Command.CameraSwitch);
                    g.Tick(.02f,new Controls{shooting=true});
                    Capture(gl,hud,g,folder+"/Shot");
                    g.Act(Command.Pause);Capture(gl,hud,g,folder+"/Pause");
                    g.Start();
                    for(int i=0;i<60*5&&g.hp==g.maxHp;i++)g.Tick(1/60f,new Controls());
                    Expect(g.hurt>0&&g.hp==81,"first impact and attack direction");
                    Capture(gl,hud,g,folder+"/HitDirection");
                    // Isolate ammo depletion from incoming damage on this range.
                    g.Start();g.yaw=M.Pi;
                    foreach(Bot enemy in g.bots)enemy.cooldown=60;
                    for(int i=0;i<60*15&&!g.Dry;i++)g.Tick(1/60f,new Controls{shooting=true});
                    Expect(g.Dry&&!g.AllDry,"empty rifle shows swap guidance");
                    g.yaw=0;
                    Capture(gl,hud,g,folder+"/Dry");
                    g.Start();
                    CaptureMission(gl,hud,g,folder);
                    g.Start();
                    var timer=Stopwatch.StartNew();
                    for(int i=0;i<60;i++){
                        g.Tick(1/60f,new Controls{shooting=true});
                        Capture(gl,hud,g,null);gl.Present();
                    }
                    Console.WriteLine("60 hidden frames including simulation + drawing: "+timer.ElapsedMilliseconds+" ms");
                }
            }
        }
        static void CaptureMission(GraphicsDevice gl,WindowsHud hud,Game g,string folder)
        {
            var pilot=new RoutePilot(true);
            var snaps=new HashSet<string>();
            for(int tick=0;tick<60*150;tick++){
                if(g.mode==Mode.Upgrade){
                    if(g.wave==1){
                        Capture(gl,hud,g,folder+"/Upgrade");
                        hud.Render(g,452,542);Expect(hud.hover==Command.Skill1,"upgrade click");
                        hud.Render(g,1260,515);Expect(hud.hover==Command.Skill3,"third upgrade");
                    }
                    g.Act(RoutePilot.Upgrade(g.wave));
                }
                if(g.mode!=Mode.Live)break;
                g.Tick(1/60f,pilot.Input(g,1/60f));
                if(g.mode!=Mode.Live)continue;
                string shot=null;
                if(g.wave==1&&g.capture>.33f&&g.capture<.45f)shot="Capture";
                if(g.wave==2&&g.weapon==1&&g.waveTime>.28f)shot="Scatter";
                if(g.wave==3&&g.weapon==2&&g.waveTime>.4f)shot="Rail";
                if(g.wave==5&&g.waveTime>.35f)shot="Warden";
                if(g.pulseFX>.43f&&g.pulseFX<.51f)shot="Pulse";
                if(g.InDanger)shot="Danger";
                if(g.killMark>.4f&&g.wave==1)shot="Kill";
                if(shot!=null&&snaps.Add(shot))Capture(gl,hud,g,folder+"/"+shot);
            }
            Expect(g.mode==Mode.Win&&g.kills==35,"captured a real five-wave simulation");
            Capture(gl,hud,g,folder+"/Victory");
            Console.WriteLine("Captured "+String.Join(", ",snaps));
        }
        static void HostSmoke()
        {
            // Exercise the native window and keyboard event path without taking
            // focus, moving the cursor or sending any input to other programs.
            Type type=typeof(RedMesa.Desktop.Program);
            var options=BindingFlags.Instance|BindingFlags.NonPublic;
            using(var host=(Form)Activator.CreateInstance(type,true)){
                var frame=type.GetMethod("Frame",options);
                var down=type.GetMethod("OnKeyDown",options);
                var up=type.GetMethod("OnKeyUp",options);
                var game=(Game)type.GetField("game",options).GetValue(host);
                frame.Invoke(host,new object[]{.015f});
                Action<Keys> tap=delegate(Keys keyCode){
                    down.Invoke(host,new object[]{new KeyEventArgs(keyCode)});
                    up.Invoke(host,new object[]{new KeyEventArgs(keyCode)});
                };
                tap(Keys.T);Expect(game.mission==1,"Windows classic");
                tap(Keys.T);Expect(game.mission==2,"Windows endless");
                tap(Keys.T);Expect(game.mission==0,"Windows beacon");
                foreach(Keys key in new Keys[]{Keys.Enter,Keys.Escape,Keys.Tab}){
                    tap(key);
                    frame.Invoke(host,new object[]{.015f});
                    Expect(game.mode==(key==Keys.Enter?Mode.Live:key==Keys.Escape?Mode.Pause:Mode.Title),"Windows key "+key);
                    if(key!=Keys.Enter)continue;
                    var mouse=new MouseEventArgs(MouseButtons.Left,1,150,150,0);
                    type.GetMethod("OnMouseDown",options).Invoke(host,new object[]{mouse});
                    type.GetMethod("OnMouseUp",options).Invoke(host,new object[]{mouse});
                    var program=(RedMesa.Desktop.Program)host;
                    Expect(program.ConsumeTrigger(),"short click between frames is retained");
                    Expect(!program.ConsumeTrigger(),"short click does not repeat");
                    tap(Keys.D2);Expect(game.weapon==1,"Windows shotgun");
                    tap(Keys.D3);Expect(game.weapon==2,"Windows rail");
                    tap(Keys.D1);Expect(game.weapon==0,"Windows rifle");
                    tap(Keys.E);Expect(game.pulse==0&&game.pulseFX>0,"Windows EMP");
                }
                assertions+=InputChecks.Queue(host,game);
                ((WindowsHud)type.GetField("hud",options).GetValue(host)).Dispose();
            }
        }
        [STAThread] static int Main(string[] args)
        {
            try{
                Checks();CheckMouse();assertions+=InputChecks.Run();
                assertions+=WeaponChecks.Run();
                assertions+=MissionChecks.Run();
                foreach(int fps in new[]{30,60,144})for(int tier=0;tier<=2;tier++)
                    foreach(Command choice in new[]{Command.Skill1,Command.Skill2})Complete(fps,tier,choice);
                if(args.Length>0){Directory.CreateDirectory(args[0]);Rendering(args[0]);HostSmoke();}
                Console.WriteLine("PASS: "+assertions+" checks");return 0;
            }catch(Exception e){Console.WriteLine(e.ToString());return 1;}
        }
    }
}
