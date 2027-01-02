using System;
using System.Collections.Generic;
namespace RedMesa
{
    public static class View
    {
        static void Add(List<Piece> all,Model id,Pose pose,float scale)
        { all.Add(new Piece(id,pose,V.One*scale)); }
        static void Limb(List<Piece> all,Model model,V a,V b)
        {
            all.Add(new Piece(model,Pose.Aim(a,b-a),new V(1,1,(b-a).Length)));
        }
        static void Suit(Game g,List<Piece> all)
        {
            float run=g.sway,phase=M.Sin(g.stride);
            Pose body=new Pose(g.player,g.yaw);
            Pose upper=body.Child(new Pose(V.Y*(.014f*run*M.Cos(2*g.stride)),0,g.pitch*.14f,run*phase*.027f));
            Add(all,Model.Torso,upper,1);
            Add(all,Model.Helmet,new Pose(g.player+V.Y*.024f,g.yaw,g.pitch*.68f),1);
            Add(all,Model.Shade,new Pose(g.player.Flat+V.Y*.027f),.59f);
            Pose weapon=g.Weapon;
            for(int s=-1;s<=1;s+=2){
                V shoulder=upper.Point(new V(s*.268f,-.267f,0));
                V grip=weapon.Point(s==1?new V(.02f,-.091f,-.114f):new V(-.095f,-.091f,.14f));
                V elbow=V.Mix(shoulder,grip,.47f)+body.Vector(new V(s*.12f,-.185f,-.055f));
                Limb(all,Model.UpperArm,shoulder,elbow);
                Limb(all,Model.Forearm,elbow,grip);
                float step=run*s*phase,lift=run*Math.Max(0,M.Cos(g.stride)*s)*.14f;
                V hip=body.Point(new V(s*.131f,-.79f,0));
                V knee=body.Point(new V(s*.142f,-1.169f+lift*.43f,.091f+step*.144f));
                V boot=body.Point(new V(s*.164f,-g.spawn.y+lift,.298f*step+.064f*s));
                Limb(all,Model.Thigh,hip,knee);
                Limb(all,Model.Shin,knee,boot+V.Y*.103f);
                Add(all,Model.Boot,new Pose(boot,g.yaw+s*.084f),1);
            }
        }
        static void Drone(List<Piece> all,V p,Pose pose,float size,Model kind,bool charged,float hurt)
        {
            Add(all,kind,pose,size);
            Add(all,charged?Model.HotLens:Model.Lens,pose,size);
            if(hurt>0)Add(all,Model.Flash,pose.Child(new Pose(V.Z*(size*.41f),0,0,hurt*21)),size*.7f);
            Add(all,Model.Shade,new Pose(p.Flat+new V(.28f,.033f,.18f)),size*.94f);
        }
        static void Field(Game g,List<Piece> all,Pose cam)
        {
            float t=g.time;
            if(g.HasBeacon){
                V origin=g.beacon.Flat;
                float radius=Game.BeaconRadius;
                Add(all,Model.BeaconPad,new Pose(origin),1);
                all.Add(new Piece(g.Capturing||g.capture>=1?Model.BeaconPowered:Model.BeaconField,
                    new Pose(origin,t*.22f),new V(radius,1,radius)));
                float nearby=Math.Min((cam.p-origin).Flat.Length,(g.player-origin).Flat.Length);
                float scale=M.Clamp((nearby-.44f)*.62f);
                if(scale>.04f){
                    float y=.27f+scale*(.612f+.088f*M.Sin(t*2.8f));
                    Add(all,Model.BeaconCrystal,new Pose(origin+V.Y*y,t*1.82f),scale);
                }
                if(g.capture>0){
                    float r=.781f+g.capture*(radius-.85f);
                    all.Add(new Piece(Model.BeaconProgress,new Pose(origin+V.Y*.048f,-t*.74f),new V(r,1,r)));
                }
            }
            if(g.pulseFX>0){
                float f=M.Clamp(1-g.pulseFX/.6f);
                float r=.1f+Game.PulseRadius*f;
                all.Add(new Piece(Model.ShockRing,new Pose(g.pulseCenter.Flat,f),new V(r,1,r)));
            }
            foreach(Blast strike in g.hazards){
                float k=M.Clamp(strike.remaining/Math.Max(.001f,strike.duration));
                float r=strike.radius,inner=r*(.15f+.742f*k);
                all.Add(new Piece(Model.BlastZone,new Pose(strike.p.Flat,t*.58f),new V(r,1,r)));
                all.Add(new Piece(Model.BlastCountdown,new Pose(strike.p.Flat),new V(inner,1,inner)));
            }
        }
        public static void Build(Game g,List<Piece> all)
        {
            all.Clear();
            float t=g.mode==Mode.Title?g.menuTime:g.time;
            foreach(V p in Models.Mills){
                float sign=p.z>0?-1:1;
                Add(all,Model.Rotor,new Pose(p+V.Z*(sign*1.08f),0,0,t*.62f+p.x),1);
            }
            Pose cam=g.Camera;
            if(g.mode==Mode.Title){
                V pos=cam.Point(new V(2.23f,.17f+.114f*M.Sin(t*1.83f),4.79f));
                Pose hero=Pose.Aim(pos,cam.p-pos-V.X*1.04f+V.Y*.63f).Child(new Pose(V.Zero,0,0,.115f+M.Sin(t*1.3f)*.045f));
                Drone(all,pos,hero,1.66f,Model.Scout,false,0);
                pos=cam.Point(new V(2.29f,2.74f+M.Sin(t*2)*.2f,9.61f));
                Drone(all,pos,Pose.Aim(pos,cam.p-pos),.84f,Model.Sniper,false,0);
                return;
            }
            bool active=g.mode==Mode.Live;
            if(active)Field(g,all,cam);
            if(g.mode!=Mode.Options)foreach(Bot b in g.bots){
                float bank=b.stun>0?.32f:b.type==Model.Rusher?.266f:.12f;
                bool lunging=b.type==Model.Rusher&&b.lunge>0;
                Pose facing=Pose.Aim(b.p,lunging?b.strike:g.player-b.p)
                    .Child(new Pose(V.Zero,0,0,lunging?b.lunge*10:M.Cos(t+b.seed)*bank));
                Drone(all,b.p,facing,b.size,b.type,active&&b.stun<=0&&b.Charging&&M.Sin(b.cooldown*37)>-.45f,active?b.hit:0);
                if(active&&b.stun>0)Add(all,Model.ShockArc,new Pose(b.p,t*7+b.seed),b.size);
            }
            if(active)foreach(Round b in g.rounds)Add(all,b.heavy?Model.HotBolt:Model.Bolt,Pose.Aim(b.pos,b.velocity),b.heavy?1.22f:1);
            if(active)foreach(Effect e in g.effects){
                float k=e.ttl/e.span;
                if(e.model==Model.Tracer)all.Add(new Piece(e.span>.10f?Model.RailTrace:Model.Tracer,Pose.Aim(e.p,e.velocity),new V(k,k,e.velocity.Length)));
                else if(e.model==Model.Flash)Add(all,Model.Flash,Pose.Aim(e.p,cam.p-e.p),1+6*k);
                else if(e.model==Model.Scrap)Add(all,e.model,new Pose(e.p,t*16,k*14),k*1.9f);
                else Add(all,e.model,Pose.Aim(e.p,e.velocity),k);
            }
            if(g.Shoulder)Suit(g,all);
            Model gun=g.weapon==1?Model.ScatterGun:g.weapon==2?Model.RailGun:Model.Gun;
            Model flare=g.weapon==1?Model.ScatterMuzzle:g.weapon==2?Model.RailMuzzle:Model.Muzzle;
            Add(all,gun,g.Weapon,1);
            if(active&&g.flash>0)Add(all,flare,g.Weapon.Child(new Pose(V.Z*.48f,0,0,g.shots*1.7f)),g.flash*(g.weapon==1?22:18));
        }
    }
}
