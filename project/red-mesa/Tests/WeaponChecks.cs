using System;

namespace RedMesa.Tests
{
    public static class WeaponChecks
    {
        static int checks;
        static void Expect(bool value,string test)
        {
            checks++;
            if(!value)throw new Exception("Weapon check failed: "+test);
        }
        static Game Range(int slot)
        {
            Game game=new Game(new Rules(),Site.Layout(),Site.Start,0);
            game.mission=1;
            game.Start();game.bots.Clear();game.cover.Clear();game.pitch=0;
            game.Equip(slot);
            return game;
        }
        static Bot Place(Game g,float x,float z,int hp)
        {
            V p=g.player+new V(x,0,z);
            Bot b=new Bot{p=p,anchor=p,type=Model.Scout,size=1,hp=hp,maxHp=hp,cooldown=40};
            g.bots.Add(b);
            return b;
        }
        static void Trigger(Game g,bool zoom=false)
        {
            g.Tick(.001f,new Controls{shooting=true,zoom=zoom});
        }
        static void Advance(Game g,int tenths)
        {
            for(int i=0;i<tenths;i++)g.Tick(.1f,new Controls());
        }
        static void Drain(Game g)
        {
            for(int i=0;i<1800&&!g.Dry;i++)g.Tick(1/60f,new Controls{shooting=true});
            Expect(g.Dry&&g.ammo==0&&g.Reserve==0&&g.reload==0,"empty gun stops firing and reloading");
        }
        static void Ammunition()
        {
            Game g=Range(0);
            g.difficulty=0;g.Start();
            Expect(g.Reserve==40&&g.ReserveFor(1)==10&&g.ReserveFor(2)==8,"recruit reserve");
            g.difficulty=2;g.Start();
            Expect(g.Reserve==24&&g.ReserveFor(1)==6&&g.ReserveFor(2)==5,"elite reserve");
            g=Range(0);
            Expect(g.Reserve==32&&g.ReserveFor(1)==8&&g.ReserveFor(2)==6,"standard reserve");
            // Fire away from a durable target that never attacks.
            Place(g,0,7,10000).cooldown=300;g.yaw=M.Pi;
            Trigger(g);
            g.Tick(.01f,new Controls{reload=true});
            Expect(g.ammo==15&&g.Reserve==32,"reload does not debit early");
            g.Equip(1);g.Equip(0);Advance(g,15);
            Expect(g.ammo==15&&g.Reserve==32&&g.reload==0,"cancelled reload preserves both counts");
            g.Tick(.01f,new Controls{reload=true});Advance(g,15);
            Expect(g.LoadedFor(0)==16&&g.Reserve==31,"one round top up costs one round");
            for(int i=0;i<600&&g.shots<33;i++)g.Tick(1/60f,new Controls{shooting=true});
            Advance(g,18);
            Expect(g.ammo==15&&g.Reserve==0,"insufficient reserve gives partial magazine");
            Drain(g);
            g.Tick(.01f,new Controls{reload=true});Advance(g,50);
            Expect(g.shots==48&&!g.AllDry&&g.EmergencyWait==0&&g.reload==0,"switch required while another weapon has rounds");
            g.Equip(1);Drain(g);
            Expect(g.shots==60&&g.LoadedFor(2)==3&&g.ReserveFor(2)==6,"shotgun does not consume rail ammunition");
            g.Equip(2);Drain(g);
            Expect(g.shots==69&&g.AllDry&&g.EmergencyWait>3.9f,"first emergency supply starts only when all empty");
            float remaining=g.EmergencyWait;
            g.Act(Command.Pause);Advance(g,50);
            Expect(g.EmergencyWait==remaining&&g.AllDry,"pause freezes emergency timer");
            g.Act(Command.Accept);g.Equip(1);Advance(g,30);
            Expect(g.EmergencyWait>0&&g.AllDry,"switching cannot skip supply delay");
            Advance(g,12);
            Expect(g.weapon==0&&g.ammo==6&&g.Reserve==0&&!g.AllDry,"emergency supply loads six rifle rounds");
            Drain(g);Advance(g,95);
            Expect(g.AllDry&&g.EmergencyWait==0,"no automatic supply farming");
            g.Tick(.001f,new Controls{reload=true});
            Expect(g.EmergencyWait==6,"manual second supply costs six seconds");
            Advance(g,61);
            Expect(g.ammo==6&&g.Reserve==0,"manual supply completes");
            Drain(g);g.Tick(.001f,new Controls{reload=true});
            Expect(g.EmergencyWait==8,"repeat supply costs eight seconds");
            g.Start();
            Expect(g.ammo==16&&g.Reserve==32&&g.EmergencyWait==0,"restart clears outstanding emergency");
        }
        public static int Run()
        {
            checks=0;
            Ammunition();
            Game g=Range(0);
            Bot bot=Place(g,0,5,500);
            Trigger(g);
            Expect(g.ammo==15&&g.MagSize==16&&bot.hp==444,"classic rifle weak spot");
            g.Act(Command.NextWeapon);
            Expect(g.weapon==1&&g.ammo==4,"next weapon");
            g.Act(Command.Skill3);
            Expect(g.weapon==2&&g.ammo==3,"rail hotkey");
            g.Act(Command.NextWeapon);
            Expect(g.weapon==0&&g.ammo==15,"rifle retains rounds");
            g.Act(Command.PrevWeapon);
            Expect(g.weapon==2,"previous weapon wraps");
            g.Act(Command.Pause);g.Equip(1);
            Expect(g.weapon==2,"paused weapon cannot change");
            g.Act(Command.Accept);g.Start();
            Expect(g.weapon==0&&g.ammo==16,"new game resets weapon");

            g=Range(1);
            bot=Place(g,0,2,500);
            Trigger(g);
            int near=500-bot.hp;
            Expect(near==238&&g.ammo==3,"nine pellets with independent lens tests");
            Expect(g.shots==1&&g.hits==1&&g.criticals==1,"one trigger pull for pellet stats");
            int rays=0;
            foreach(Effect fx in g.effects)if(fx.model==Model.Tracer)rays++;
            Expect(rays==9,"nine visible pellet traces");
            g=Range(1);bot=Place(g,0,19,500);Trigger(g);
            Expect(500-bot.hp==8,"shotgun range falloff");
            g=Range(1);bot=Place(g,0,7,500);Trigger(g);int hip=500-bot.hp;
            g=Range(1);bot=Place(g,0,7,500);g.aim=1;Trigger(g,true);
            Expect(500-bot.hp>hip,"aim contracts spread");
            g=Range(1);Place(g,-.88f,7,1);Place(g,.88f,7,1);Trigger(g);
            Expect(g.kills==2&&g.hits==1&&g.shots==1,"one shell can hit two drones");

            g=Range(2);
            Bot last=Place(g,0,12,50);
            Place(g,0,9,50);Place(g,0,6,50);Place(g,0,3,50);
            Trigger(g);
            Expect(g.kills==3&&g.bots.Count==1&&g.bots[0]==last,"rail selects nearest three, not spawn order");
            Expect(g.shots==1&&g.hits==1&&g.criticals==1,"rail multi-hit accuracy");
            Expect(g.shotKills==3&&g.shotPoints==g.score&&g.score==517&&g.weakKill,"one rail score popup combines three weak kills");
            g=Range(2);bot=Place(g,0,12,500);Place(g,0,5,1);
            g.cover.Add(new Piece(Model.Crate,new Pose(g.player+V.Z*8),new V(3,3,1)));
            Trigger(g);
            Expect(g.kills==1&&bot.hp==500,"rail blocked by cover");
            g=Range(2);bot=Place(g,0,6,500);
            Trigger(g);
            Expect(g.ammo==2&&bot.hp==248,"rail damage and ammunition");
            g.Equip(1);g.Equip(2);Trigger(g);
            Expect(g.shots==1&&g.ammo==2,"switch cannot reset rail cooldown");
            g.Tick(.01f,new Controls{reload=true});
            Expect(g.reload>0,"manual reload");
            g.Equip(0);g.Equip(2);
            Expect(g.reload==0&&g.ammo==2&&g.Reserve==6,"switch cancels reload without free ammunition");
            g.Tick(.01f,new Controls{reload=true});
            for(int i=0;i<120;i++)g.Tick(1/60f,new Controls());
            Expect(g.ammo==3&&g.Reserve==5&&g.reload==0,"rail reload completes");
            g.mode=Mode.Upgrade;g.Act(Command.Skill1);
            Expect(g.wave==2&&g.weapon==2&&g.MagSize==4&&g.ammo==4&&g.Reserve==8,"wave refill and capacity upgrade");
            Expect(g.LoadedFor(0)==19&&g.ReserveFor(0)==38&&g.LoadedFor(1)==5&&g.ReserveFor(1)==10,"upgrades affect holstered guns");
            g.bots.Clear();g.cover.Clear();g.pitch=0;bot=Place(g,0,6,500);Trigger(g);
            Expect(bot.hp==186,"damage upgrade applies to rail");
            return checks;
        }
    }
}
