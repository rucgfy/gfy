using System;
using System.IO;
using System.Reflection;
using RedMesa.Tools;

namespace RedMesa.Tests
{
    public static class MissionChecks
    {
        static int checks;
        static void Expect(bool ok,string test){checks++;if(!ok)throw new Exception("Mission check failed: "+test);}
        static Game Fresh(){return new Game(new Rules(),Site.Layout(),Site.Start,0);}
        static void Advance(Game g,int frames){for(int i=0;i<frames;i++)g.Tick(1/60f,new Controls());}
        static void OnPad(Game g){g.player=g.beacon+V.Y*g.spawn.y;}
        static void Clear(Game g)
        {
            OnPad(g);g.bots.Clear();Advance(g,140);g.bots.Clear();Advance(g,165);
        }
        static void Objectives()
        {
            Game g=Fresh();g.Start();
            Expect(g.HasBeacon&&g.TargetWaves==5&&!g.Capturing,"default mission");
            g.bots.Clear();Advance(g,120);
            Expect(g.mode==Mode.Live&&g.capture==0,"kills alone insufficient");
            OnPad(g);Advance(g,60);float progress=g.capture;
            Expect(progress>.3f&&progress<.5f&&g.Capturing,"partial capture");
            g.player=g.spawn;Advance(g,120);Expect(g.capture==progress,"keep partial progress");
            g.hp=46;g.pulse=0;OnPad(g);Advance(g,151);
            Expect(g.mode==Mode.Upgrade&&g.capture==1&&g.hp==56&&g.pulse>.2f,"capture reward and cleanup");
            Expect(g.earlyBonus==0&&g.flawlessWaves==1,"safe capture has no rush bonus");
            int score=g.score;g.Act(Command.Skill3);
            Expect(g.wave==2&&g.upgradeCounts[2]==1&&g.pulse==1&&g.hp==76,"EMP upgrade");
            g.bots.Clear();OnPad(g);Advance(g,70);
            Expect(g.bots.Count==0&&g.Reserves==2,"reserve before halfway");
            Advance(g,32);
            Expect(g.bots.Count==2&&g.Reserves==0,"ambush triggered exactly once");
            foreach(Bot bot in g.bots)bot.cooldown=10;
            Advance(g,98);Expect(g.capture==1&&g.bots.Count==2&&g.mode==Mode.Live,"capture alone insufficient");
            Expect(g.score==score+550,"capture reward plus two living enemies");
            Expect(g.earlyBonus==100,"only the variable capture bonus counts");
            g.rounds.Add(new Round{pos=g.player+V.Z,velocity=-V.Z,damage=14});
            g.hazards.Add(new Blast{p=g.player.Flat,radius=2,remaining=.03f,duration=1});
            Expect(g.InDanger,"airstrike at player");
            g.Act(Command.Pause);g.Act(Command.Pulse);Advance(g,15);
            Expect(g.pulse==1&&g.hazards.Count==1,"no EMP while paused");
            g.Act(Command.Accept);g.Act(Command.Pulse);
            Expect(g.pulse==0&&g.rounds.Count==0&&g.hazards.Count==0&&g.bots[0].stun>0,"EMP stun and clear");
            V frozen=g.bots[0].p;Advance(g,60);
            Expect(g.pulse>.081f&&g.pulse<.086f&&(g.bots[0].p-frozen).Sqr==0,"EMP recovery and stun");
            g.Act(Command.Pulse);Expect(g.pulse>.08f,"no activation before ready");
            g.bots.Clear();Advance(g,15);g.Act(Command.Skill2);
            Expect(g.maxHp==125&&g.hp==125,"heal after clearing ambush");
            g.bots[0].stun=8;g.hazards.Add(new Blast{p=g.player.Flat,radius=2,remaining=.03f,duration=1});
            Advance(g,4);Expect(g.hp==95&&!g.InDanger,"delayed strike damage");
            g.hazards.Add(new Blast{p=g.player.Flat+V.X*8,radius=2,remaining=.03f,duration=1});
            Advance(g,4);Expect(g.hp==95,"outside strike zone");
            Clear(g);Expect(g.flawlessWaves==2,"damage cancels no-hit bonus for current wave");
            g.Start();Expect(g.ammo==16&&g.score==0&&g.maxHp==100&&g.weapon==0&&g.upgradeCounts[2]==0,"reset after restart");
            Expect(g.earlyBonus==0&&g.flawlessWaves==0,"bonus recap resets");
            g.Act(Command.Pause);g.Act(Command.Menu);g.Act(Command.SelectMission);
            Expect(g.mission==1&&g.TargetWaves==3&&!g.HasBeacon,"classic accessible");
            g.Act(Command.SelectMission);Expect(g.mission==2&&g.TargetWaves==0,"endless accessible");
            g.Act(Command.SelectMission);Expect(g.mission==0,"mission wrap");
        }
        static void Records()
        {
            string file=Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),"RecordTestFixture.ini");
            File.WriteAllText(file,"1=-9\n255=22\ninvalid\n4=754\n");
            Game a=Fresh();a.ReadRecords(file);a.Start();
            Expect(a.bestScore==0,"invalid record ignored");Clear(a);
            Expect(a.score>0&&a.bestScore==a.score&&a.recordBroken,"checkpoint score");
            Game b=Fresh();b.ReadRecords(file);
            Expect(a.score==b.bestScore,"record persists after relaunch");
            b.Act(Command.Difficulty);Expect(b.bestScore==0,"difficulty record is separate");
            b.Act(Command.Difficulty);b.Act(Command.Difficulty);b.Act(Command.SelectMission);
            Expect(b.bestScore==754,"mode scores separate");
            b.Start();b.CommitScore();Expect(b.bestScore==754,"score cannot decrease");
        }
        static void Endless()
        {
            var g=Fresh();g.mission=2;g.challengeSeed=91;g.Start();
            V last=g.spawn.Flat;
            for(int i=1;i<=24;i++){
                Expect(g.wave==i&&g.TargetWaves==0&&g.Reserves>=1&&g.bots.Count<=10,"bounded endless wave "+i);
                Expect((g.beacon-last).Sqr>1&&g.Wall(g.beacon+V.Y*.45f,V.Y,1,.85f)==1,"distinct reachable pad "+i);
                last=g.beacon;
                g.bots.Clear();OnPad(g);Advance(g,120);
                Expect(g.bots.Exists(b=>b.Boss)==(i%5==0),"boss cadence "+i);
                g.bots.Clear();Advance(g,160);
                Expect(g.mode==Mode.Upgrade,"no forced ending at "+i);
                g.Act(RoutePilot.Upgrade(i));
            }
        }
        static void Walk(int fps,int tier,int mission,int seed,bool demo)
        {
            var g=Fresh();g.mission=mission;g.difficulty=tier;g.challengeSeed=seed;g.Start();
            RoutePilot p=new RoutePilot(demo);
            int limit=mission==2?6:5;
            for(int i=0;i<fps*180;i++){
                if(g.mode==Mode.Upgrade){
                    if(g.wave>=limit)break;
                    g.Act(RoutePilot.Upgrade(g.wave));
                }
                if(g.mode!=Mode.Live)break;
                g.Tick(1f/fps,p.Input(g,1f/fps));
            }
            Console.WriteLine("Route mode={0} tier={1} fps={2} demo={3} result={4} wave={5} hp={6} kills={7} points={8} time={9:0.0}s EMP={10} swaps={11}",
                mission,tier,fps,demo,g.mode,g.wave,g.hp,g.kills,g.score,g.time,p.pulses,p.switches);
            if(g.mode==Mode.Live)Console.WriteLine("Stalled at {0:0.0},{1:0.0} / target {2:0.0},{3:0.0} / captured={4} / enemies={5}",g.player.x,g.player.z,g.beacon.x,g.beacon.z,g.capture,g.bots.Count);
            Expect(mission==2?g.mode==Mode.Upgrade&&g.wave>=6:g.mode==Mode.Win&&g.kills==(mission==1?15:35),"complete scripted playthrough");
            Expect(g.score>0&&g.maxCombo>1&&(p.pulses>0||mission==1)&&p.switches>1&&g.hits<=g.shots,"gameplay stats");
        }
        static void Pressure()
        {
            float previous=100;
            for(int tier=0;tier<3;tier++){
                var g=Fresh();g.difficulty=tier;g.Start();
                Expect(g.cover.Count==4,"four pieces of cover");
                Bot scout=g.bots[0];
                Expect(scout.hp==new[]{109,140,182}[tier],"scout health");
                Expect(Math.Abs(scout.period-new[]{2.31f,1.65f,1.287f}[tier])<.001f,"attack interval");
                while(g.mode==Mode.Live&&g.time<15&&g.rounds.Count==0)Advance(g,1);
                Expect(g.rounds.Count>0&&g.rounds[0].damage==new[]{12,19,26}[tier],"shot damage");
                Expect(g.time<new[]{2f,1.44f,1.15f}[tier],"opening shot");
                Advance(g,15*60);
                Expect(g.mode==Mode.Loss&&g.time<previous&&g.time>2.5f,"idle loss and difficulty ordering");
                Console.WriteLine("Idle tier {0}: {1:F2}s until defeat",tier,g.time);
                previous=g.time;
            }
        }
        public static int Run()
        {
            checks=0;Objectives();Records();Endless();Pressure();
            foreach(int hz in new[]{30,60,144})for(int tier=0;tier<3;tier++){
                Walk(hz,tier,0,19,false);Walk(hz,tier,1,19,false);
            }
            Walk(60,1,0,19,true);
            foreach(int seed in new[]{37,93,271})Walk(60,1,2,seed,false);
            return checks;
        }
    }
}
