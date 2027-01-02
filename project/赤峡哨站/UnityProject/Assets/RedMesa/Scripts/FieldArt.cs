namespace RedMesa
{
    public static partial class Models
    {
        const int cyan=0x5afff4,mint=0x75ff95,ion=0x1598cc,marine=0x163e59;
        static void Rusher(Art a)
        {
            const int grape=0x592784,pink=0xff286f,deep=0x301742,tip=0xffbfdf;
            a.Hull(0,0,-.03f,.87f,.71f,.46f,.172f,grape);
            a.Hull(0,0,.086f,.81f,.61f,.345f,.151f,deep);
            a.Tube(V.Z*.244f,V.Z*.317f,.352f,.325f,8,pink);
            a.Tube(V.Z*.317f,V.Z*.386f,.285f,.262f,8,ink);
            a.Tube(-V.Z*.24f,-V.Z*.55f,.309f,.132f,8,deep);
            a.Tube(-V.Z*.549f,-V.Z*.87f,.128f,.025f,8,pink,true);
            // Swept pincers form a single arrowhead silhouette on approach.
            for(int s=-1;s<=1;s+=2){
                a.Hull(s*.471f,0,-.034f,.421f,.281f,.362f,.065f,grape);
                a.Hull(s*.646f,0,.022f,.226f,.43f,.41f,.065f,deep);
                a.Panel(s*.646f,0,.231f,.112f,.209f,pink);
                a.Panel(s*.646f,0,.235f,.043f,.156f,tip);
                for(int k=-1;k<=1;k+=2){
                    V root=new V(s*.546f,k*.074f,.23f);
                    V side=new V(s*.94f,k*.236f,-.12f);
                    V apex=new V(s*.67f,k*.463f,.103f);
                    V point=new V(s*.45f,k*.654f,.708f);
                    V inner=new V(s*.35f,k*.253f,.352f);
                    a.Tri(root,side,apex,0xc02387);
                    a.Tri(root,inner,apex,0x8732a5);
                    a.Tri(apex,side,point,0x96229f);
                    V aCut=V.Mix(point,apex,.38f),bCut=V.Mix(point,inner,.42f);
                    a.Quad(apex,aCut,bCut,inner,pink);
                    a.Tri(root,inner,point,0xf2609d);
                    a.Tri(root,side,point,grape);
                    a.Tri(point,aCut,bCut,tip);
                    a.Line(root,V.Mix(root,side,.89f),.019f,pink);
                    V jet=new V(s*.69f,k*.13f,-.125f);
                    a.Tube(jet,jet-V.Z*.388f,.083f,.015f,7,pink,true);
                }
            }
        }
        // All warning and capture graphics sit just above the painted deck.
        // The outer edge is a unit circle, scaled to the actual gameplay radius.
        static void Arc(Art a,float t,float f,float y,float inner,float outer,int color)
        {
            a.Quad(Horizon(t,y,inner),Horizon(t,y,outer),Horizon(f,y,outer),Horizon(f,y,inner),color);
        }
        static void BeaconPad(Art a)
        {
            a.Tube(V.Y*.024f,V.Y*.067f,.73f,.682f,12,ink);
            a.Tube(V.Y*.068f,V.Y*.12f,.632f,.582f,12,steel);
            a.Tube(V.Y*.121f,V.Y*.153f,.491f,.463f,12,marine);
            a.Tube(V.Y*.154f,V.Y*.16f,.393f,.388f,12,cyan,true);
            a.Disc(V.Y*.167f,V.X*.307f,V.Z*.307f,12,ion);
            a.Disc(V.Y*.17f,V.X*.153f,V.Z*.153f,12,0xe1ffff);
            for(int i=0;i<6;i++){
                a.local=new Pose(V.Zero,i*M.Pi/3);
                a.Box(0,.122f,.582f,.156f,.106f,.221f,ivory);
                a.Box(0,.169f,.581f,.125f,.061f,.125f,ink);
                a.Panel(0,.144f,.698f,.106f,.035f,cyan);
                a.Floor(0,.58f,.065f,.077f,cyan,.202f);
            }
        }
        static void BeaconField(Art a,bool occupied)
        {
            int key=occupied?mint:cyan;
            for(int i=0;i<72;i++){
                float t=i*M.Two/72,f=(i+1)*M.Two/72;
                Arc(a,t,f,.049f,.925f,1,marine);
                if(i%6!=5){
                    Arc(a,t,f,.056f,.939f,.99f,key);
                    a.Band(Horizon(t,.057f,.974f),Horizon(f,.057f,.974f),
                           Horizon(f,.117f,.974f),Horizon(t,.117f,.974f),ion,key);
                }
                if(i%3==0)Arc(a,t,f,.052f,.847f,.884f,occupied?0xedffe4:cyan);
                if(i%9==0){
                    a.Tri(Horizon(t-.068f,.051f,.821f),Horizon(t+.068f,.051f,.821f),Horizon(t,.051f,.709f),key);
                    V pole=Horizon(t,.05f,.971f);
                    a.Tube(pole,pole+V.Y*.292f,.015f,.012f,5,marine);
                    a.Tube(pole+V.Y*.222f,pole+V.Y*.341f,.013f,.015f,5,key,true);
                }
            }
        }
        static void BeaconCrystal(Art a)
        {
            V tip=V.Y*.44f;
            for(int i=0;i<6;i++){
                float t=i*M.Pi/3,f=(i+1)*M.Pi/3;
                V p=Horizon(t,0,.26f),q=Horizon(f,0,.26f);
                int c=i%2==1?cyan:0x17ddf2;
                a.Grad(p,q,tip,c,0x2092d9,0xe4ffff);
                a.Grad(p,q,-tip,c,0x0abad4,0x0848bc);
                V rib=Horizon(t,0,.379f);
                V cap=V.Y*.534f;
                a.Line(rib,V.Mix(rib,cap,.79f),.019f,marine);
                a.Line(rib,V.Mix(rib,-cap,.79f),.019f,marine);
                a.Line(V.Mix(rib,cap,.79f),cap,.015f,cyan);
                a.Line(V.Mix(rib,-cap,.79f),-cap,.015f,cyan);
                a.Tube(rib-V.Y*.065f,rib+V.Y*.065f,.035f,.035f,7,cyan,true);
                Arc(a,t+.1f,f-.1f,.003f,.425f,.471f,0xe0ffff);
            }
        }
        static void BeaconProgress(Art a)
        {
            for(int i=0;i<36;i++){
                float t=i*M.Two/36,f=t+M.Two/36*.83f;
                Arc(a,t,f,.032f,.91f,1,mint);
                if(i%3==0)Arc(a,t,f,.038f,.87f,.91f,0xeaffee);
            }
        }
        static void ShockRing(Art a)
        {
            // Staggered low wavefronts and flying filaments leave a clear
            // firing lane at eye height. Beam thickness decays as they expand.
            for(int i=0;i<96;i++){
                float t=i*M.Two/96,f=t+M.Two/96;
                Arc(a,t,f,.035f,.979f,1,cyan);
                if(i%4==0)Arc(a,t,f,.042f,.899f,.941f,0x94caff);
                float y=.17f+.14f*M.Cos(t*15);
                float v=.17f+.14f*M.Cos(f*15);
                a.Band(Horizon(t,.045f,.994f),Horizon(f,.045f,.994f),Horizon(f,v+.077f,.994f),Horizon(t,y+.077f,.994f),0x236aff,cyan);
                if(i%3!=2){
                    a.Quad(Horizon(t,y+.47f,.987f),Horizon(f,v+.47f,.987f),
                           Horizon(f,v+.526f,.987f),Horizon(t,y+.526f,.987f),0xccffff);
                    a.Quad(Horizon(t,v+2.61f,.997f),Horizon(f,y+2.61f,.997f),
                           Horizon(f,y+2.656f,.997f),Horizon(t,v+2.656f,.997f),cyan);
                }
            }
        }
        static void ShockArc(Art a)
        {
            for(int i=0;i<24;i++){
                float t=i*M.Two/24,f=t+M.Two/24;
                float yr=.148f*M.Cos(t*7),yf=.148f*M.Cos(f*7);
                if(i%4==0)continue;
                a.Line(Horizon(t,yr+.151f,.77f),Horizon(f,yf+.151f,.77f),.022f,cyan);
                a.Line(Horizon(t,-yr-.183f,.664f),Horizon(f,-yf-.183f,.664f),.016f,0x7ca9ff);
            }
            for(int i=0;i<3;i++){
                V p=Horizon(i*M.Two/3,.532f,.283f);
                a.Line(p,p+new V(.081f,.134f,0),.022f,cyan);
                a.Line(p,p+new V(.082f,.024f,0),.022f,cyan);
                a.Line(p+new V(.082f,.024f,0),p-V.Y*.096f,.022f,cyan);
            }
        }
        static void BlastZone(Art a)
        {
            for(int i=0;i<64;i++){
                float t=i*M.Two/64,f=(i+1)*M.Two/64;
                Arc(a,t,f,.068f,.91f,1,0x8c1729);
                Arc(a,t,f,.073f,.931f,.983f,0xff3426);
                if(i%4!=3){
                    a.Band(Horizon(t,.078f,.983f),Horizon(f,.078f,.983f),
                           Horizon(f,.16f,.983f),Horizon(t,.16f,.983f),0xc21030,0xff7541);
                }
                if(i%4==0){
                    a.Tri(Horizon(t-.047f,.07f,.89f),Horizon(t+.047f,.07f,.89f),Horizon(t,.07f,.767f),0xff4028);
                    a.Tri(Horizon(t-.047f,.16f,.982f),Horizon(t+.047f,.16f,.982f),
                          Horizon(t,.376f,.982f),0xff4620);
                }
                if(i%16==0)Arc(a,t-.016f,t+.016f,.066f,.194f,.628f,0xff2927);
            }
            a.Disc(V.Y*.063f,V.X*.144f,V.Z*.144f,24,0x8a1626);
            a.Disc(V.Y*.067f,V.X*.092f,V.Z*.092f,24,0xff5220);
        }
        static void BlastCountdown(Art a)
        {
            for(int i=0;i<48;i++){
                float t=i*M.Two/48,f=t+M.Two/48;
                Arc(a,t,f,.089f,.89f,1,0xff331e);
                Arc(a,t,f,.095f,.921f,.96f,0xffcb58);
            }
        }
    }
}
