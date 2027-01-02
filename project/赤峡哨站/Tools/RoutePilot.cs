using System;
using System.Collections.Generic;

namespace RedMesa.Tools
{
    // Automated playtest driver. Compiled only into the development tools.
    // It can see enemy positions but plays through the normal input path.
    public sealed class RoutePilot
    {
        readonly bool demo;
        int lastWave,lastKills;
        float delay,nextRoute,swapAt,lastRail;
        V waypoint,sideStep;
        Bot selected;
        public int pulses,switches,occupied,peak;
        bool onPad;
        public RoutePilot(bool cinematic){demo=cinematic;}
        public static Command Upgrade(int wave){return wave%4==1?Command.Skill1:wave%4==2?Command.Skill3:wave%4==3?Command.Skill2:Command.Skill1;}
        static bool Clear(Game g,V a,V b)
        {
            V d=(b-a).Flat;
            return g.Wall(a.Flat+V.Y*.45f,d.Unit,d.Length+.02f,.429f)>=d.Length;
        }
        // Build a small visibility graph around the corners of the actual
        // cover objects. This exercises rotated and relocated cover as well.
        static V Route(Game g,V to)
        {
            V start=g.player.Flat;to=to.Flat;
            if(Clear(g,start,to))return to;
            var points=new List<V>{start,to};
            foreach(Piece b in g.cover)for(int i=-1;i<=1;i+=2)for(int j=-1;j<=1;j+=2){
                V p=b.pose.Point(new V(i*(b.size.x/2+.83f),0,j*(b.size.z/2+.83f))).Flat;
                if(Math.Abs(p.x)<14&&Math.Abs(p.z)<14)points.Add(p);
            }
            int n=points.Count;
            var done=new bool[n];var cost=new float[n];var first=new int[n];
            for(int i=1;i<n;i++)cost[i]=99999;
            for(int k=0;k<n;k++){
                int here=-1;
                for(int i=0;i<n;i++)if(!done[i]&&(here<0||cost[i]<cost[here]))here=i;
                if(here==1||cost[here]>90000)break;
                done[here]=true;
                for(int i=1;i<n;i++){
                    float sum=cost[here]+(points[i]-points[here]).Length;
                    if(!done[i]&&sum<cost[i]&&Clear(g,points[here],points[i])){
                        cost[i]=sum;first[i]=here==0?i:first[here];
                    }
                }
            }
            return first[1]>0?points[first[1]]:to;
        }
        static bool Visible(Game g,V eye,Bot b)
        {
            V v=b.p-eye;
            return g.Wall(eye,v.Unit,v.Length)>=v.Length-.2f;
        }
        // Estimate closest approach to a moving threat during a short step.
        // Only react to shots already in the air and committed rush attacks.
        static float Risk(V relative,V velocity,float radius,float horizon)
        {
            float t=M.Clamp(-V.Dot(relative.Flat,velocity.Flat)/Math.Max(.001f,velocity.Flat.Sqr),0,horizon);
            V hit=relative+velocity*t;
            if(hit.y>.48f||hit.y< -1.76f)return 0;
            return M.Clamp(1-hit.Flat.Sqr/(radius*radius))*(1+2*(horizon-t));
        }
        static float Threats(Game g,V walk)
        {
            V speed=walk*(g.rules.walkSpeed*(1-g.aim*.39f));
            float risk=0;
            foreach(Round b in g.rounds)
                risk+=Risk(b.pos-g.player,b.velocity-speed,.83f,.39f);
            foreach(Bot b in g.bots)if(b.lunge>0)
                risk+=Risk(b.p-g.player,b.strike*18-speed,1.39f,Math.Min(.4f,b.lunge));
            foreach(Blast strike in g.hazards){
                if(strike.remaining>1)continue;
                float distance=(strike.p-g.player-speed*Math.Min(.57f,strike.remaining)).Flat.Length;
                risk+=M.Clamp(strike.radius+.42f-distance,0,3)*2;
            }
            return risk;
        }
        V Dodge(Game g,V walk,ref Controls input)
        {
            if(g.dashing>0)return walk;
            float danger=Threats(g,walk);
            if(g.pulse>=1&&g.pulseFX<=0&&(danger>.1f||g.rounds.Count>=3||g.InDanger)){
                g.Act(Command.Pulse);pulses++;danger=Threats(g,walk);
            }
            if(danger<=.01f)return walk;
            Pose facing=g.Eye;
            float best=999,bestRisk=danger;
            V step=walk;
            for(int i=0;i<12;i++){
                float heading=g.yaw+i*M.Two/12;
                V direction=new V(M.Cos(heading),0,-M.Sin(heading));
                V dest=g.player+direction*2.1f;
                if(Math.Abs(dest.x)>Site.Limit||Math.Abs(dest.z)>Site.Limit||!Clear(g,g.player,dest))continue;
                float risk=Threats(g,direction);
                float cost=risk*10-.8f*V.Dot(direction,sideStep)-.45f*Math.Abs(V.Dot(direction,facing.r))
                    +.015f*dest.Flat.Length;
                if(cost<best){step=direction;best=cost;bestRisk=risk;}
            }
            if(bestRisk>.12f&&g.dashWait<=0)input.dash=true;
            sideStep=step;
            return step;
        }
        void ChooseGun(Game g,Bot target,float range,ref Controls input)
        {
            if(g.shots>0&&g.weapon==2&&g.flash>0)lastRail=g.time;
            if(g.AllDry){input.reload=g.EmergencyWait<=0;return;}
            if(g.reload>0)return;
            int slot=g.weapon;
            if(target==null){
                // Refill during travel, while no target is exposed.
                if(g.bots.Count==0&&g.Reserves>0){
                    if(g.ammo<g.MagSize&&g.Reserve>0){input.reload=true;return;}
                    if(g.LoadedFor(0)<g.capacity&&g.ReserveFor(0)>0)slot=0;
                }
            }else if(g.time>=swapAt||g.ammo==0){
                bool rifle=g.LoadedFor(0)>0,scatter=g.LoadedFor(1)>0,rail=g.LoadedFor(2)>0;
                bool close=range<6.2f||target.type==Model.Rusher&&range<8;
                bool precision=range>12||target.type==Model.Sniper||target.Boss;
                if(demo&&g.wave==1)precision=false;
                if(demo&&g.wave==2&&g.waveTime<1.2f)close=true;
                if(demo&&g.wave==3&&g.waveTime<1.45f)precision=true;
                if(demo&&g.weapon==2&&rail&&precision&&!close)slot=2;
                else if(close&&scatter)slot=1;
                else if(rail&&precision&&g.time-lastRail>.69f&&target.hp>g.damage*2)slot=2;
                else if(rifle)slot=0;
                else if(rail)slot=2;
                else if(g.ReserveFor(0)>0)slot=0;
                else if(g.ReserveFor(2)>0)slot=2;
                else slot=1;
            }
            if(slot!=g.weapon){
                g.Act(slot==0?Command.Skill1:slot==1?Command.Skill2:Command.Skill3);
                switches++;swapAt=g.time+(demo?1.28f:.34f);
            }
            if(g.ammo==0&&g.Reserve>0)input.reload=true;
        }
        public Controls Input(Game g,float dt)
        {
            Controls input=new Controls();
            if(g.wave!=lastWave){
                lastWave=g.wave;delay=demo?.91f:.22f;selected=null;nextRoute=0;onPad=false;swapAt=0;lastRail=-1;
                sideStep=V.Zero;
                if(demo&&g.rules.thirdPerson!=(g.wave==2||g.wave==4))g.Act(Command.CameraSwitch);
            }
            if(g.kills!=lastKills){lastKills=g.kills;delay=demo?.54f:.07f;}
            delay-=dt;
            if(g.capture>=1&&!onPad){occupied++;onPad=true;}
            peak=Math.Max(peak,g.combo);
            V eye=g.Camera.p;
            float nearest=100;
            Bot closest=null;
            foreach(Bot b in g.bots){
                if(!Visible(g,eye,b)||!Visible(g,g.player,b))continue;
                float metric=(b.p-eye).Length;
                if(b.type==Model.Rusher)metric*=.42f;
                if(b.Boss)metric*=1.55f;
                if(b==selected)metric*=.43f;
                if(metric<nearest){closest=b;nearest=metric;}
            }
            selected=closest;
            // Clear each group before advancing. Reinforcements arrive midway
            // through capture, so hold the pad until a threat forces a dodge.
            bool approaching=g.HasBeacon&&g.capture<1&&g.bots.Count==0;
            V destination=g.beacon;
            bool needMove=approaching&&(destination-g.player).Flat.Length>1.48f;
            if(closest==null&&g.bots.Count>0){
                destination=g.bots[0].p.Flat;
                needMove=true;
            }
            if(!needMove)nextRoute=0;
            if(needMove&&(g.waveTime>=nextRoute||(waypoint-g.player).Flat.Length<.28f)){
                waypoint=Route(g,destination);
                nextRoute=g.waveTime+.09f;
            }
            V walk=needMove?(waypoint-g.player).Flat.Unit:V.Zero;
            if(g.bots.Count>0)walk=Dodge(g,walk,ref input);
            else if(needMove&&g.dashWait==0&&(waypoint-g.player).Flat.Length>5.3f)input.dash=true;
            float range=closest==null?0:(closest.p-eye).Length;
            ChooseGun(g,closest,range,ref input);
            V look=closest!=null?closest.p-eye:needMove?waypoint+V.Y*1.31f-eye:
                approaching?g.beacon+V.Y*1.00f-eye:g.Eye.f;
            float angle=M.Atan(look.x,look.z)-g.yaw;
            float turn=M.Atan(M.Sin(angle),M.Cos(angle));
            float pitch=M.Atan(look.y,look.Flat.Length)-g.pitch;
            float amount=M.Exp(demo?11f:32,dt);
            float rate=dt*(demo?2.72f:6.15f);
            if(!demo||delay<.35f){
                input.turn=M.Clamp(turn*amount,-rate,rate)/g.Sensitivity;
                input.look=M.Clamp(pitch*amount,-rate*.74f,rate*.74f)/g.Sensitivity;
            }
            Pose move=new Pose(V.Zero,g.yaw+input.turn*g.Sensitivity);
            input.right=V.Dot(move.r,walk);input.forward=V.Dot(move.f,walk);
            if(closest!=null){
                float error=(float)Math.Sqrt(turn*turn+pitch*pitch);
                bool aim=g.weapon==2||g.weapon==1&&range>5;
                // Stay scoped for adjacent targets, release before a wide turn.
                bool tracking=demo&&g.aim>.58f&&error<.48f;
                input.zoom=aim&&(tracking||error<.18f&&delay<.32f)&&walk.Sqr==0&&g.reload<=0;
                input.shooting=delay<=0&&error<Math.Max(.016f,(g.weapon==1?.46f:.27f)*closest.size/range);
            }
            return input;
        }
    }
}
