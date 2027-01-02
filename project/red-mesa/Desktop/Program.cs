using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Windows.Forms;
using System.Runtime.InteropServices;
using System.Threading;

namespace RedMesa.Desktop
{
    sealed class Program : Form
    {
        [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
        [DllImport("winmm.dll")] static extern int timeBeginPeriod(int period);
        [DllImport("winmm.dll")] static extern int timeEndPeriod(int period);
        readonly List<Piece> layout=RedMesa.Site.Layout();
        readonly List<Piece> dynamicParts=new List<Piece>(160);
        readonly HashSet<Keys> keys=new HashSet<Keys>();
        readonly MouseMotion motion=new MouseMotion();
        readonly FrameStats stats=new FrameStats();
        bool diagnostic;
        readonly Game game;
        WindowsHud hud;
        GraphicsDevice device;
        WindowsSounds sounds;
        bool locked,fire,pressedFire,scope,jump,reload,dash,full,active,raw;
        Rectangle savedBounds;
        protected override CreateParams CreateParams {
            get {CreateParams p=base.CreateParams;p.ClassStyle|=32;return p;}
        }
        Program()
        {
            Text="赤峡哨站  /  RED MESA   ·   信标行动 2.1";
            StartPosition=FormStartPosition.CenterScreen;
            AutoScaleMode=AutoScaleMode.None; KeyPreview=true;
            int width=Math.Min(1536,Math.Min(Screen.PrimaryScreen.WorkingArea.Width-48,
                (Screen.PrimaryScreen.WorkingArea.Height-88)*16/9));
            ClientSize=new Size(width,width*9/16);
            MinimumSize=new Size(800,480);
            SetStyle(ControlStyles.Opaque|ControlStyles.AllPaintingInWmPaint|ControlStyles.UserPaint,true);
            game=new Game(new Rules(),layout,RedMesa.Site.Start,0);
            game.ReadRecords(System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory,Game.RecordFile));
            string prefs=System.IO.Path.Combine(AppDomain.CurrentDomain.BaseDirectory,CameraControls.FileName);
            game.saveWarning=!CameraControls.Load(game.rules,prefs);
            game.savePreferences=delegate{game.saveWarning=!CameraControls.Save(game.rules,prefs);};
            if(System.Reflection.Assembly.GetEntryAssembly()!=null)
                Icon=Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        }
        protected override void OnHandleDestroyed(EventArgs e)
        {
            LockCursor(false);
            if(device!=null){ device.Dispose();device=null; }
            base.OnHandleDestroyed(e);
        }
        protected override void WndProc(ref Message message)
        {
            if(message.Msg==0x00ff&&locked&&active)motion.Read(message.LParam);
            // Relative movement came through raw input. Keep legacy buttons
            // and wheel events for WinForms, skip duplicate mouse moves.
            if(message.Msg==0x0200&&locked&&active&&motion.Active)return;
            base.WndProc(ref message);
        }
        protected override void OnResize(EventArgs e)
        {
            base.OnResize(e);
            if(locked&&WindowState!=FormWindowState.Minimized)Cursor.Clip=RectangleToScreen(ClientRectangle);
        }
        protected override void OnActivated(EventArgs e) {base.OnActivated(e);active=true;}
        protected override void OnDeactivate(EventArgs e)
        {
            active=false;
            if(game!=null&&game.mode==Mode.Live)game.Act(Command.Pause);
            LockCursor(false);keys.Clear();fire=pressedFire=scope=jump=reload=dash=false;
            base.OnDeactivate(e);
        }
        protected override void OnFormClosing(FormClosingEventArgs e)
        {
            if(game!=null)game.CommitScore();
            if(game!=null&&game.Panel)game.savePreferences();
            LockCursor(false);base.OnFormClosing(e);
        }
        void LockCursor(bool capture)
        {
            if(capture==locked)return;
            locked=capture;
            stats.Reset();
            fire=pressedFire=scope=jump=dash=reload=false;
            if(capture){
                Cursor.Hide();
                Cursor.Position=Centre();
                Cursor.Clip=RectangleToScreen(ClientRectangle);
                raw=!SystemInformation.TerminalServerSession&&motion.Start(Handle);
            }else{
                motion.Stop();
                Cursor.Clip=Rectangle.Empty;
                if(active&&IsHandleCreated)Cursor.Position=Centre();
                Cursor.Show();
            }
        }
        Point Centre(){return PointToScreen(new Point(ClientSize.Width/2,ClientSize.Height/2));}
        void Fullscreen()
        {
            if(full){
                FormBorderStyle=FormBorderStyle.Sizable;
                Bounds=savedBounds;
            }else{
                if(WindowState==FormWindowState.Maximized)WindowState=FormWindowState.Normal;
                savedBounds=Bounds;
                var area=Screen.FromControl(this).Bounds;
                FormBorderStyle=FormBorderStyle.None;Bounds=area;
            }
            full=!full;
            if(locked){Cursor.Clip=RectangleToScreen(ClientRectangle);Cursor.Position=Centre();}
        }
        protected override bool IsInputKey(Keys keyData)
        { return (keyData&Keys.KeyCode)==Keys.Tab||base.IsInputKey(keyData); }
        protected override void OnKeyDown(KeyEventArgs e)
        {
            if(!keys.Add(e.KeyCode))return;
            switch(e.KeyCode){
                case Keys.Escape:game.Act(Command.Pause);break;
                case Keys.Enter:game.Act(Command.Accept);break;
                case Keys.Q:game.Act(Command.Difficulty);break;
                case Keys.T:game.Act(Command.SelectMission);break;
                case Keys.E:game.Act(Command.Pulse);break;
                case Keys.F2:game.Act(Command.Options);break;
                case Keys.F3:diagnostic=!diagnostic;stats.Reset();break;
                case Keys.V:game.Act(Command.CameraSwitch);break;
                case Keys.F11:Fullscreen();break;
                case Keys.M:game.Act(Command.Sound);break;
                case Keys.Tab:game.Act(Command.Menu);break;
                case Keys.NumPad1:case Keys.D1:game.Act(Command.Skill1);break;
                case Keys.NumPad2:case Keys.D2:game.Act(Command.Skill2);break;
                case Keys.NumPad3:case Keys.D3:game.Act(Command.Skill3);break;
                case Keys.R:
                    if(game.mode==Mode.Pause)game.Act(Command.Restart);
                    else if(game.mode==Mode.Live)reload=true;break;
                case Keys.ShiftKey:if(game.mode==Mode.Live)dash=true;break;
                case Keys.Space:if(game.mode==Mode.Live)jump=true;break;
            }
            base.OnKeyDown(e);
        }
        protected override void OnKeyUp(KeyEventArgs e) {keys.Remove(e.KeyCode);base.OnKeyUp(e);}
        protected override void OnMouseDown(MouseEventArgs e)
        {
            base.OnMouseDown(e);
            if(game.mode!=Mode.Live){
                if(e.Button==MouseButtons.Left&&hud!=null){
                    hud.Render(game,e.X*hud.bitmap.Width/(float)ClientSize.Width,e.Y*hud.bitmap.Height/(float)ClientSize.Height);
                    if(!hud.Sliders(game,true,true,0))game.Act(hud.hover);
                    LockCursor(active&&game.mode==Mode.Live);
                }
                return;
            }
            if(e.Button==MouseButtons.Left)fire=pressedFire=true;
            if(e.Button==MouseButtons.Right)scope=true;
        }
        protected override void OnMouseUp(MouseEventArgs e)
        {
            if(hud!=null&&game.Panel&&e.Button==MouseButtons.Left)hud.Sliders(game,false,false,0);
            if(e.Button==MouseButtons.Left)fire=false;
            if(e.Button==MouseButtons.Right)scope=false;
            base.OnMouseUp(e);
        }
        protected override void OnMouseWheel(MouseEventArgs e)
        {
            if(locked&&game.mode==Mode.Live&&e.Delta!=0)game.Act(e.Delta>0?Command.PrevWeapon:Command.NextWeapon);
            if(game.Panel&&hud!=null)hud.Sliders(game,false,false,Math.Sign(e.Delta));
            base.OnMouseWheel(e);
        }
        // A complete press and release can occur between two presentations.
        internal bool ConsumeTrigger()
        {
            bool request=fire||pressedFire;
            pressedFire=false;
            return request;
        }
        float Key(Keys k){return keys.Contains(k)?1:0;}
        void Frame(float dt)
        {
            if(game.quit){Close();return;}
            int w=ClientSize.Width,h=ClientSize.Height;
            if(w<1||h<1||WindowState==FormWindowState.Minimized)return;
            if(device==null)device=new GraphicsDevice(Handle);
            LockCursor(game.mode==Mode.Live&&active);
            if(locked)raw=motion.Active;
            Point mouse=locked&&raw?Point.Empty:PointToClient(Cursor.Position);
            Controls input=new Controls();
            if(locked){
                input.forward=Key(Keys.W)-Key(Keys.S);input.right=Key(Keys.D)-Key(Keys.A);
                if(raw){
                    V delta=motion.Consume();
                    input.turn=delta.x;input.look=delta.y;
                }else{
                    // Fallback for absolute pointing devices and remote desktops.
                    input.turn=(mouse.X-w/2)*CameraControls.RadiansPerCount;
                    input.look=(h/2-mouse.Y)*CameraControls.RadiansPerCount;
                    if(mouse.X!=w/2||mouse.Y!=h/2)Cursor.Position=Centre();
                }
                input.shooting=ConsumeTrigger();input.zoom=scope;input.reload=reload;input.dash=dash;input.jump=jump;
                jump=reload=dash=false;
            }
            game.Tick(dt,input);
            LockCursor(game.mode==Mode.Live&&active);
            View.Build(game,dynamicParts);
            device.Begin(w,h,game.Camera,game.Fov);
            foreach(Piece p in layout)device.Draw(p);
            foreach(Piece p in dynamicParts)device.Draw(p);
            // Avoid uploading a 4K alpha texture every frame on high-DPI screens.
            float k=Math.Min(1,Math.Min(1280f/w,800f/h));
            int uiW=(int)Math.Round(w*k),uiH=(int)Math.Round(h*k);
            if(hud==null||hud.bitmap.Width!=uiW||hud.bitmap.Height!=uiH){
                if(hud!=null)hud.Dispose();
                hud=new WindowsHud(uiW,uiH);
            }
            hud.Render(game,mouse.X*k,mouse.Y*k);
            if(diagnostic&&locked){
                hud.Rect(971,74,276,34,0x101b2b,.92f);
                hud.Text(stats.Sample(dt,raw,raw?motion.LastPackets:0),1109,91,14,0x63f6ec,0,true,1);
            }
            if(game.Panel)hud.Sliders(game,false,(MouseButtons&MouseButtons.Left)!=0,0);
            if(!locked)Cursor=hud.hover==Command.None?Cursors.Default:Cursors.Hand;
            device.Overlay(hud.bitmap);device.Present();
        }
        void Run()
        {
            Show();Activate();
            sounds=new WindowsSounds();game.sound=sounds.Play;
            var clock=Stopwatch.StartNew();
            double previous=0,next=0;
            try{
                timeBeginPeriod(1);
                while(!IsDisposed&&Visible){
                    if(locked){
                        if(!FramePump.Poll(motion)){Close();break;}
                    }else Application.DoEvents();
                    if(IsDisposed||!Visible)break;
                    double now=clock.Elapsed.TotalSeconds;
                    float dt=(float)(now-previous);
                    double period=active?(game.mode==Mode.Live?(device!=null&&device.Synced?0:1.0/165):1.0/60):.125;
                    if(now<next){
                        if(next-now>.0016)Thread.Sleep(1);
                        else Thread.Yield();
                        continue;
                    }
                    // Use a stable timeline, avoiding an extra millisecond of
                    // sleep each frame. VSync controls pacing when available.
                    next=period==0||now-next>period?now+period:next+period;
                    previous=now;Frame(dt);
                }
            }finally{
                LockCursor(false);timeEndPeriod(1);
                if(hud!=null)hud.Dispose();
                sounds.Dispose();
            }
        }
        [STAThread] static void Main()
        {
            SetProcessDPIAware();Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            try{using(var window=new Program())window.Run();}
            catch(Exception e){MessageBox.Show("无法启动试玩版。请检查显卡驱动。\n"+e.Message,"赤峡哨站");}
        }
    }
}
