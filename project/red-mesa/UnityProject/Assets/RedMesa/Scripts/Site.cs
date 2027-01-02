using System;
using System.Collections.Generic;

namespace RedMesa
{
    // Keep numbers stable. Unity serializes this enum in the scene.
    public enum Model
    {
        Sky, Valley, Station, Deck, Crate, Barrier, Rotor, Scout, Sniper, Warden, Lens,
        HotLens, Shade, Gun, Muzzle, Bolt, HotBolt, Spark, Scrap, Tracer, Flash,
        Torso, Helmet, UpperArm, Forearm, Thigh, Shin, Boot,
        ScatterGun, RailGun, Rusher, BeaconPad, BeaconField, BeaconPowered,
        BeaconCrystal, BeaconProgress, ShockRing, ShockArc, BlastZone,
        BlastCountdown, ScatterMuzzle, RailMuzzle, RailTrace
    }
    public struct Piece
    {
        public Model model;
        public Pose pose;
        public V size;
        public Piece(Model model,Pose pose,V size) { this.model=model; this.pose=pose; this.size=size; }
        public Piece(Model model,V p) : this(model,new Pose(p),V.One) {}
    }

    public static class Site
    {
        public static readonly V Start=new V(0,1.68f,-10.6f);
        public const float Limit=14;
        public static List<Piece> Layout()
        {
            var items=new List<Piece>{
                new Piece(Model.Sky,V.Zero), new Piece(Model.Valley,V.Zero),new Piece(Model.Deck,V.Zero),
                new Piece(Model.Station,new V(0,0,18)),
                new Piece(Model.Station,new Pose(new V(0,0,-18),M.Pi),V.One)
            };
            // Cover transforms are at the centre of their collision volumes.
            Cover(items,-5.2f,-4.8f,3.1f,2.45f,2.5f);
            Cover(items, 5.2f,-3.8f,3.5f,1.24f,2.2f);
            Cover(items, 8.3f,-3.6f,2.3f,2.6f,2.5f);
            Cover(items,-8.7f, 3.6f,3.3f,1.15f,2.4f);
            Cover(items, 4.4f, 5.1f,2.9f,2.4f,2.9f);
            Cover(items,-2.7f, 7.2f,4.2f,1.22f,2.3f);
            Cover(items,-10.8f,-9.5f,2.6f,1.22f,2.2f);
            Cover(items,10.9f, 9.7f,2.6f,1.24f,2.2f);
            return items;
        }
        static void Cover(List<Piece> result,float x,float z,float w,float h,float d)
        {
            result.Add(new Piece(h>2?Model.Crate:Model.Barrier,new Pose(new V(x,h/2,z)),new V(w,h,d)));
        }
    }
    public static partial class Models
    {
        public static Vertex[] Make(Model model)
        {
            Art a=new Art();
            switch(model){
                case Model.Sky: Sky(a); break;
                case Model.Valley: Valley(a); break;
                case Model.Deck: Deck(a); break;
                case Model.Station: Station(a); break;
                case Model.Crate: case Model.Barrier: Cargo(a,model==Model.Crate); break;
                default: Equipment(a,model); break;
            }
            return a.vertices.ToArray();
        }

        static V Horizon(float angle,float y,float radius) { return new V(M.Sin(angle)*radius,y,M.Cos(angle)*radius); }
        static void Sky(Art a)
        {
            float[] y={-200,-15,0,11,24,46,80,140,320,1200};
            int[] color={0xf09965,0xffb279,0xffcf8a,0xffdcaa,0xffe6c5,0x95dada,0x53bace,0x208aad,0x185681,0x193f6e};
            for(int i=0;i<64;i++){
                float left=(i-.5f)*M.Two/64,right=left+M.Two/64;
                for(int j=0;j<y.Length-1;j++)
                    a.Band(Horizon(left,y[j],155),Horizon(right,y[j],155),Horizon(right,y[j+1],155),Horizon(left,y[j+1],155),color[j],color[j+1]);
            }
            // Pale sun and high, wind-stretched cloud banks.
            V sun=new V(61,46,107);
            Pose s=Pose.Aim(sun,sun);
            for(int i=0;i<18;i++){
                float size=15.6f-i*.27f;
                a.Disc(sun-s.f*(i*.06f),s.r*size,s.u*size,80,M.Blend(0xffe3ae,0xffffdc,i/17f));
            }
            a.Disc(sun-s.f*1.6f,s.r*10.7f,s.u*10.7f,80,0xfffff2);
            Random r=new Random(21);
            for(int i=0;i<42;i++){
                float t=(float)r.NextDouble()*M.Two;
                V p=Horizon(t,r.Next(14,55),103);
                V x=Horizon(t+M.Pi*.5f,0,1);
                int c=i%3==0?0xffedd1:0xfff3df;
                for(int j=0;j<4;j++){
                    V k=p+x*r.Next(-8,9)+V.Y*j*.65f;
                    float w=r.Next(3,16);
                    a.Quad(k-x*w,k+x*w,k+x*(w*.53f)+V.Y*.73f,k-x*(w*.5f)+V.Y*.73f,c);
                }
            }
        }

        // Sandstone pillars are stacks of eroded, terraced polygon rings.
        static void Butte(Art a,Random rand,V p,float radius,float height,float fog)
        {
            int sides=rand.Next(7,12);
            float[] r={1.46f,1.08f,.94f,.95f,.73f,.65f,.63f,.62f,.62f,.54f};
            float[] t={-.3f,.2f,.27f,.35f,.44f,.51f,.69f,.735f,.96f,1};
            int[] stripes={0x91404a,0xc15d50,0xb54a3f,0xe87950,0xe37748,0xce5a40,0xe88051,0xe66543,0xf9955f};
            V[] offsets=new V[sides];
            for(int i=0;i<sides;i++)
                offsets[i]=Horizon((i+.18f)*M.Two/sides,(float)rand.NextDouble()*.044f*height,radius*(.77f+.38f*(float)rand.NextDouble()));
            for(int i=0;i<sides;i++){
                V l=offsets[i],h=offsets[(i+1)%sides];
                float lighting=M.Clamp(.35f+V.Dot((l+h).Flat.Unit,new V(-.9f,0,-.38f))*.84f);
                for(int j=0;j<t.Length-1;j++){
                    int lit=M.Blend(M.Blend(0x533057,stripes[j],.23f),stripes[j],lighting);
                    if(j==3||j==8) lit=M.Blend(lit,0xffbc78,.38f);
                    int c=M.Blend(lit,0xffc894,fog);
                    V y0=p+V.Y*(height*t[j]),y1=p+V.Y*(height*t[j+1]);
                    a.Quad(y0+l*r[j],y0+h*r[j],y1+h*r[j+1],y1+l*r[j+1],c);
                }
                a.Tri(p+V.Y*height,p+V.Y*height+l*.54f,p+V.Y*height+h*.54f,0xe08658);
            }
        }
        public static readonly V[] Mills={new V(-22,13,31),new V(32,16,28),new V(-33,14,-25),new V(19,12,-33)};
        static void Valley(Art a)
        {
            Random r=new Random(703);
            for(int i=0;i<46;i++){
                float t=(i+.5f)*M.Two/46;
                Butte(a,r,Horizon(t,-4,77),r.Next(9,21),r.Next(10,30),.65f);
            }
            for(int i=0;i<28;i++){
                float t=(i+.5f)*M.Two/28;
                float h=r.Next(11,23);
                if(Math.Abs(M.Sin(t))<.55f) h*=.59f;
                Butte(a,r,Horizon(t,-3,r.Next(39,57)),r.Next(7,16),h,.33f);
            }
            for(int i=0;i<18;i++){
                float t=(i+.4f)*M.Two/18;
                float h=Math.Abs(M.Sin(t))<.75f?r.Next(4,8):r.Next(7,17);
                Butte(a,r,Horizon(t,-3,r.Next(24,34)),r.Next(6,12),h,.13f);
            }
            a.Floor(0,0,190,190,0xd07b58,-1.4f);
            foreach(V p in Mills){
                a.Tube(p.Flat-V.Y*2,p,.68f,.33f,9,0xe6dac7);
                a.Tube(p-V.Y*4,p-V.Y*3,.42f,.4f,9,0xee5935);
                a.Hull(p.x,p.y,p.z,1,1,2,.23f,0xf0e8d4);
            }
            // Power lines and utility towers at the edge of the deck.
            for(int side=-1;side<=1;side+=2){
                V last=V.Zero;
                for(int i=0;i<5;i++){
                    V p=new V(side*(i==2?18:15.8f),i%2==0?8:6.4f,-19+9.5f*i);
                    a.Box(p.x,p.y*.5f-1,p.z,.22f,p.y+2,.25f,0x413749);
                    a.Box(p.x,p.y-.16f,p.z,2,.19f,.22f,0x443c50);
                    a.Box(p.x,p.y-1,p.z,.44f,1.2f,.44f,0xff7641);
                    for(int j=-1;j<=1;j+=2){
                        V o=V.X*j*.76f;
                        a.Box(p+o,new V(.16f,.55f,.16f),0x393547);
                        if(i==0)continue;
                        V prev=last+o;
                        for(int k=1;k<=10;k++){
                            float u=k*.1f;
                            V end=V.Mix(last,p,u)+o-V.Y*(4*u*(1-u)*(1.4f+j*.27f));
                            a.Line(prev,end,.028f,0x3b3444); prev=end;
                        }
                    }
                    last=p;
                }
            }
        }
    }
}
