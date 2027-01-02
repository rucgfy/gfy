using System;

namespace RedMesa
{
    // HUD uses a 1280 x 720 safe area, keeping the crosshair on the camera ray
    // on wider and taller displays. Anchors: -1 left, 0 centre, 1 right.
    public abstract class Hud
    {
        public abstract void Rect(float x,float y,float w,float h,int c,float alpha=1);
        public abstract void Text(string s,float x,float y,int px,int color=0xffffff,int anchor=-1,bool bold=true,float alpha=1);
        public abstract void Line(float x,float y,float x2,float y2,float thickness,int c,float alpha=1);
        public float width=1280,height=720,mx,my;
        public Command hover;
        int drag=-1;
        const float SliderX=671,SliderWidth=470,SliderY=226,SliderGap=77;
        static readonly string[] SlidersText={"鼠标灵敏度","开镜灵敏度","水平视野   FOV  /  16:9","细瞄平滑   /   快速转身时自动减弱"};
        const int Paper=0xfff6e5,Gold=0xffb536,Cyan=0x63f6ec,Ink=0x101b2b,Red=0xff5744;
        static readonly string[] levels={"新兵","标准","精英"};
        const int Violet=0xc4aaff,Flare=0xff8053;
        static readonly int[] weaponColors={Cyan,Flare,Violet};
        static readonly string[] weaponLabels={"步枪","霰弹","狙击"};
        static readonly string[] weaponTitles={"脉冲步枪","碎星霰弹","磁轨狙击","电磁脉冲"};
        static readonly string[] weaponStyles={"持续连射","近距散射","穿透敌机","清弹并瘫痪敌机"};
        static readonly string[] keyNames={"WASD","左键","右键","R","SHIFT","空格","V","ESC","F11"};
        static readonly string[] keyActions={"移动","射击","瞄准","换弹","冲刺","跳跃","视角","暂停","全屏"};
        static readonly int[] keyWidths={65,52,52,32,67,52,32,47,48};
        static readonly string[] upgrades={"超载弹匣","应急装甲","脉冲增幅"};
        static readonly int[] upgradeColors={Gold,Cyan,Violet};
        static readonly string[] upgradeDetail={"步枪伤害 +7，弹匣容量 +3","生命上限 +25","电磁脉冲充能速度 +50%"};
        static readonly string[] upgradeExtra={"霰弹和狙击同步强化","立即回满生命","下一波开场充满能量"};
        static readonly string[] results={"击破","最高连击","命中率","弱点命中","作战用时"};
        public static string Clock(float t) { return ((int)t/60).ToString("00")+":"+((int)t%60).ToString("00"); }
        void Wash(int c,float alpha){Rect(639-width/2,359-height/2,width+2,height+2,c,alpha);}
        bool Hot(float x,float y,float w,float h,Command id)
        {
            if(mx<x||mx>=x+w||my<y||my>=y+h)return false;
            hover=id;return true;
        }
        void Emblem(float x,float y,float scale)
        {
            Line(x,y+11*scale,x+13*scale,y-11*scale,6*scale,Gold);
            Line(x+13*scale,y-11*scale,x+26*scale,y+11*scale,6*scale,Gold);
            Line(x+23*scale,y-11*scale,x+36*scale,y+11*scale,6*scale,Gold);
            Line(x+9*scale,y+8*scale,x+21*scale,y+8*scale,5*scale,Gold);
        }
        void Button(float x,float y,float w,float h,string label,string key,Command id,bool primary=false)
        {
            bool hot=Hot(x,y,w,h,id);
            int fg=primary||hot?Ink:Paper;
            Rect(x,y,w,h,primary?(hot?0xffdc78:Gold):hot?Paper:0x23354a,primary||hot?1:.96f);
            Text(label,x+22,y+h*.5f,primary?24:20,fg);
            if(key.Length>0){
                int kw=key.Length*10+14;
                Rect(x+w-kw-18,y+(h-26)/2,kw,26,fg,.15f);
                Text(key,x+w-18-kw*.5f,y+h*.5f,14,fg,0);
            }
        }
        void Key(float x,float y,float w,string name,int color,bool fill=false)
        {
            Rect(x,y-14,w,28,color,fill?1:.15f);
            Text(name,x+w/2,y,15,fill?Ink:color,0);
        }
        void Title(Game g)
        {
            for(int i=0;i<180;i++){
                float f=i/179f;
                Rect(640-width/2+i*width/240,360-height/2,width/240,height,0x07182b,.96f*(1-f*f*(3-2*f)));
            }
            Emblem(75,67,1);
            Text("RED MESA",126,66,22,Paper);
            Rect(270,55,2,22,Paper,.54f);
            Text("07   /   单人射击   2.1",290,67,16,Paper);
            bool options=Hot(812,42,166,44,Command.Options);
            Rect(812,42,166,44,Ink,options?.96f:.78f);
            Text("F2   视角设置",895,64,16,options?Gold:Paper,0);
            bool sound=Hot(990,42,135,44,Command.Sound);
            Rect(990,42,135,44,Ink,sound?.96f:.71f);
            Text(g.muted?"M   声音关":"M   声音开",1057,64,16,sound?Gold:Paper,0);
            bool quit=Hot(1136,42,85,44,Command.Quit);
            Rect(1136,42,85,44,Ink,quit?.96f:.71f);
            Text("退出",1178,64,16,quit?Gold:Paper,0);

            Text("赤峡哨站",68,179,94,Ink,-1,true,.53f);
            Text("赤峡哨站",65,172,94,Paper);
            bool mode=Hot(76,258,524,122,Command.SelectMission);
            Rect(76,258,524,122,mode?0x26425b:Ink,.93f);
            Rect(76,258,5,122,Cyan);
            Text(g.MissionName,102,294,26,Cyan);
            Text(g.TargetWaves==0?"无限波次":g.TargetWaves+" 波",238,295,17,Paper);
            for(int i=0;i<3;i++)Rect(330+21*i,293,15,4,i==g.mission?Cyan:0x526272);
            Key(447,294,30,"T",mode?Gold:Paper,mode);
            Text("切换模式",489,294,17,mode?Gold:Paper);
            string objective=g.mission==0?"进入青色圈占领信标，击破全部敌机。":
                             g.mission==1?"守住中继站，击退三波敌机，无需占领信标。":
                             "逐波占领信标，击退越来越强的敌机，挑战纪录。";
            Text(objective,102,344,18,Paper,-1,false);
            Button(76,407,295,68,"开始作战","ENTER",Command.Accept,true);
            Button(383,407,217,68,"难度  "+levels[g.difficulty],"Q",Command.Difficulty);
            Text("最佳得分",77,514,17,Gold);
            Text(g.bestScore==0?"—":g.bestScore.ToString("N0"),162,514,19,Paper);
            Text("命中红色镜头可造成双倍伤害",600,514,16,Paper,1,false,.92f);

            // Weapon roles are visible before the first round starts.
            Rect(640-width/2,562,width,height/2-201,Ink,.96f);
            Rect(76,562,84,3,Gold);
            for(int i=0;i<4;i++){
                int ix=76+271*i;
                int color=i==3?Gold:weaponColors[i];
                Key(ix,601,33,i==3?"E":(i+1).ToString(),color,true);
                Text(weaponTitles[i],ix+46,601,18,Paper);
                Text(weaponStyles[i],ix+130,601,16,color,-1,false);
            }
            Rect(76,635,1129,1,Paper,.21f);
            float x=76;
            for(int i=0;i<keyNames.Length;i++){
                Key(x,674,keyWidths[i],keyNames[i],Paper);
                Text(keyActions[i],x+keyWidths[i]+10,674,16,Paper,-1,false);
                x+=keyWidths[i]+79;
            }
        }
        void Arrow(float x,float y,float dx,float dy,float length,int color)
        {
            for(int i=-1;i<=1;i+=2){
                float tx=x-dx*length+i*dy*length*.67f,ty=y-dy*length-i*dx*length*.67f;
                Line(x,y,tx,ty,6,Ink,.79f);
                Line(x,y,tx,ty,3,color);
            }
        }
        void MarkEnemies(Game g,Pose cam,float focal)
        {
            foreach(Bot b in g.bots){
                V p=cam.Local(b.p);
                float x=p.x*focal/Math.Max(.01f,p.z),y=-p.y*focal/Math.Max(.01f,p.z);
                int c=b.stun>0?Cyan:b.type==Model.Rusher?0xff70c8:b.Charging?Gold:Red;
                if(p.z<.1f||Math.Abs(x)>608||Math.Abs(y)>311){
                    float k=M.Atan(p.x,p.z),dx=M.Sin(k),dy=-M.Cos(k);
                    if(p.z>0&&Math.Abs(y)>311&&Math.Abs(x)<=608){
                        dx=M.Clamp(x/608,-.9f,.9f);
                        dy=Math.Sign(y)*(float)Math.Sqrt(1-dx*dx);
                    }
                    Arrow(640+dx*260,360+dy*164,dx,dy,10,c);
                    continue;
                }
                if(!b.Boss&&b.type!=Model.Rusher&&b.hp==b.maxHp&&!b.Charging&&b.stun<=0)continue;
                V offset=b.p-cam.p;
                if(g.Wall(cam.p,offset.Unit,offset.Length)<offset.Length-.01f)continue;
                float w=b.Boss?128:54;
                float top=360+y-.71f*b.size*focal/p.z-10,left=640+x-w*.5f;
                if(top<112||top>561||(Math.Abs(x)<w*.5f+24&&Math.Abs(top-360)<43))continue;
                Rect(left-2,top-2,w+4,9,Ink,.85f); Rect(left,top,w*b.hp/b.maxHp,5,c);
                if(b.Boss||b.stun>0||b.type==Model.Rusher){
                    Rect(left-2,top-25,w+4,23,Ink,.85f);
                    bool enraged=g.mission!=1&&b.Boss&&b.hp*2<=b.maxHp;
                    Text(b.stun>0?"瘫痪":enraged?"重装守卫 · 狂暴":b.Boss?"重装守卫":"冲锋",640+x,top-14,14,b.stun>0?Cyan:enraged?Flare:Paper,0);
                }
            }
        }
        void BeaconGuide(Game g,Pose cam,float focal)
        {
            if(!g.HasBeacon||g.capture>=1||g.Capturing)return;
            // Project the base rather than the top of the hologram. When the
            // marker leaves the safe area point around the player, even behind.
            V relative=cam.Local(g.beacon+V.Y*.19f);
            float x=relative.x*focal/Math.Max(.01f,relative.z),y=-relative.y*focal/Math.Max(.01f,relative.z);
            float dx=0,dy=1;
            bool outside=relative.z<=.1f||Math.Abs(x)>548||y< -181||y>166;
            V flat=(g.beacon-g.player).Flat;
            if(outside){
                float side=V.Dot(flat,cam.r),ahead=V.Dot(flat,cam.f.Flat.Unit);
                float angle=M.Atan(side,ahead);
                dx=M.Sin(angle);dy=-M.Cos(angle);
                if(relative.z>.1f&&Math.Abs(x)<=548&&y< -181){dx=0;dy=-1;}
                // When the ring is below the image, indicate ground travel.
                x=dx*527;y=dy*165;
            }else{
                if(Math.Abs(x)<103&&Math.Abs(y)<116)y=y>=0?119:-85;
                y-=29;
            }
            // Keep the rail sight, hit confirmation and reload bar clear.
            if(g.aim>.5f&&x*x+y*y<240*240){
                if(!outside)return;
                x=dx<0?-261:261;
            }
            if(Math.Abs(x)<118&&y>33&&y<167&&(g.reload>0||g.killMark>0)){
                x=x>0?128:-128;
                if(!outside){dx=x>0?-.94f:.94f;dy=.34f;}
            }
            x+=640;y+=360;
            Rect(x-38,y-15,76,30,Ink,.92f);
            for(int s=-1;s<=1;s+=2){
                Line(x-28,y,x-21,y+7*s,2,Cyan);
                Line(x-21,y+7*s,x-14,y,2,Cyan);
            }
            Text(Math.Round(flat.Length)+" m",x+10,y,15,Cyan,0);
            float gap=25+24*Math.Abs(dx);
            Arrow(x+dx*gap,y+dy*gap,dx,dy,10,Cyan);
        }
        void Cross(Game g)
        {
            if(g.hurt>0&&g.hurtFrom.Flat.Sqr>.001f){
                float angle=M.Atan(g.hurtFrom.x,g.hurtFrom.z)-g.yaw;
                float opacity=M.Clamp(g.hurt*5);
                for(int i=-6;i<6;i++){
                    float a=angle+i*.052f,b=a+.054f;
                    float x=640+101*M.Sin(a),y=360-101*M.Cos(a);
                    float x2=640+101*M.Sin(b),y2=360-101*M.Cos(b);
                    Line(x,y,x2,y2,9,Ink,.72f*opacity);
                    Line(x,y,x2,y2,6,Red,opacity);
                }
            }
            int tint=weaponColors[g.weapon];
            float space=g.weapon==1?17+g.kick*9-g.aim*8:g.weapon==2?8+g.kick*6-g.aim*2:6+g.kick*6-g.aim*3;
            for(int x=-1;x<=1;x+=2)for(int y=-1;y<=1;y+=2){
                float dx=x==y?x:0,dy=x!=y?y:0;
                if(g.weapon==1){
                    float a=640+x*space,b=360+y*space;
                    Line(a,b,a-x*8,b,4,Ink,.84f);Line(a,b,a,b-y*8,4,Ink,.84f);
                    Line(a,b,a-x*8,b,2,Paper);Line(a,b,a,b-y*8,2,Paper);
                }else{
                    int length=g.weapon==2?13:8;
                    Line(640+dx*space,360+dy*space,640+dx*(space+length+1),360+dy*(space+length+1),4,Ink,.84f);
                    Line(640+dx*space,360+dy*space,640+dx*(space+length),360+dy*(space+length),2,0xffffff);
                }
                if(g.hitMark>0||g.killMark>.24f){
                    int col=g.killMark>.24f?Red:g.weakHit?Gold:Paper;
                    Line(640+x*7,360+y*7,640+x*14,360+y*14,3,col);
                }
            }
            Rect(637.5f,357.5f,5,5,Ink);Rect(638.5f,358.5f,3,3,tint);
            if(g.killMark>0){
                string label=g.shotKills>1?"一枪 "+g.shotKills+" 架":g.weakKill?"弱点击破":"击破";
                Rect(559,406,162,29,Ink,.85f);
                Text(label+"   +"+g.shotPoints,640,420,16,g.weakKill||g.shotKills>1?Gold:Paper,0);
            }
        }
        void Mission(Game g)
        {
            Rect(31,26,287,82,Ink,.90f);Rect(31,26,5,82,Gold);
            string wave=g.TargetWaves>0?g.wave+" / "+g.TargetWaves:g.wave.ToString();
            Text("第 "+wave+" 波",52,50,19,Gold);
            Text(g.WaveName,298,50,g.WaveName.Length<=8?17:14,Paper,1);
            Rect(52,68,245,1,Paper,.14f);
            Text("敌机  "+g.bots.Count,52,87,16,Paper);
            Text("得分  "+g.score.ToString("N0"),298,87,17,Paper,1);
            if(g.combo>1&&g.comboTime>0){
                Rect(31,115,135,36,Ink,.9f);
                Text(g.combo+"  连击",98,131,17,Gold,0);
                Rect(31,148,135*M.Clamp(g.comboTime/3.5f),3,Gold);
            }
            Rect(971,26,276,43,Ink,.83f);Text(Clock(g.time),989,47,18,Paper);
            Text(g.rules.thirdPerson?"V  越肩":"V  第一人称",1100,47,14,Cyan,0);
            Text("ESC  设置",1231,47,14,Paper,1);
            if(g.HasBeacon){
                bool done=g.capture>=1;
                Rect(481,26,318,50,Ink,.92f);
                string message=done?(g.bots.Count==0?"区域安全":"信标已占领，清除剩余敌机"):
                    g.Capturing?"保持占领   "+((1-g.capture)*g.CaptureSeconds).ToString("0.0")+" 秒":
                    g.bots.Count==0?"前往青色圈占领信标":"进入青色圈占领信标";
                Text(message,500,48,17,done?Cyan:Paper);
                Text((int)(100*M.Clamp(g.capture))+"%",780,48,17,Cyan,1);
                Rect(481,71,318,5,0x445763);
                Rect(481,71,318*M.Clamp(g.capture),5,Cyan);
                if(g.Reserves>0){
                    Rect(639,69,2,9,Gold);
                    Rect(522,81,236,31,Ink,.86f);
                    Text("占领过半时，敌方增援 "+g.Reserves+" 架",640,96,15,Gold,0);
                }else if(g.Capturing&&!done){
                    Rect(514,81,252,31,Ink,.86f);
                    Text(g.bots.Count==0?"占领后恢复 "+g.BeaconHeal+" 生命与 20% 能量":
                         "抢占加分  +"+(50*g.bots.Count)+"   /   每架敌机 +50",640,96,15,Cyan,0);
                }
            }else if(g.waveTime<2.6f){
                Rect(511,26,258,43,Ink,.87f);
                Text("击破全部敌机",640,47,18,Paper,0);
            }
            if(g.InDanger){
                float seconds=999;
                foreach(Blast h in g.hazards){
                    if((h.p-g.player).Flat.Sqr<=h.radius*h.radius)seconds=Math.Min(seconds,h.remaining);
                }
                Rect(484,120,312,43,0x931c28,.97f);
                Rect(484,120,5,43,0xff9951);
                Text(seconds<999?"空袭  "+Math.Max(0,seconds).ToString("0.0")+" 秒":"空袭警告",500,141,17,Paper);
                Text(g.pulse>=1?"按 E 解除空袭":"立即离开红圈",780,141,17,0xffe383,1);
            }
        }
        void Loadout(Game g)
        {
            Rect(31,568,293,67,Ink,.91f);
            int health=g.hp<=g.maxHp*.3f?Red:Cyan;
            Rect(50,590,21,7,health);Rect(57,583,7,21,health);
            Text(g.hp.ToString(),82,593,30,Paper);
            Text("/  "+g.maxHp,304,595,16,Paper,1,false,.85f);
            Rect(50,614,254,9,Paper,.17f);Rect(50,614,254f*g.hp/g.maxHp,9,health);
            for(int j=1;j<10;j++)Rect(50+j*25.4f,614,2,9,Ink,.85f);

            Rect(31,641,135,50,Ink,.9f);
            Text("SHIFT",45,664,14,Paper);
            Text(g.dashWait>0?g.dashWait.ToString("0.0")+" s":"冲刺",152,664,15,g.dashWait>0?Paper:Cyan,1);
            Rect(31,687,135*(1-g.dashWait/2.6f),4,Cyan);
            bool ready=g.pulse>=1;
            Rect(172,641,152,50,Ink,.93f);
            Key(183,664,27,"E",Gold,ready);
            Text(ready?"脉冲就绪":g.pulseFX>0?"已释放":"EMP  "+(int)(100*g.pulse)+"%",265,664,15,ready?Gold:Paper,0);
            Rect(172,687,152*M.Clamp(g.pulse),4,Gold);

            int tint=weaponColors[g.weapon];
            Rect(976,568,271,76,Ink,.92f);
            Rect(1242,568,5,76,tint);
            Text(g.WeaponName,992,592,17,tint);
            Text(g.Reserve==0?"备弹耗尽":"R  换弹",992,620,14,g.Reserve==0?Flare:Paper,-1,false,.94f);
            Text(g.ammo.ToString("00"),1134,605,34,g.ammo<=Math.Max(1,g.MagSize/5)?Gold:Paper,1);
            Rect(1149,583,1,45,Paper,.28f);
            Text("备弹",1189,592,13,Paper,0,false,.87f);
            Text(g.Reserve.ToString("00"),1189,617,21,g.Reserve>0?tint:Flare,0);
            for(int j=0;j<3;j++){
                int x=976+92*j;
                bool selected=j==g.weapon;
                Rect(x,651,87,40,selected?tint:Ink,selected?1:.86f);
                bool empty=g.LoadedFor(j)+g.ReserveFor(j)==0;
                Text((j+1)+"  "+(empty?"空":weaponLabels[j]),x+43.5f,671,15,selected?Ink:empty?Flare:Paper,0);
            }
            if(g.Dry&&(g.bots.Count>0||g.Reserves>0)){
                string notice=g.EmergencyWait>0?"应急补给   "+g.EmergencyWait.ToString("0.0")+" 秒   /   步枪 +"+g.EmergencyRounds:
                    g.AllDry?"按 R 呼叫应急补给":"弹药耗尽，滚轮或数字键换枪";
                Rect(502,463,276,40,Ink,.94f);
                Text(notice,640,482,17,Gold,0);
            }else if(g.reload>0&&g.ReloadTime>0){
                Rect(567,463,146,41,Ink,.86f);Text("换弹中",640,482,17,Paper,0);
                Rect(567,501,146*M.Clamp(1-g.reload/g.ReloadTime),3,tint);
            }
            if(g.wave==1&&g.waveTime<7&&g.aim<.28f){
                string hint=g.waveTime<3.5f?"用数字键 1 / 2 / 3 或鼠标滚轮换枪":"按 E 清弹、解除空袭并瘫痪附近敌机";
                Rect(455,651,370,40,Ink,.82f);
                Text(hint,640,671,16,Paper,0);
            }
        }
        void Live(Game g)
        {
            Pose cam=g.Camera;
            float focal=height/(2*M.Tan(g.Fov*M.Deg/2));
            MarkEnemies(g,cam,focal);
            BeaconGuide(g,cam,focal);
            if(g.hurt>0||g.dashing>0||g.pulseFX>0){
                bool hurt=g.hurt>0;
                int c=hurt?0xfb281b:Cyan;
                for(int i=0;i<14;i++){
                    float alpha=(1-i/14f)*(hurt?g.hurt:Math.Max(g.dashing,g.pulseFX*.48f));
                    Rect(640-width/2+i*6,360-height/2,6,height,c,alpha);
                    Rect(640+width/2-6-i*6,360-height/2,6,height,c,alpha);
                    Rect(640-width/2,360-height/2+i*4,width,4,c,alpha);
                    Rect(640-width/2,360+height/2-4-i*4,width,4,c,alpha);
                }
            }
            Mission(g);Loadout(g);Cross(g);
        }
        public bool Sliders(Game g,bool down,bool held,int wheel)
        {
            if(!g.Panel){drag=-1;return false;}
            if(!held&&drag>=0){
                drag=-1;
                if(g.savePreferences!=null)g.savePreferences();
            }
            if(down||wheel!=0){
                int row=(int)Math.Round((my-SliderY)/SliderGap);
                if(row>=0&&row<4&&Math.Abs(my-SliderY-row*SliderGap)<26&&
                   mx>=SliderX-14&&mx<=SliderX+SliderWidth+14){
                    if(wheel!=0){
                        CameraControls.Adjust(g.rules,row,0,wheel);
                        if(g.savePreferences!=null)g.savePreferences();
                        return true;
                    }
                    drag=row;
                }
            }
            if(drag<0)return false;
            CameraControls.Adjust(g.rules,drag,(mx-SliderX)/SliderWidth,0);
            return true;
        }
        void CameraPanel(Game g)
        {
            bool paused=g.mode==Mode.Pause;
            Wash(0x061528,.42f);
            Rect(81,91,442,538,Ink,.92f);
            Rect(81,91,70,5,Gold);
            Emblem(125,154,1);Text("RED MESA   /   07",184,154,18,Gold);
            Text(paused?"作战暂停":"视角设置",119,222,46,Paper);
            Text(paused?"第 "+g.wave+" 波    /    击破 "+g.kills+"    /    "+Clock(g.time):"拖动滑块或滚动鼠标滚轮微调",122,283,18,Paper,-1,false);
            Button(121,343,361,67,paused?"继续作战":"返回标题","ESC",Command.Accept,true);
            if(paused){
                Button(121,424,361,58,"重新开始","R",Command.Restart);
                Button(121,495,361,58,"返回标题","TAB",Command.Menu);
            }else{
                Text("灵敏度越低，瞄准小目标越容易。",123,459,17,Paper,-1,false);
                Text("平滑设为 0 可直接跟随鼠标。",123,499,17,Paper,-1,false);
            }
            Text(g.muted?"M   开启声音":"M   关闭声音",121,592,16,Paper,-1,false,.8f);
#if !UNITY_5_3_OR_NEWER
            Text("F3   帧时间与输入",478,592,16,Cyan,1,false,.94f);
#endif
            Rect(624,91,565,538,Ink,.95f);
            Rect(624,91,70,5,Cyan);
            Text("镜头与操作",671,138,23,Paper);
            Text(g.saveWarning?"保存失败，本局有效":"自动保存",1143,138,15,g.saveWarning?Red:Cyan,1,false);
            for(int i=0;i<4;i++){
                float y=SliderY+i*SliderGap;
                float fill=SliderWidth*CameraControls.Fraction(g.rules,i);
                bool hot=drag==i||(mx>SliderX-14&&mx<SliderX+SliderWidth+14&&Math.Abs(my-y)<26);
                int color=hot?Gold:Cyan;
                float value=CameraControls.Value(g.rules,i);
                string s=i==0?value.ToString("0.00")+" ×":i==1?Math.Round(value*100)+" %":i==2?value.ToString("0")+"°":value==0?"关闭":value.ToString("0")+" ms";
                Text(SlidersText[i],SliderX,y-27,17,Paper);
                Text(s,SliderX+SliderWidth,y-27,18,color,1);
                Rect(SliderX,y-3,SliderWidth,6,0x415268);
                Rect(SliderX,y-3,fill,6,color);
                Rect(SliderX+fill-5,y-10,10,20,Paper);
            }
            Button(671,498,290,55,g.rules.thirdPerson?"越肩视角":"第一人称","V",Command.CameraSwitch);
            Button(974,498,168,55,"恢复默认","",Command.Defaults);
            Text("拖动或滚轮微调    /    战斗中按 V 切换视角",671,590,16,Paper,-1,false,.8f);
        }
        void Upgrade(Game g)
        {
            Text("WAVE   "+g.wave.ToString("00")+"    /    CLEAR",640,116,18,Gold,0);
            Text("选择强化",640,175,48,Paper,0);
            Text("下一波恢复 "+g.WaveHeal+" 点生命，补满弹匣和备弹",640,236,19,Paper,0,false);
            for(int i=0;i<3;i++){
                int x=92+372*i;
                Command c=i==0?Command.Skill1:i==1?Command.Skill2:Command.Skill3;
                bool hot=Hot(x,300,352,228,c);
                int color=upgradeColors[i];
                Rect(x,300,352,228,hot?0x29445a:Ink,.97f);
                Rect(x,300,352,hot?8:5,color);
                Key(x+24,353,36,(i+1).ToString(),color,true);
                Text(upgrades[i],x+75,352,25,color);
                Text("Lv. "+g.upgradeCounts[i],x+327,354,16,Paper,1,true,.79f);
                Text(upgradeDetail[i],x+24,409,18,Paper);
                Text(upgradeExtra[i],x+24,443,16,Paper,-1,false,.85f);
                Rect(x+24,473,303,1,Paper,.17f);
                Text(hot?"点击选择":"按 "+(i+1)+" 选择",x+24,499,15,hot?color:Paper,-1,true,hot?1:.76f);
                Arrow(x+321,499,1,0,8,color);
            }
            Text("得分  "+g.score.ToString("N0")+"     /     击破  "+g.kills+"     /     最高连击  "+g.maxCombo,640,564,17,Paper,0);
            BonusLine(g,602);
            Text("ESC  返回标题",640,648,15,Paper,0,false,.82f);
        }
        void BonusLine(Game g,float y)
        {
            string bonus="无伤通过 "+g.flawlessWaves+" 波   +"+(300*g.flawlessWaves).ToString("N0");
            if(g.mission!=1)bonus+="      /      抢占奖励   +"+g.earlyBonus.ToString("N0");
            Text(bonus,640,y,16,Cyan,0);
        }
        void Report(Game g)
        {
            bool win=g.mode==Mode.Win;
            int accent=win?Gold:Red;
            Text(g.MissionName+"   /   "+levels[g.difficulty]+"   /   第 "+g.wave+" 波",640,91,19,accent,0);
            Text(win?"哨站守住了":g.mission==2?"挑战结束":"哨站失守",640,151,48,Paper,0);
            Rect(232,214,816,237,Ink,.93f);
            Rect(232,214,816,4,accent);
            Text("本局得分",278,256,16,Paper);
            Text(g.score.ToString("N0"),276,298,39,Gold);
            Text(g.recordWarning?"成绩未保存":g.recordBroken?"新纪录":"最佳得分",996,256,16,g.recordWarning?Red:Cyan,1);
            Text(g.bestScore.ToString("N0"),996,298,35,Paper,1);
            Rect(275,337,728,1,Paper,.19f);
            string[] values={g.kills.ToString(),g.maxCombo.ToString(),g.Accuracy+"%",g.criticals.ToString(),Clock(g.time)};
            for(int i=0;i<5;i++){
                int x=333+154*i;
                Text(results[i],x,364,15,Paper,0,false,.79f);
                Text(values[i],x,396,20,Paper,0);
            }
            BonusLine(g,429);
            Button(434,466,412,65,"再战一次","ENTER",Command.Accept,true);
            Button(434,543,412,54,"返回标题","TAB",Command.Menu);
            Text("M  "+(g.muted?"开启":"关闭")+"声音",640,646,15,Paper,0,false,.8f);
        }
        public void Paint(Game g)
        {
            hover=Command.None;
            if(g.Panel){CameraPanel(g);return;}
            drag=-1;
            if(g.mode==Mode.Title){Title(g);return;}
            if(g.mode==Mode.Live){Live(g);return;}
            Wash(0x091323,.72f);
            if(g.mode==Mode.Upgrade)Upgrade(g);else Report(g);
        }
    }
}
