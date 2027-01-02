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
        public static int Run()
        {
            checks=0;
            Game g=Range(0);
            Bot bot=Place(g,0,5,500);
            Trigger(g);
            Expect(g.ammo==23&&g.MagSize==24&&bot.hp==444,"classic rifle weak spot");
            g.Act(Command.NextWeapon);
            Expect(g.weapon==1&&g.ammo==6,"next weapon");
            g.Act(Command.Skill3);
            Expect(g.weapon==2&&g.ammo==4,"rail hotkey");
            g.Act(Command.NextWeapon);
            Expect(g.weapon==0&&g.ammo==23,"rifle retains rounds");
            g.Act(Command.PrevWeapon);
            Expect(g.weapon==2,"previous weapon wraps");
            g.Act(Command.Pause);g.Equip(1);
            Expect(g.weapon==2,"paused weapon cannot change");
            g.Act(Command.Accept);g.Start();
            Expect(g.weapon==0&&g.ammo==24,"new game resets weapon");

            g=Range(1);
            bot=Place(g,0,2,500);
            Trigger(g);
            int near=500-bot.hp;
            Expect(near==238&&g.ammo==5,"nine pellets with independent lens tests");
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
            Expect(g.ammo==3&&bot.hp==248,"rail damage and ammunition");
            g.Equip(1);g.Equip(2);Trigger(g);
            Expect(g.shots==1&&g.ammo==3,"switch cannot reset rail cooldown");
            g.Tick(.01f,new Controls{reload=true});
            Expect(g.reload>0,"manual reload");
            g.Equip(0);g.Equip(2);
            Expect(g.reload==0&&g.ammo==3,"switch cancels reload without free ammunition");
            g.Tick(.01f,new Controls{reload=true});
            for(int i=0;i<120;i++)g.Tick(1/60f,new Controls());
            Expect(g.ammo==4&&g.reload==0,"rail reload completes");
            g.mode=Mode.Upgrade;g.Act(Command.Skill1);
            Expect(g.wave==2&&g.weapon==2&&g.MagSize==5&&g.ammo==5,"wave refill and capacity upgrade");
            g.bots.Clear();g.cover.Clear();g.pitch=0;bot=Place(g,0,6,500);Trigger(g);
            Expect(bot.hp==140,"damage upgrade applies to rail");
            return checks;
        }
    }
}
