using System;

namespace RedMesa
{
    public sealed partial class Game
    {
        // Weapon slots match the number keys, starting at zero. Keep the
        // magazine and firing cooldown of each gun when it is holstered.
        const int Rifle=0,Scatter=1,Rail=2;
        readonly int[] magazines=new int[3];
        readonly int[] reserves=new int[3];
        readonly float[] cooling=new float[3];
        int emergencyUses;
        public int weapon {get;private set;}
        public string WeaponName {get{return weapon==Rifle?"脉冲步枪":weapon==Scatter?"碎星霰弹":"磁轨狙击";}}
        public int MagSize {get{return Magazine(weapon);}}
        public float ReloadTime {get{return rules.reloadSeconds*(weapon==Rifle?1:weapon==Scatter?1.18f:1.30f);}}
        public int Reserve {get{return reserves[weapon];}}
        public int ReserveFor(int slot){return slot>=0&&slot<3?reserves[slot]:0;}
        public int LoadedFor(int slot){return slot==weapon?ammo:slot>=0&&slot<3?magazines[slot]:0;}
        public bool Dry {get{return ammo==0&&Reserve==0;}}
        public bool AllDry {get{
            for(int i=0;i<3;i++)if(LoadedFor(i)>0||reserves[i]>0)return false;
            return true;
        }}
        public float EmergencyWait {get;private set;}
        public int EmergencyRounds {get{return Math.Min(6,capacity);}}
        int Magazine(int slot)
        {
            return slot==Rifle?capacity:Math.Max(1,slot==Scatter?(capacity+2)/4:(capacity+5)/6);
        }
        void ResetWeapons()
        {
            if(wave==1)weapon=Rifle;
            emergencyUses=0;
            EmergencyWait=0;
            // Recruit / standard / elite get 2.5, 2 or 1.5 spare magazines.
            int halves=5-difficulty;
            if(mission==2)halves+=Math.Min(4,(wave-1)/5);
            for(int i=0;i<3;i++){
                magazines[i]=Magazine(i);
                reserves[i]=(magazines[i]*halves+1)/2;
                cooling[i]=0;
            }
            ammo=MagSize;
            fireWait=reload=0;
        }
        public void Equip(int index)
        {
            if(mode!=Mode.Live||index<0||index>Rail||index==weapon)return;
            magazines[weapon]=ammo;
            cooling[weapon]=Math.Max(0,fireWait);
            weapon=index;
            ammo=magazines[weapon];
            fireWait=Math.Max(cooling[weapon],Math.Min(.15f,fireWait));
            reload=flash=kick=0;
            PlaySound(Sfx.Ready);
        }
        void EmergencySupply(float dt,bool request)
        {
            // Only the first rescue per wave is automatic. Subsequent calls
            // require a fresh reload press and cannot be stockpiled.
            if(EmergencyWait<=0){
                if(emergencyUses>0&&!request)return;
                EmergencyWait=4+2*Math.Min(2,emergencyUses);
                PlaySound(Sfx.Reload);
                return;
            }
            EmergencyWait=M.Dec(EmergencyWait,dt);
            if(EmergencyWait>0)return;
            emergencyUses++;
            if(weapon!=Rifle)Equip(Rifle);
            else PlaySound(Sfx.Ready);
            ammo=EmergencyRounds;
        }
        void TickWeapons(float dt,Controls keys)
        {
            for(int i=0;i<3;i++)if(i!=weapon)cooling[i]=M.Dec(cooling[i],dt);
            fireWait=Math.Max(-dt,fireWait-dt);
            if(reload>0){
                reload=M.Dec(reload,dt);
                if(reload==0){
                    // Debit only at completion so a cancelled reload loses
                    // no ammunition and a partial magazine costs only its gap.
                    int fill=Math.Min(Reserve,Math.Max(0,MagSize-ammo));
                    ammo+=fill;
                    reserves[weapon]-=fill;
                    PlaySound(Sfx.Ready);
                }
            }
            if(Reserve>0&&(keys.reload||(ammo==0&&fireWait<=0))&&ammo<MagSize&&reload==0){
                reload=ReloadTime;PlaySound(Sfx.Reload);
            }
            if(keys.shooting&&bots.Count>0&&reload==0&&fireWait<=0&&ammo>0&&dashing==0)Fire();
            if(Dry&&AllDry&&(bots.Count>0||Reserves>0))EmergencySupply(dt,keys.reload);
        }

        // Record hit tests before removing any drones. Otherwise a later
        // pellet could hit a drone hidden behind a target the same shot killed.
        struct Contact { public Bot bot;public float distance; }
        struct Strike { public Bot bot;public V point;public int damage;public bool weak; }
        readonly Contact[] traceHits=new Contact[3];
        readonly Strike[] strikes=new Strike[9];
        int strikeCount;
        void Record(Bot bot,V at,bool weak,int amount)
        {
            for(int i=0;i<strikeCount;i++){
                if(strikes[i].bot!=bot)continue;
                strikes[i].damage+=amount;
                strikes[i].weak|=weak;
                return;
            }
            strikes[strikeCount++]=new Strike {bot=bot,point=at,weak=weak,damage=amount};
        }
        int FindContacts(V p,V d,float range)
        {
            int limit=weapon==Rail?3:1,count=0;
            foreach(Bot bot in bots){
                float distance=Sphere(p,d,bot.p,bot.size*.525f);
                V offset=V.Cross(V.Y,p-bot.p).Unit*(bot.size*.752f);
                distance=Math.Min(distance,Math.Min(Sphere(p,d,bot.p+offset,.34f*bot.size),Sphere(p,d,bot.p-offset,.34f*bot.size)));
                if(distance>=range)continue;
                // Insert the nearest one or three contacts in depth order,
                // independent of the spawn order and without per-shot garbage.
                int pos=count;
                while(pos>0&&distance<traceHits[pos-1].distance)pos--;
                if(pos==limit)continue;
                count=Math.Min(limit,count+1);
                for(int j=count-1;j>pos;j--)traceHits[j]=traceHits[j-1];
                traceHits[pos]=new Contact{bot=bot,distance=distance};
            }
            return count;
        }
        int Strength(float distance)
        {
            if(weapon==Rail)return damage*9/2;
            if(weapon==Scatter){
                float effective=1-.75f*M.Clamp((distance-8)/10);
                return Math.Max(1,(int)Math.Round(damage*.6f*effective));
            }
            return damage;
        }
        void Trace(V p,V d,V barrel,bool shoulder,bool central)
        {
            float range=Wall(p,d,65);
            if(d.y<0)range=Math.Min(range,-p.y/d.y);
            int count=FindContacts(p,d,range);
            V end=p+d*range;
            for(int i=0;i<Math.Max(1,count);i++){
                float distance=count>0?traceHits[i].distance:range;
                end=p+d*distance;
                if(shoulder){
                    // Seeing a target past a corner does not let the muzzle
                    // shoot through the crate, even on a penetrating shot.
                    V path=end-player;
                    float stop=Wall(player,path.Unit,path.Length);
                    if(stop<path.Length-.001f){
                        end=player+path.Unit*stop;
                        if(i==0)barrel=player;
                        if(central)Burst(end,4);
                        break;
                    }
                    distance=path.Length;
                }
                if(count==0){
                    if(central&&range<64)Burst(end,4);
                    break;
                }
                Bot target=traceHits[i].bot;
                bool weak=Sphere(p,d,target.p,.236f*target.size)<1000;
                Record(target,end,weak,Strength(distance)*(weak?2:1));
            }
            effects.Add(new Effect(barrel,end-barrel,Model.Tracer,weapon==Rail?.11f:.048f));
        }
        void Fire()
        {
            Pose eye=Camera;
            V barrel=Muzzle;
            bool shoulder=Shoulder;
            strikeCount=0;
            Trace(eye.p,eye.f,barrel,shoulder,true);
            if(weapon==Scatter){
                // A centre pellet, four inner pellets and four outer pellets.
                // The pattern rotates between shots. Aiming narrows the cone.
                for(int i=0;i<8;i++){
                    float a=i*M.Pi*.25f+shots*2.39996f;
                    float width=(i%2==0?.074f:.125f)*(1-aim*.43f);
                    V d=(eye.f+(eye.r*M.Cos(a)+eye.u*M.Sin(a))*width).Unit;
                    Trace(eye.p,d,barrel,shoulder,false);
                }
            }
            ammo--;shots++;
            kick=weapon==Rifle?1:weapon==Scatter?1.28f:1.16f;
            flash=weapon==Rifle?.043f:.059f;
            fireWait+=weapon==Rifle?rules.fireInterval:weapon==Scatter?.58f:.85f;
            if(weapon!=Rifle)PlaySound(weapon==Scatter?Sfx.Scatter:Sfx.Rail);
            if(strikeCount==0){
                if(weapon==Rifle)PlaySound(Sfx.Shot);
                return;
            }
            // Accuracy and weak-hit statistics count trigger pulls, even
            // when a shell or a rail shot hits several drones.
            hits++;hitMark=.145f;weakHit=false;
            int before=score,priorKills=kills;
            bool fatalWeak=false;
            for(int i=0;i<strikeCount;i++){
                Strike strike=strikes[i];
                Bot target=strike.bot;
                weakHit|=strike.weak;
                target.hp-=strike.damage;target.hit=.105f;
                if(target.hp<=0){
                    fatalWeak|=strike.weak;
                    Eliminate(target,strike.weak);
                }
                else{
                    Burst(strike.point,6);
                    if(weapon==Rifle)PlaySound(Sfx.Impact);
                }
            }
            if(kills>priorKills){
                shotPoints=score-before;shotKills=kills-priorKills;weakKill=fatalWeak;
            }
            if(weakHit)criticals++;
        }
    }
}
