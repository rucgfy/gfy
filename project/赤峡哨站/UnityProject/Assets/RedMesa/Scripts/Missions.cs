using System;
using System.Collections.Generic;
using System.IO;

namespace RedMesa
{
    public sealed class Blast
    {
        public V p;
        public float radius,remaining,duration;
    }

    public sealed partial class Game
    {
        public const float BeaconRadius=2.3f,PulseRadius=18;
        public const string RecordFile="RedMesa.records.ini";
        public int mission,score,combo,maxCombo;
        public int earlyBonus,flawlessWaves,shotPoints,shotKills;
        public bool weakKill;
        public bool recordBroken,recordWarning;
        public readonly int[] upgradeCounts=new int[3];
        public float capture,pulse,pulseFX,comboTime;
        public V beacon,pulseCenter;
        public readonly List<Blast> hazards=new List<Blast>();
        public int Reserves {get;private set;}
        public string MissionName {get{return mission==0?"信标行动":mission==1?"经典防守":"无尽挑战";}}
        public int TargetWaves {get{return mission==0?5:mission==1?3:0;}}
        public bool HasBeacon {get{return mission!=1&&wave>0&&mode!=Mode.Title&&mode!=Mode.Options;}}
        public float CaptureSeconds {get{return 2.6f+.3f*Math.Min(4,Math.Max(0,wave-1));}}
        public bool Capturing {get{return HasBeacon&&(player-beacon).Flat.Sqr<=BeaconRadius*BeaconRadius;}}
        public bool InDanger {get{
            foreach(var target in hazards)
                if((target.p-player).Flat.Sqr<=target.radius*target.radius)return true;
            return false;
        }}
        public int bestScore {get{return records[mission*3+difficulty];}}
        public string WaveName {get{
            if(wave<1)return MissionName;
            if(mission==1)return classicNames[(wave-1)%3];
            if(mission==2)return wave%5==0?"重装拦截":"无尽突围";
            return relayNames[(wave-1)%5];
        }}
        static readonly string[] classicNames={"侦察机群","交叉火力","重装守卫"};
        static readonly string[] relayNames={"点亮信标","突袭西翼","东侧火网","腹背受敌","哨站决战"};
        static readonly V[] Pads={
            new V(0,0,-3.55f),new V(-8.6f,0,-1.20f),new V(8.7f,0,1.7f),
            new V(.08f,0,3.25f),new V(1.15f,0,9.6f),new V(8.6f,0,-9.8f),
            new V(-9.2f,0,9.2f),new V(-4.2f,0,1.15f),new V(-6.7f,0,-10.6f)
        };
        int lastPad=-1,recordSlot=-1,recordAtStart;
        readonly int[] records=new int[9]; // A separate best for each mode and difficulty.
        string recordPath;
        bool flawless;
        float bombWait;
        Random routes;
        static readonly Random seeds=new Random();
        public int challengeSeed; // 0 creates a new endless route. Tests can supply a fixed route.

        public void ReadRecords(string path)
        {
            recordPath=path;
            try{
                if(!File.Exists(path))return;
                foreach(string s in File.ReadAllLines(path)){
                    string[] pair=s.Split('=');
                    int i,v;
                    if(pair.Length==2&&int.TryParse(pair[0],out i)&&int.TryParse(pair[1],out v)&&
                       i>=0&&i<records.Length&&v>=0)records[i]=v;
                }
            }catch(IOException){recordWarning=true;}catch(UnauthorizedAccessException){recordWarning=true;}
        }
        public void CommitScore()
        {
            if(recordSlot<0||score<=records[recordSlot])return;
            records[recordSlot]=score;
            if(String.IsNullOrEmpty(recordPath))return;
            try{
                string[] lines=new string[9];
                for(int i=0;i<lines.Length;i++)lines[i]=i+"="+records[i];
                File.WriteAllLines(recordPath,lines);
                recordWarning=false;
            }catch(IOException){recordWarning=true;}catch(UnauthorizedAccessException){recordWarning=true;}
        }
        void Earn(int points)
        {
            score=(int)Math.Min(int.MaxValue,(long)score+points);
            recordBroken=score>recordAtStart;
        }
        void BeginMission()
        {
            CommitScore();recordSlot=mission*3+difficulty;recordAtStart=records[recordSlot];
            score=combo=maxCombo=0;recordBroken=false;lastPad=-1;
            earlyBonus=flawlessWaves=shotPoints=shotKills=0;weakKill=false;
            Array.Clear(upgradeCounts,0,upgradeCounts.Length);
            pulse=1;routes=new Random(challengeSeed==0?seeds.Next():challengeSeed);
        }
        void BeginWave()
        {
            hazards.Clear();pulseFX=comboTime=capture=0;combo=Reserves=0;
            flawless=true;
            bombWait=mission==2?5:wave==5?3.1f:4.8f;
        }
        void FinishWave()
        {
            if(flawless)flawlessWaves++;
            Earn(200+(flawless?300:0)+(int)Math.Max(0,300-10*waveTime));
            CommitScore();
            mode=TargetWaves!=0&&wave>=TargetWaves?Mode.Win:Mode.Upgrade;
            PlaySound(Sfx.Clear);
        }
        void Eliminate(Bot target,bool weak)
        {
            kills++;bots.Remove(target);killMark=.47f;
            combo=comboTime>0?combo+1:1;maxCombo=Math.Max(combo,maxCombo);comboTime=3.5f;
            int points=target.Boss?750:target.type==Model.Sniper?150:target.type==Model.Rusher?140:100;
            Earn((points+(weak?50:0))*(100+15*Math.Min(7,combo-1))/100);
            pulse=M.Clamp(pulse+.06f);
            Burst(target.p,target.Boss?36:19);PlaySound(Sfx.Kill);
        }
        void Injure(int power,V direction)
        {
            if(dashing>0||grace>0||mode!=Mode.Live)return;
            hp=Math.Max(0,hp-power);hurt=.46f;grace=difficulty==0?.26f:.18f;hurtFrom=direction;
            combo=0;comboTime=0;flawless=false;
            PlaySound(Sfx.Hit);
            if(hp==0){mode=Mode.Loss;CommitScore();PlaySound(Sfx.Fail);}
        }
        void Pulse()
        {
            if(mode!=Mode.Live||pulse<1||pulseFX>0)return;
            pulse=0;pulseFX=.6f;pulseCenter=player;
            rounds.Clear();hazards.Clear();
            foreach(Bot b in bots)if((b.p-player).Sqr<=PulseRadius*PulseRadius){
                b.stun=b.Boss?StunSeconds*.5f:StunSeconds;
                b.cooldown=Math.Max(.58f,b.cooldown);b.lunge=0;
            }
            PlaySound(Sfx.Pulse);
        }
        void PlacePad()
        {
            int index=mission==0?wave-1:routes.Next(Pads.Length);
            // A moved crate in the Unity scene must not bury the objective.
            for(int i=0;i<Pads.Length;i++){
                int k=(i+index)%Pads.Length;
                if(k==lastPad||Wall(Pads[k]+V.Y*.45f,V.Y,1,.85f)<1)continue;
                lastPad=k;beacon=Pads[k];return;
            }
            beacon=spawn.Flat;
        }
        void Deploy(Model kind,float x,float y,float z,float delay)
        {
            Add(kind,x,y,z,delay);
            Bot b=bots[bots.Count-1];
            if(kind==Model.Rusher){
                b.size=.91f;b.hp=b.maxHp=Math.Max(1,(int)(b.hp*.9f));b.period=1.88f*EnemyTempo;
                b.cooldown=Math.Max(1.5f,b.cooldown);
            }
            if(mission==2){
                int growth=Math.Max(0,wave-1);
                b.hp=b.maxHp=(int)(b.hp*(1+growth*.12f));
                b.period*=Math.Max(.62f,1-.023f*growth);
            }
            if((b.p-player).Flat.Length<4)b.p.y+=2;
        }
        void SpawnMission()
        {
            PlacePad();
            if(mission==2){
                Reserves=Math.Min(5,1+wave/2);
                int count=Math.Min(10,3+(wave+1)/2);
                float offset=(float)routes.NextDouble()*M.Two;
                for(int i=0;i<count;i++){
                    float a=offset+M.Two*i/count;
                    int roll=routes.Next(10);
                    Model kind=i==0?Model.Scout:roll<3?Model.Rusher:roll<6?Model.Sniper:Model.Scout;
                    Deploy(kind,M.Sin(a)*10.6f,3.3f+.55f*(i%3),M.Cos(a)*8.4f+2.3f,2.4f+i*.58f);
                }
                return;
            }
            Reserves=wave==1?0:wave==2?2:3;
            if(wave==1){
                Deploy(Model.Scout,-.15f,2.12f,-.5f,2.5f);
                Deploy(Model.Scout,-6.2f,3.47f,3.2f,3.7f);
                Deploy(Model.Scout,6.75f,3.15f,5.2f,4.4f);
                Deploy(Model.Scout,2.71f,3.92f,10.1f,5.2f);
            }else if(wave==2){
                Deploy(Model.Rusher,-2.4f,2.64f,-.35f,2.45f);
                Deploy(Model.Scout,-9.2f,3.6f,6,3);
                Deploy(Model.Scout,5.3f,3.35f,3.5f,4.3f);
                Deploy(Model.Sniper,-3.35f,4.7f,10.9f,4.9f);
            }else if(wave==3){
                Deploy(Model.Sniper,6.4f,4.75f,9.7f,2.8f);
                Deploy(Model.Scout,3.45f,3.38f,-.6f,2.1f);
                Deploy(Model.Rusher,10.9f,3.5f,3,3.3f);
                Deploy(Model.Sniper,-8.1f,4.5f,7.6f,4.1f);
                Deploy(Model.Scout,-3.2f,2.75f,2.1f,5.2f);
            }else if(wave==4){
                Deploy(Model.Rusher,-7.3f,3.75f,-1.1f,2.2f);
                Deploy(Model.Rusher,6.2f,3.75f,-.8f,3.15f);
                Deploy(Model.Sniper,-6.85f,4.1f,10.5f,3.8f);
                Deploy(Model.Scout,.37f,3.06f,3,3.1f);
                Deploy(Model.Sniper,7.35f,4.87f,8.36f,4.8f);
                Deploy(Model.Scout,-10.45f,3.73f,3,5.8f);
            }else{
                Deploy(Model.Warden,0,4.54f,6.71f,2.65f);
                Deploy(Model.Rusher,-6.8f,3.08f,2.15f,2.85f);
                Deploy(Model.Scout,7.8f,3.33f,2.08f,3.66f);
                Deploy(Model.Sniper,-8.73f,4.64f,10.8f,4.72f);
                Deploy(Model.Sniper,9.55f,4.75f,9.22f,5.61f);
            }
        }
        void Reinforce()
        {
            if(mission==2){
                float phase=(float)routes.NextDouble()*M.Two;
                for(int i=0;i<Reserves;i++){
                    float a=phase+M.Two*i/Reserves;
                    V at=new V(M.Sin(a)*11,3.7f,M.Cos(a)*11);
                    if((at-player).Flat.Length<5)at=V.Mix(-at.Flat,at.Flat,.34f)+V.Y*4;
                    Model m=i==0&&wave%5==0?Model.Warden:i%3==0?Model.Rusher:i%3==1?Model.Scout:Model.Sniper;
                    Deploy(m,at.x,m==Model.Warden?5:at.y,at.z,1.7f+i*.71f);
                }
            }else if(wave==2){
                Deploy(Model.Rusher,-10.42f,3.27f,8.32f,1.8f);
                Deploy(Model.Scout,-2.47f,3.7f,4.75f,2.4f);
            }else if(wave==3){
                Deploy(Model.Rusher,1.25f,3.15f,-2.86f,1.7f);
                Deploy(Model.Scout,6.36f,3.4f,10.8f,2.31f);
                Deploy(Model.Scout,-3.45f,3.88f,5.91f,2.92f);
            }else if(wave==4){
                Deploy(Model.Rusher,2.14f,3.2f,-7.2f,1.85f);
                Deploy(Model.Rusher,-4.14f,3.44f,-8.77f,2.66f);
                Deploy(Model.Sniper,.23f,4.6f,11.96f,2.26f);
            }else{
                Deploy(Model.Rusher,-8.3f,3.88f,1.54f,1.82f);
                Deploy(Model.Rusher,8.12f,3.4f,2.65f,2.73f);
                Deploy(Model.Sniper,.91f,5.21f,-7.82f,3.33f);
            }
            Reserves=0;PlaySound(Sfx.Plasma);
        }
        void UpdateMission(float dt)
        {
            comboTime=M.Dec(comboTime,dt);if(comboTime==0)combo=0;
            pulseFX=M.Dec(pulseFX,dt);
            pulse=M.Clamp(pulse+dt*(1+upgradeCounts[2]*.5f)/18);
            if(!HasBeacon)return;
            if(capture<1&&Capturing){
                capture=M.Clamp(capture+dt/CaptureSeconds);
                if(capture>=.5f&&Reserves>0)Reinforce();
                if(capture>=1){
                    earlyBonus+=50*bots.Count;
                    Earn(450+50*bots.Count);
                    hp=Math.Min(hp+BeaconHeal,maxHp);pulse=M.Clamp(pulse+.2f);
                    PlaySound(Sfx.Capture);
                }
            }
            if(bots.Count==0)return;
            if(wave>=3||mission==2){
                bombWait-=dt;
                if(bombWait<=0){
                    float radius=wave>=5?2.48f:2.16f;
                    float delay=difficulty==0?2.02f:difficulty==2?1.28f:1.62f;
                    hazards.Add(new Blast{p=player.Flat,radius=radius,duration=delay,remaining=delay});
                    bombWait=Math.Max(3.45f,6.8f-wave*.45f);PlaySound(Sfx.Alarm);
                }
            }
            for(int i=hazards.Count-1;i>=0;i--){
                Blast danger=hazards[i];danger.remaining-=dt;
                if(danger.remaining>0)continue;
                hazards.RemoveAt(i);
                Burst(danger.p+V.Y*.35f,24);PlaySound(Sfx.Blast);
                if((player-danger.p).Flat.Sqr<=danger.radius*danger.radius)
                    Injure(difficulty==0?18:difficulty==2?41:30,V.Y);
            }
        }
        void Rush(Bot b,float dt)
        {
            // Telegraph the attack, then lock the strike vector. A sidestep
            // after the warning avoids the lunge, and cover stops it.
            if(b.lunge>0){
                float lungeStep=dt*18;
                V next=b.p+b.strike*lungeStep;
                bool blocked=Wall(b.p,b.strike,lungeStep+.01f,.16f)<=lungeStep||
                    Math.Abs(next.x)>13.75f||Math.Abs(next.z)>13.75f||next.y<.77f;
                if(!blocked)b.p=next;
                V to=player-b.p;
                bool contact=(b.p-player+V.Y*.12f).Sqr<1.26f&&Wall(b.p,to.Unit,to.Length)>=to.Length;
                if(contact)Injure((difficulty==0?14:difficulty==2?34:24)+(mission==2?wave/2:0),-b.strike);
                b.lunge=blocked||contact?0:M.Dec(b.lunge,dt);
                return;
            }
            b.cooldown-=dt;
            V toward=player-V.Y*.12f-b.p;
            if(b.cooldown<=0){
                if(toward.Length>8.5f){b.cooldown=.75f;return;}
                b.strike=toward.Unit;b.lunge=.52f;b.cooldown=b.period;
                PlaySound(Sfx.Plasma);return;
            }
            if(b.Charging)return;
            V target=player+V.Y*.44f-toward.Flat.Unit*4.3f;
            target+=V.Cross(toward.Flat.Unit,V.Y)*M.Sin(waveTime*2+b.seed)*1.16f;
            bool blockedPath=Wall(b.p,toward.Unit,toward.Length,.28f)<toward.Length;
            if(blockedPath)target=new V(player.x,3.85f,player.z);
            V move=target-b.p;
            float distance=Math.Min(move.Length,dt*(blockedPath?6.1f:5.1f));
            if(Wall(b.p,move.Unit,distance+.01f,.31f)<=distance)
                b.p+=V.Y*(dt*5.1f);
            else b.p+=move.Unit*distance;
            b.p.x=M.Clamp(b.p.x,-13.7f,13.7f);b.p.z=M.Clamp(b.p.z,-13.7f,13.7f);
        }
    }
}
