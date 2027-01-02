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
        float delay,nextRoute,lastPulse=-1,swapAt;
        V waypoint;
        Bot selected;
        public int pulses,switches,occupied,peak;
        bool onPad;
        public RoutePilot(bool cinematic){demo=cinematic;}
        public static Command Upgrade(int wave){return wave%4==1?Command.Skill1:wave%4==2?Command.Skill3:wave%4==3?Command.Skill2:Command.Skill1;}
        static bool Clear(Game g,V a,V b)
        {
            V d=(b-a).Flat;
            return g.Wall(a.Flat+V.Y*.45f,d.Unit,d.Length+.02f,.52f)>=d.Length;
        }
        // Build a small visibility graph around the corners of the actual
        // cover objects. This exercises rotated and relocated cover as well.
        static V Route(Game g,V to)
        {
            V start=g.player.Flat;to=to.Flat;
            if(Clear(g,start,to))return to;
            var points=new List<V>{start,to};
            foreach(Piece b in g.cover)for(int i=-1;i<=1;i+=2)for(int j=-1;j<=1;j+=2){
                V p=b.pose.Point(new V(i*(b.size.x/2+.70f),0,j*(b.size.z/2+.70f))).Flat;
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
        public Controls Input(Game g,float dt)
        {
            Controls input=new Controls();
            if(g.wave!=lastWave){
                lastWave=g.wave;delay=demo?.85f:.25f;selected=null;nextRoute=0;onPad=false;swapAt=0;
                if(demo&&g.rules.thirdPerson!=(g.wave==2||g.wave==4))g.Act(Command.CameraSwitch);
            }
            if(g.kills!=lastKills){lastKills=g.kills;delay=demo?.47f:.07f;}
            delay-=dt;
            if(g.capture>=1&&!onPad){occupied++;onPad=true;}
            peak=Math.Max(peak,g.combo);
            V eye=g.Camera.p;
            float nearest=100;
            Bot closest=null;
            foreach(Bot b in g.bots){
                if(!Visible(g,eye,b)||!Visible(g,g.player,b))continue;
                float metric=(b.p-eye).Length;
                if(b.type==Model.Rusher)metric*=.59f;
                if(b==selected)metric*=.47f;
                if(metric<nearest){closest=b;nearest=metric;}
            }
            selected=closest;
            bool approaching=g.HasBeacon&&g.capture<1;
            V destination=g.beacon;
            bool needMove=approaching&&(destination-g.player).Flat.Length>1.13f;
            if(!approaching&&closest==null&&g.bots.Count>0){
                destination=g.bots[0].p.Flat;
                needMove=true;
            }
            if(needMove&&g.waveTime>=nextRoute){
                waypoint=Route(g,destination);
                nextRoute=g.waveTime+.09f;
            }
            V walk=needMove?(waypoint-g.player).Flat.Unit:V.Zero;
            if(g.pulse>=1&&g.time-lastPulse>1&&(g.InDanger||
                (g.bots.Count>1&&(g.waveTime>2.57f||g.rounds.Count>=2)))){
                g.Act(Command.Pulse);pulses++;lastPulse=g.time;
            }
            if(g.InDanger){
                var strike=g.hazards[0];
                V away=(g.player-strike.p).Flat;
                if(away.Sqr<.01f)away=V.X*(g.player.x<0?1:-1);
                if(strike.remaining<.82f){
                    walk=away.Unit;
                    if(g.dashWait==0)input.dash=true;
                }
            }else if(needMove&&g.waveTime>.74f&&g.waveTime<1&&g.wave>=2&&g.dashWait==0&&(waypoint-g.player).Flat.Length>5.1f)input.dash=true;
            Pose move=new Pose(V.Zero,g.yaw);
            input.right=V.Dot(move.r,walk);input.forward=V.Dot(move.f,walk);
            int slot=g.weapon;
            if(closest!=null&&g.time>=swapAt){
                float range=(closest.p-eye).Length;
                slot=range<5.9f?1:range>12?2:0;
                if(g.wave==1&&g.waveTime<2.9f)slot=0;
                if(g.wave==2&&g.waveTime<1.9f)slot=1;
                if(g.wave==3&&g.waveTime<2.6f)slot=2;
                if(closest.Boss&&range>=7)slot=2;
                if(slot!=g.weapon&&g.reload<=0){
                    g.Equip(slot);switches++;swapAt=g.time+(demo?1.16f:.45f);
                }
            }
            V look=closest!=null?closest.p-eye:(needMove?waypoint+V.Y*1.43f-eye:move.f);
            float angle=M.Atan(look.x,look.z)-g.yaw;
            float turn=M.Atan(M.Sin(angle),M.Cos(angle));
            float pitch=M.Atan(look.y,look.Flat.Length)-g.pitch;
            float amount=M.Exp(demo?10.8f:24,dt);
            float rate=dt*(demo?2.72f:6.15f);
            if(!demo||delay<.35f){
                input.turn=M.Clamp(turn*amount,-rate,rate)/g.Sensitivity;
                input.look=M.Clamp(pitch*amount,-rate*.74f,rate*.74f)/g.Sensitivity;
            }
            if(closest!=null){
                float error=Math.Abs(turn)+Math.Abs(pitch);
                input.zoom=g.weapon==2&&error<.13f&&!needMove&&delay<.28f&&g.reload<=0;
                input.shooting=delay<=0&&error<(g.weapon==1?.089f:g.weapon==2?.026f:.051f);
            }
            return input;
        }
    }
}
