using System;
using System.Collections.Generic;

namespace RedMesa
{
    [Serializable]
    public sealed class Rules
    {
        public int maxHealth=100;
        public int magazine=16;
        public int shotDamage=28;
        public int scoutHealth=140;
        public float walkSpeed=5.7f;
        public float fireInterval=.107f;
        public float reloadSeconds=1.32f;
        public float mouseSensitivity=CameraControls.DefaultSens;
        public float zoomSensitivity=CameraControls.DefaultZoom;
        public float horizontalFov=CameraControls.DefaultFov;
        public float smoothingMs=CameraControls.DefaultFilter;
        public bool thirdPerson;
        public void Validate()
        {
            maxHealth=Math.Max(1,maxHealth); magazine=Math.Max(1,magazine);
            shotDamage=Math.Max(1,shotDamage); scoutHealth=Math.Max(1,scoutHealth);
            walkSpeed=M.Clamp(walkSpeed,1,20); fireInterval=M.Clamp(fireInterval,.035f,1);
            reloadSeconds=M.Clamp(reloadSeconds,.15f,6); CameraControls.Clamp(this);
        }
    }
    public enum Mode { Title, Live, Pause, Upgrade, Win, Loss, Options }
    public enum Command { None, Accept, Pause, Menu, Restart, Skill1, Skill2, Sound, Difficulty, Quit, Options, CameraSwitch, Defaults, Skill3, SelectMission, Pulse, NextWeapon, PrevWeapon }
    public enum Sfx { Shot, Impact, Kill, Reload, Ready, Dash, Hit, Plasma, Select, Clear, Fail, Scatter, Rail, Pulse, Capture, Alarm, Blast }
    public struct Controls
    {
        public float forward,right,turn,look;
        public bool shooting,zoom,reload,dash,jump;
    }
    public sealed class Bot
    {
        public V p,anchor;
        public Model type;
        public int hp,maxHp;
        public float period,cooldown,size,seed,hit,stun,lunge;
        public V strike;
        public bool Boss { get {return type==Model.Warden;} }
        public bool Charging { get {return cooldown<.58f;} }
    }
    public sealed class Round
    {
        public V pos,velocity;
        public int damage;
        public bool heavy;
    }
    public struct Effect
    {
        public V p,velocity;
        public Model model;
        public float ttl,span;
        public Effect(V p,V v,Model id,float lifetime) { this.p=p; velocity=v; model=id; ttl=span=lifetime; }
    }

    public sealed partial class Game
    {
        public readonly Rules rules;
        public readonly List<Piece> cover=new List<Piece>();
        public readonly List<Bot> bots=new List<Bot>();
        public readonly List<Round> rounds=new List<Round>();
        public readonly List<Effect> effects=new List<Effect>();
        public readonly V spawn;
        public readonly float spawnYaw;
        public Mode mode=Mode.Title;
        public int hp,maxHp,ammo,capacity,damage,kills,shots,hits,criticals,wave,difficulty=1;
        public float time,waveTime,menuTime,yaw,pitch,reload,aim,kick,flash,hurt,hitMark,killMark,dashWait,dashing,stride,sway;
        public bool weakHit,muted,quit;
        public V player,hurtFrom;
        public Action<Sfx> sound;
        public bool Panel {get{return mode==Mode.Options||mode==Mode.Pause;}}
        public bool saveWarning;
        public Action savePreferences;
        readonly LookFilter filter=new LookFilter();
        float railBlend;
        public float Sensitivity {get{return rules.mouseSensitivity*(1+aim*(rules.zoomSensitivity*(1-.37f*railBlend)-1));}}
        public int Accuracy { get {return shots==0?0:(int)Math.Round(hits*100.0/shots);} }
        // Preserve the selected 16:9 field of view at rest. Gun recoil and
        // dashing no longer change the projection or disturb the aiming ray.
        public float Fov { get {
            if(mode==Mode.Title)return 60;
            float wide=CameraControls.Vertical(rules.horizontalFov);
            return wide*(1-aim*(.30f+.23f*railBlend));
        }}
        public Pose Eye {get{return new Pose(player,yaw,pitch);}}
        public Pose Camera { get {
            if(mode==Mode.Title) return new Pose(new V(-.72f,1.43f,-10.4f),-.155f+M.Sin(menuTime*.24f)*.027f,.048f);
            Pose cam=Eye;
            if(!rules.thirdPerson)return cam;
            V boom=cam.Vector(new V(.71f-aim*.21f,.31f-aim*.14f,-2.05f+aim*.76f));
            V dir=boom.Unit;
            float length=Wall(player,dir,boom.Length,.14f);
            if(dir.y<-.001f)length=Math.Min(length,(player.y-.25f)/-dir.y);
            if(Math.Abs(dir.x)>.001f)length=Math.Min(length,(14.13f-Math.Sign(dir.x)*player.x)/Math.Abs(dir.x));
            if(Math.Abs(dir.z)>.001f)length=Math.Min(length,(14.13f-Math.Sign(dir.z)*player.z)/Math.Abs(dir.z));
            if(length>.54f)cam.p=player+dir*length;
            return cam;
        }}
        public bool Shoulder {get{return rules.thirdPerson&&(Camera.p-player).Sqr>.25f;}}
        public Pose Weapon { get {
            float cycle=reload>0?M.Sin((1-reload/ReloadTime)*M.Pi):0;
            float move=(1-aim)*sway;
            if(Shoulder){
                Pose grip=Eye.Child(new Pose(new V(.217f,-.197f,.38f),.035f-cycle*.26f,kick*.03f-cycle*.28f,cycle*.76f));
                return grip;
            }
            V hip=new V(.245f+M.Sin(stride)*.008f*move,-.266f+M.Cos(stride*2)*.007f*move,.54f);
            V shift=V.Mix(hip,new V(0,-.157f,.636f),aim)+new V(-cycle*.076f,-cycle*.112f-kick*.008f,-kick*.047f);
            return Camera.Child(new Pose(shift,-.127f*(1-aim)-cycle*.39f,.06f*(1-aim)+kick*.049f+cycle*.21f,cycle*1.05f));
        }}
        public V Muzzle { get {return Weapon.Point(V.Z*.48f);} }
        Random random=new Random(731);
        float fireWait,jumpV,floorY,grace;
        V dashDirection,moveSpeed;
        public int WaveHeal {get{return difficulty==0?30:difficulty==1?20:12;}}
        public int BeaconHeal {get{return difficulty==0?15:difficulty==1?10:6;}}
        public float StunSeconds {get{return difficulty==0?2.2f:difficulty==1?1.55f:1.12f;}}
        public float EnemyTempo {get{return difficulty==0?1.4f:difficulty==1?1:.78f;}}
        public Game(Rules tuning,List<Piece> site,V origin,float heading)
        {
            rules=tuning; rules.Validate(); spawn=origin; spawnYaw=heading;
            foreach(Piece item in site) if(item.model==Model.Crate||item.model==Model.Barrier)cover.Add(item);
            player=origin; yaw=heading; floorY=origin.y;
        }
        public void PlaySound(Sfx s) { if(!muted&&sound!=null) sound(s); }
        public void Act(Command c)
        {
            if(c==Command.None)return;
            if(c==Command.SelectMission&&mode==Mode.Title){
                mission=(mission+1)%3;PlaySound(Sfx.Select);return;
            }
            if(mode==Mode.Live){
                if(c==Command.Pulse){Pulse();return;}
                if(c==Command.NextWeapon||c==Command.PrevWeapon){
                    Equip((weapon+(c==Command.NextWeapon?1:2))%3);return;
                }
                if(c==Command.Skill1||c==Command.Skill2||c==Command.Skill3){
                    Equip(c==Command.Skill1?0:c==Command.Skill2?1:2);return;
                }
            }
            if(c==Command.CameraSwitch&&(mode==Mode.Live||Panel)){
                rules.thirdPerson=!rules.thirdPerson;filter.Reset();
                if(savePreferences!=null)savePreferences();
                return;
            }
            if(c==Command.Defaults&&Panel){
                CameraControls.Reset(rules);filter.Reset();
                if(savePreferences!=null)savePreferences();
                return;
            }
            if(Panel&&(c==Command.Accept||c==Command.Pause||c==Command.Options||c==Command.Menu||c==Command.Restart))
                if(savePreferences!=null)savePreferences();
            if(c==Command.Options){
                if(mode==Mode.Title){
                    mode=Mode.Options;player=spawn;yaw=spawnYaw;pitch=.024f;
                    bots.Clear();rounds.Clear();effects.Clear();hazards.Clear();pulseFX=0;
                    aim=kick=sway=flash=reload=0;return;
                }
                if(Panel||mode==Mode.Live)c=Command.Pause;else return;
            }
            if(mode==Mode.Options&&(c==Command.Pause||c==Command.Accept)){mode=Mode.Title;return;}
            if(c==Command.Sound){muted=!muted; PlaySound(Sfx.Select);return;}
            if(c==Command.Quit&&mode!=Mode.Live){quit=true;return;}
            if(c==Command.Difficulty&&mode==Mode.Title){difficulty=(difficulty+1)%3;PlaySound(Sfx.Select);return;}
            if(c==Command.Pause){
                filter.Reset();
                if(mode==Mode.Live)mode=Mode.Pause;
                else if(mode==Mode.Pause)mode=Mode.Live;
                else if(mode!=Mode.Title)mode=Mode.Title;
                return;
            }
            if(c==Command.Menu&&mode!=Mode.Live){CommitScore();mode=Mode.Title;return;}
            if(c==Command.Restart&&mode!=Mode.Live){Start();return;}
            if(c==Command.Accept){
                if(mode==Mode.Pause){mode=Mode.Live;return;}
                if(mode==Mode.Title||mode==Mode.Win||mode==Mode.Loss){Start();return;}
            }
            if(mode==Mode.Upgrade&&(c==Command.Skill1||c==Command.Skill2||c==Command.Skill3)){
                if(c==Command.Skill1) { damage+=7; capacity+=3; upgradeCounts[0]++; }
                else if(c==Command.Skill2) { maxHp+=25; hp=maxHp; upgradeCounts[1]++; }
                else { pulse=1;upgradeCounts[2]++; }
                hp=Math.Min(maxHp,hp+WaveHeal); NextWave();
            }
        }
        public void Start()
        {
            BeginMission();
            random=new Random(731); time=0; wave=kills=shots=hits=criticals=0;
            hp=maxHp=rules.maxHealth; capacity=rules.magazine; damage=rules.shotDamage;
            NextWave();
        }
        void NextWave()
        {
            filter.Reset();
            mode=Mode.Live; wave++; waveTime=0; bots.Clear(); rounds.Clear(); effects.Clear();
            ammo=capacity; player=spawn; yaw=spawnYaw; pitch=.024f;
            moveSpeed=V.Zero;
            jumpV=fireWait=reload=aim=kick=flash=hurt=hitMark=killMark=dashWait=dashing=stride=sway=grace=0;
            ResetWeapons();railBlend=weapon==2?1:0;BeginWave();
            if(mission!=1){SpawnMission();PlaySound(Sfx.Select);return;}
            // Classic keeps the original three enemy formations.
            if(wave==1){
                Add(Model.Scout,-.15f,2.12f,-.5f,2.5f);
                Add(Model.Scout,-6.2f,3.47f,3.2f,3.7f);
                Add(Model.Scout,6.75f,3.15f,5.2f,4.4f);
                Add(Model.Scout,2.71f,3.92f,10.1f,5.2f);
            }else if(wave==2){
                Add(Model.Sniper,1.13f,4.46f,7.8f,2.8f);
                Add(Model.Scout,-3,2.94f,1.2f,2.15f);
                Add(Model.Scout,5.89f,2.24f,1.1f,3.54f);
                Add(Model.Sniper,-9,4.01f,7,4.62f);
                Add(Model.Scout,10,3.41f,4,5.1f);
                Add(Model.Scout,-1,2.17f,10,5.71f);
            }else{
                Add(Model.Warden,0,4.19f,5.61f,2.35f);
                Add(Model.Scout,-6.91f,3.3f,2,3.05f);
                Add(Model.Scout,7.14f,3.11f,1.41f,3.64f);
                Add(Model.Sniper,-9.83f,4.54f,8.63f,4.76f);
                Add(Model.Sniper,9.15f,4.76f,8.01f,5.4f);
            }
            PlaySound(Sfx.Select);
        }
        void Add(Model kind,float x,float y,float z,float delay)
        {
            bool big=kind==Model.Warden,fast=kind==Model.Sniper;
            float healthScale=difficulty==0?.78f:difficulty==1?1:1.30f;
            int health=Math.Max(1,(int)Math.Round(rules.scoutHealth*(big?8.3f:fast?1.4f:1)*healthScale));
            V p=new V(x,y,z);
            // Compress the initial formation's stagger without stacking the
            // whole squad's opening shots on the same frame.
            float first=Math.Max(.88f,delay*.56f)*(difficulty==0?1.38f:difficulty==1?1:.80f);
            bots.Add(new Bot{p=p,anchor=p,hp=health,maxHp=health,type=kind,
                size=big?2.07f:fast?1.12f:1,seed=bots.Count*1.71f,cooldown=first,
                period=(big?1.22f:fast?1.51f:1.65f)*EnemyTempo});
        }

        // Pulse keys are consumed once. Long frames are split to keep dashes,
        // projectile travel, automatic fire and cooldowns independent of frame rate.
        public void Tick(float dt,Controls input)
        {
            dt=M.Clamp(dt,0,.1f);
            if(mode==Mode.Title){menuTime+=dt;return;}
            if(mode!=Mode.Live)return;
            float sens=Sensitivity;
            V delta=filter.Apply(input.turn*sens,input.look*sens,dt,rules.smoothingMs);
            yaw+=delta.x; pitch=M.Clamp(pitch+delta.y,-1.42f,1.42f);
            int pieces=Math.Max(1,(int)Math.Ceiling(dt*120));
            for(int i=0;i<pieces&&mode==Mode.Live;i++){
                Step(dt/pieces,input);
                input.reload=input.dash=input.jump=false;
            }
        }
        void Step(float dt,Controls keys)
        {
            time+=dt; waveTime+=dt;
            flash=M.Dec(flash,dt); hurt=M.Dec(hurt,dt); grace=M.Dec(grace,dt);
            hitMark=M.Dec(hitMark,dt); killMark=M.Dec(killMark,dt); kick=M.Dec(kick,dt*8.4f);
            dashWait=M.Dec(dashWait,dt); dashing=M.Dec(dashing,dt);
            Pose move=new Pose(V.Zero,yaw);
            V dir=(move.f*keys.forward+move.r*keys.right).Unit;
            if(keys.dash&&dashWait<=0){
                dashing=.183f; dashWait=2.6f; dashDirection=dir.Sqr==0?move.f:dir; PlaySound(Sfx.Dash);
            }
            if(keys.jump&&player.y<=floorY+.001f)jumpV=6.1f;
            jumpV-=17*dt; player.y+=jumpV*dt;
            if(player.y<=floorY){player.y=floorY;jumpV=0;}
            aim+=((keys.zoom&&reload<=0&&dashing==0?1:0)-aim)*M.Exp(18,dt);
            railBlend+=((weapon==2?1:0)-railBlend)*M.Exp(16,dt);
            V prior=player;
            player+=dashing>0?dashDirection*(dt*22):dir*(dt*rules.walkSpeed*(1-aim*.39f));
            ResolveMovement();
            // Estimate observed movement only. A dash or a change of direction
            // still evades the shot after the drone has committed.
            V measured=dashing>0||dt<=0?V.Zero:(player-prior).Flat/dt;
            moveSpeed=V.Mix(moveSpeed,measured,M.Exp(8,dt));
            sway+=(dir.Sqr-sway)*M.Exp(12,dt); stride+=dt*(7+sway*3);
            UpdateMission(dt);
            if(mode!=Mode.Live)return;
            TickWeapons(dt,keys);
            UpdateEffects(dt);
            if(bots.Count==0){
                rounds.Clear();hazards.Clear();
                if(killMark<=.03f&&(!HasBeacon||capture>=1)&&Reserves==0)FinishWave();
                return;
            }
            foreach(Bot bot in bots){
                Enemy(bot,dt);
                if(mode!=Mode.Live)return;
            }
            for(int i=rounds.Count-1;i>=0;i--){
                Round b=rounds[i];
                V step=b.velocity*dt;
                if(Wall(b.pos,b.velocity.Unit,step.Length+.001f)<=step.Length){rounds.RemoveAt(i);continue;}
                b.pos+=step;
                V offset=b.pos-player;
                if(offset.Flat.Sqr<.25f && offset.y<.31f && offset.y>-1.65f){
                    Injure(b.damage,-b.velocity.Unit);
                    rounds.RemoveAt(i);
                    if(mode!=Mode.Live)return;
                }else if(Math.Abs(b.pos.x)>15||Math.Abs(b.pos.z)>15||b.pos.y<0||b.pos.y>15)rounds.RemoveAt(i);
            }
        }
        void ResolveMovement()
        {
            const float pad=.43f;
            foreach(Piece item in cover){
                V q=item.pose.Local(player),half=item.size*.5f;
                float w=half.x+pad-Math.Abs(q.x),d=half.z+pad-Math.Abs(q.z);
                if(w<=0||d<=0)continue;
                if(w<d)player+=item.pose.r*(q.x<0?-w:w);
                else player+=item.pose.f*(q.z<0?-d:d);
            }
            player.x=M.Clamp(player.x,-Site.Limit,Site.Limit);
            player.z=M.Clamp(player.z,-Site.Limit,Site.Limit);
        }
        static bool Slab(float p,float d,float h,ref float lo,ref float hi)
        {
            if(Math.Abs(d)<.00001f)return Math.Abs(p)<=h;
            float a=(-h-p)/d,b=(h-p)/d;
            lo=Math.Max(lo,Math.Min(a,b)); hi=Math.Min(hi,Math.Max(a,b));
            return hi>=lo;
        }
        public float Wall(V p,V d,float range,float margin=0)
        {
            foreach(Piece box in cover){
                Pose basis=box.pose;
                V s=basis.Local(p),v=new V(V.Dot(d,basis.r),V.Dot(d,basis.u),V.Dot(d,basis.f)),h=box.size*.5f+V.One*margin;
                float lo=0,hi=range;
                if(Slab(s.x,v.x,h.x,ref lo,ref hi)&&Slab(s.y,v.y,h.y,ref lo,ref hi)&&Slab(s.z,v.z,h.z,ref lo,ref hi))range=lo;
            }
            return range;
        }
        static float Sphere(V p,V d,V centre,float radius)
        {
            V to=centre-p;
            float near=V.Dot(to,d),sq=radius*radius-to.Sqr+near*near;
            if(sq<0||near<0)return 1000;
            return Math.Max(0,near-(float)Math.Sqrt(sq));
        }
        void Enemy(Bot b,float dt)
        {
            b.hit=M.Dec(b.hit,dt);
            if(b.stun>0){b.stun=M.Dec(b.stun,dt);return;}
            if(b.type==Model.Rusher){Rush(b,dt);return;}
            b.cooldown-=dt;
            float t=waveTime*(b.Boss?.63f:1)+b.seed;
            float width=b.Boss?4.2f:wave==1?1.22f:2.14f;
            V anchor=b.anchor+new V(M.Sin(t)*width,M.Sin(t*1.87f)*.43f,M.Cos(t*.81f)*1.74f);
            float separation=(player-b.p).Flat.Length;
            if(separation>15)anchor+= (player-b.p).Flat.Unit*Math.Min(7,(separation-15)*.85f);
            if(separation<4)anchor-=(player-b.p).Flat.Unit*(4-separation);
            anchor.x=M.Clamp(anchor.x,-12,12); anchor.z=M.Clamp(anchor.z,-12,12);
            foreach(Piece item in cover){
                V q=item.pose.Local(anchor);
                if(Math.Abs(q.x)<item.size.x*.5f+1&&Math.Abs(q.z)<item.size.z*.5f+1)
                    anchor.y=Math.Max(anchor.y,item.pose.p.y+item.size.y*.5f+1.03f);
            }
            b.p=V.Mix(b.p,anchor,M.Exp(b.Charging?1.26f:2.61f,dt));
            if(b.cooldown>0)return;
            bool enraged=mission!=1&&b.Boss&&b.hp*2<=b.maxHp;
            b.cooldown=Math.Max(.78f,b.period*(enraged?.72f:1));
            bool special=b.type!=Model.Scout;
            float speed=(b.Boss?14f:special?18f:12.6f)*(difficulty==0?.8f:difficulty==2?1.18f:1);
            float tracking=difficulty==0?0:difficulty==1?(special?.64f:.28f):(special?.88f:.50f);
            V relative=player-b.p-V.Y*.21f;
            V aimVector=(relative+moveSpeed*(tracking*Math.Min(1,relative.Length/speed))).Unit;
            int power=(b.Boss?28:special?24:19)*(difficulty==0?65:difficulty==2?140:100)/100;
            if(mission==2)power=(int)(power*(1+.065f*Math.Max(0,wave-3)));
            int widthShots=b.Boss?(enraged?3:2):0;
            for(int i=-widthShots;i<=widthShots;i++){
                V d=(aimVector+V.Cross(aimVector,V.Y).Unit*(i*.131f)).Unit;
                rounds.Add(new Round{pos=b.p+d*(b.size*.46f),velocity=d*speed,damage=power,heavy=special});
            }
            PlaySound(Sfx.Plasma);
        }
        void Burst(V p,int count)
        {
            if(count>10)effects.Add(new Effect(p,V.Zero,Model.Flash,.24f));
            for(int i=0;i<count;i++){
                V direction=new V((float)random.NextDouble()-.5f,(float)random.NextDouble()-.35f,(float)random.NextDouble()-.5f);
                bool debris=i%3==2&&count>10;
                effects.Add(new Effect(p,direction*random.Next(6,13),debris?Model.Scrap:Model.Spark,debris?.73f:.24f));
            }
        }
        void UpdateEffects(float dt)
        {
            for(int i=effects.Count-1;i>=0;i--){
                Effect v=effects[i]; v.ttl-=dt;
                if(v.ttl<=0){effects.RemoveAt(i);continue;}
                if(v.model!=Model.Tracer&&v.model!=Model.Flash){v.velocity.y-=11*dt;v.p+=v.velocity*dt;}
                effects[i]=v;
            }
        }
    }
}
