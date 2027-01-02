namespace RedMesa
{
    public static partial class Models
    {
        static void Equipment(Art a,Model id)
        {
            switch(id){
            case Model.Gun: Carbine(a); break;
            case Model.ScatterGun: ScatterGun(a); break;
            case Model.RailGun: RailGun(a); break;
            case Model.Rusher: Rusher(a); break;
            case Model.BeaconPad: BeaconPad(a); break;
            case Model.BeaconField: case Model.BeaconPowered: BeaconField(a,id==Model.BeaconPowered); break;
            case Model.BeaconCrystal: BeaconCrystal(a); break;
            case Model.BeaconProgress: BeaconProgress(a); break;
            case Model.ShockRing: ShockRing(a); break;
            case Model.ShockArc: ShockArc(a); break;
            case Model.BlastZone: BlastZone(a); break;
            case Model.BlastCountdown: BlastCountdown(a); break;
            case Model.RailTrace:
                for(int i=0;i<8;i++){
                    V left=V.X*M.Cos(i*M.Pi/4)+V.Y*M.Sin(i*M.Pi/4);
                    V right=V.X*M.Cos((i+1)*M.Pi/4)+V.Y*M.Sin((i+1)*M.Pi/4);
                    a.Band(left*.024f,right*.024f,V.Z+right*.01f,V.Z+left*.01f,
                        i%2==0?0xf5dfff:0x9965ff,0x62ffff);
                }
                break;
            case Model.Torso:
                a.Hull(0,-.52f,0,.43f,.56f,.275f,.082f,ink);
                a.Hull(0,-.37f,.006f,.53f,.38f,.31f,.081f,orange);
                a.Hull(0,-.212f,0,.44f,.118f,.34f,.037f,steel);
                a.Hull(0,-.693f,0,.456f,.108f,.32f,.024f,steel);
                a.Hull(0,-.795f,0,.417f,.15f,.298f,.056f,ink);
                a.Hull(0,-.424f,-.178f,.38f,.422f,.212f,.056f,steel);
                a.Hull(0,-.427f,-.273f,.331f,.354f,.103f,.038f,ink);
                a.Hull(0,-.427f,-.322f,.261f,.236f,.026f,.031f,0x2f6577);
                a.Number("07",new V(-.094f,-.504f,-.337f),V.X*.027f,V.Y*.022f,ivory);
                a.Panel(0,-.298f,-.33f,.183f,.018f,light);
                for(int s=-1;s<=1;s+=2){
                    a.Box(s*.191f,-.405f,-.215f,.048f,.28f,.134f,ivory);
                    a.Hull(s*.155f,-.703f,-.165f,.124f,.143f,.136f,.014f,ink);
                    a.Panel(s*.155f,-.68f,-.236f,.082f,.025f,orange);
                    a.Box(s*.14f,-.579f,-.323f,.026f,.043f,.007f,light);
                }
                a.Line(new V(-.157f,-.29f,-.203f),new V(-.157f,.017f,-.203f),.01f,ink);
                a.Line(new V(-.157f,.017f,-.203f),new V(-.157f,.052f,-.203f),.011f,orange);
                break;
            case Model.Helmet:
                a.Hull(0,0,0,.349f,.371f,.326f,.071f,0x293851);
                a.Hull(0,.044f,-.006f,.378f,.303f,.36f,.073f,ivory);
                a.Hull(0,-.011f,.078f,.386f,.175f,.271f,.038f,teal);
                a.Hull(0,.091f,.121f,.402f,.055f,.219f,.022f,orange);
                a.Box(0,.124f,-.019f,.074f,.157f,.352f,orange);
                a.Hull(0,-.03f,-.182f,.242f,.092f,.037f,.017f,ink);
                a.Panel(0,-.022f,-.202f,.171f,.023f,light);
                for(int s=-1;s<=1;s+=2){
                    a.Hull(s*.18f,-.051f,-.046f,.079f,.174f,.178f,.025f,steel);
                    a.Box(s*.184f,-.042f,-.141f,.047f,.067f,.015f,orange);
                }
                break;
            case Model.UpperArm:
            case Model.Forearm:
            case Model.Thigh:
            case Model.Shin:
                bool leg=id==Model.Thigh||id==Model.Shin;
                bool upper=id==Model.Thigh||id==Model.UpperArm;
                float width=leg?.113f:.089f;
                a.Tube(-V.Z*.08f,V.Z*1.08f,width,width*.79f,8,ink);
                a.Tube(V.Z*.05f,V.Z*.74f,width*1.06f,width,8,leg?steel:orange);
                a.Tube(V.Z*.17f,V.Z*.30f,width*1.09f,width*1.08f,8,upper?ivory:teal);
                a.Tube(V.Z*.84f,V.Z*.94f,width*.96f,width*.93f,8,leg?orange:steel);
                break;
            case Model.Boot:
                a.Hull(0,.087f,.047f,.209f,.153f,.327f,.039f,ink);
                a.Box(0,.031f,.04f,.22f,.047f,.33f,steel);
                a.Panel(0,.098f,-.119f,.112f,.03f,orange);
                break;
            case Model.Scout: case Model.Sniper: case Model.Warden: Drone(a,id); break;
            case Model.Lens: case Model.HotLens:
                bool hot=id==Model.HotLens;
                a.Tube(V.Z*.383f,V.Z*.411f,.219f,.194f,12,hot?0xffbf17:0xdc1234,true);
                a.Disc(V.Z*.414f,V.X*.149f,V.Y*.149f,16,hot?0xffffd2:0xff3741);
                a.Disc(V.Z*.417f,V.X*.087f,V.Y*.087f,12,0xffffec);
                a.Panel(0,0,.421f,hot?1.12f:.59f,hot?.035f:.011f,hot?0xffffb4:0xff6e56);
                break;
            case Model.Rotor:
                for(int i=0;i<3;i++){
                    a.local=new Pose(V.Zero,0,0,i*M.Two/3);
                    V b=new V(-.35f,1,0),c=new V(.37f,1,0);
                    a.Quad(-V.X*.07f,V.X*.07f,c,b,steel);
                    a.Quad(b,c,new V(.42f,5.74f,0),new V(.23f,5.74f,0),0xffedda);
                    a.Quad(new V(.23f,5.74f,0),new V(.42f,5.74f,0),new V(.44f,6.4f,0),new V(.32f,6.4f,0),orange);
                }
                a.Tube(-V.Z*.34f,V.Z*.33f,.42f,.42f,10,ivory);
                break;
            case Model.Shade:
                a.Disc(V.Zero,V.X,V.Z*.71f,16,0x80636a);
                a.Disc(V.Y*.002f,V.X*.7f,V.Z*.52f,16,0x654f5c);
                break;
            case Model.Bolt: case Model.HotBolt:
                int outer=id==Model.Bolt?0xff4321:0xee1950;
                a.Tube(-V.Z*.83f,V.Zero,.018f,.148f,7,outer,true);
                a.Tube(V.Zero,V.Z*.18f,.148f,.045f,7,0xff9a14,true);
                a.Tube(V.Z*.14f,V.Z*.19f,.091f,.071f,8,0xffffc3,true);
                for(int i=0;i<3;i++){
                    a.local=new Pose(V.Zero,0,0,i*M.Pi/3);
                    a.Tri(V.X*.246f,-V.Z*.61f,-V.X*.246f,outer);
                }
                break;
            case Model.Scrap: a.Box(0,0,0,.12f,.18f,.093f,ink); break;
            case Model.Spark: a.Tube(V.Zero,V.Z*.35f,.052f,.012f,4,0xffef92,true); break;
            case Model.Tracer: a.Tube(V.Zero,V.Z,.008f,.002f,4,0xb4ffff,true); break;
            case Model.Flash: case Model.Muzzle: case Model.ScatterMuzzle: case Model.RailMuzzle:
                int col=id==Model.RailMuzzle?0xaf85ff:id==Model.ScatterMuzzle?0xff6128:id==Model.Muzzle?0x64ffff:0xff8420;
                for(int j=0;j<12;j++){
                    a.local=new Pose(V.Zero,0,0,j*.524f);
                    float len=j%2==0?.18f:.096f;
                    a.Tri(-V.X*.044f,V.X*.044f,V.Y*len+V.Z*(j%3*.09f),col);
                    a.Tri(-V.X*.036f,V.X*.036f,V.Y*(len*.67f)-V.Z*.01f,0xffffdc);
                }
                a.Tube(V.Zero,V.Z*.39f,.061f,0,8,0xffffec,true);
                break;
            }
        }
        static void Drone(Art a,Model id)
        {
            bool boss=id==Model.Warden,sniper=id==Model.Sniper;
            int paint=boss?0x363449:sniper?0x535478:0xffe4b8;
            int red=sniper?0xff9734:0xf63530;
            a.Hull(0,0,0,.97f,.73f,.55f,.21f,ink);
            a.Hull(0,.065f,.043f,.99f,.7f,.5f,.194f,paint);
            a.Hull(0,.312f,.1f,.69f,.19f,.54f,.065f,red);
            a.Hull(0,-.31f,.054f,.59f,.16f,.56f,.045f,steel);
            a.Tube(V.Z*.26f,V.Z*.34f,.355f,.327f,12,ink);
            a.Tube(V.Z*.34f,V.Z*.37f,.295f,.274f,12,red);
            a.Tube(V.Z*.37f,V.Z*.391f,.26f,.25f,12,ink);
            a.Panel(0,.338f,.374f,.22f,.038f,ivory);
            for(int s=-1;s<=1;s+=2){
                a.Box(s*.5f,.015f,0,.34f,.225f,.31f,steel);
                a.Box(s*.557f,.055f,.032f,.11f,.29f,.35f,ink);
                a.local=new Pose(new V(s*.775f,0,-.052f),s*.076f,-.025f,s*(boss?.12f:.27f));
                a.Hull(0,.02f,0,.42f,.48f,.67f,.083f,ink);
                a.Hull(0,.077f,0,.368f,.43f,.71f,.064f,red);
                a.Hull(0,.2f,0,.435f,.23f,.7f,.066f,paint);
                a.Panel(0,.04f,.36f,.22f,.056f,0xffd293);
                for(int i=0;i<3;i++) a.Panel(0,.145f+i*.041f,.353f,.21f,.021f,ink);
                a.Box(.175f*s,.26f,.013f,.065f,sniper?.63f:.34f,.33f,red);
                a.Tube(-V.Y*.129f,-V.Y*.323f,.205f,.184f,8,steel);
                a.Tube(-V.Y*.298f,-V.Y*.366f,.16f,.123f,8,0xff9c27,true);
                a.Tube(-V.Y*.364f,-V.Y*.506f,.101f,.016f,7,0xffffb9,true);
                a.local=new Pose(V.Zero);
                if(sniper||boss){
                    V baseP=new V(.375f*s,-.315f,.03f);
                    a.Tube(baseP,baseP+V.Z*.57f,.118f,.106f,8,steel);
                    a.Tube(baseP+V.Z*.49f,baseP+V.Z*.62f,.123f,.124f,8,ink);
                    a.Tube(baseP+V.Z*.61f,baseP+V.Z*.63f,.08f,.067f,8,red,true);
                }
                if(boss){
                    a.local=new Pose(new V(.52f*s,.47f,-.22f),0,.37f,s*.41f);
                    a.Hull(0,0,0,.39f,.32f,.64f,.056f,red);
                    a.Hull(0,.02f,.322f,.305f,.218f,.06f,.04f,ink);
                    a.Box(0,.02f,.357f,.186f,.052f,.04f,0xff8b27);
                    a.local=new Pose(V.Zero);
                }
            }
        }
        static void Carbine(Art a)
        {
            const int dark=0x19273b,grey=0x475973,white=0xffefd3,amber=0xfb5c21;
            // Receiver, shroud, muzzle brake and the exposed capacitor.
            a.Hull(0,0,-.057f,.149f,.186f,.432f,.032f,dark);
            a.Hull(0,.007f,-.086f,.156f,.14f,.357f,.031f,white);
            a.Hull(0,.002f,-.202f,.164f,.153f,.129f,.034f,amber);
            a.Hull(0,.004f,-.253f,.168f,.165f,.051f,.032f,grey);
            a.Hull(0,-.012f,-.307f,.134f,.142f,.104f,.026f,dark);
            a.Hull(0,.01f,.18f,.123f,.149f,.258f,.023f,grey);
            a.Hull(0,.01f,.206f,.132f,.142f,.181f,.022f,amber);
            a.Hull(0,.016f,.287f,.138f,.16f,.041f,.026f,dark);
            a.Tube(V.Z*.302f,V.Z*.432f,.038f,.038f,10,grey);
            a.Tube(V.Z*.368f,V.Z*.406f,.044f,.044f,10,light,true);
            a.Tube(V.Z*.397f,V.Z*.479f,.053f,.045f,10,dark);
            a.Box(0,.082f,.032f,.071f,.023f,.459f,dark);
            for(int i=0;i<16;i++)a.Box(0,.097f,-.152f+i*.026f,.084f,.009f,.015f,grey);
            a.Box(0,.082f,.263f,.053f,.043f,.044f,dark);
            a.Box(0,.11f,.265f,.014f,.023f,.014f,light);
            for(int s=-1;s<=1;s+=2){
                a.Box(.079f*s,.014f,-.024f,.014f,.071f,.189f,dark);
                a.Box(.087f*s,.018f,-.024f,.006f,.028f,.15f,0x30566a);
                a.Box(.091f*s,.018f,-.026f,.004f,.015f,.136f,light);
                for(int j=0;j<4;j++)a.Box(.067f*s,.045f,.14f+j*.035f,.009f,.036f,.015f,dark);
                a.Box(.059f*s,.109f,-.033f,.018f,.053f,.069f,dark);
                // Open reflex sight, including a split hood that frames the reticle.
                a.Box(.046f*s,.151f,-.04f,.012f,.081f,.042f,grey);
                a.Box(.046f*s,.16f,-.064f,.008f,.036f,.006f,light);
                a.Box(.036f*s,.193f,-.04f,.03f,.012f,.042f,dark);
                a.Box(.04f*s,.074f,-.202f,.018f,.021f,.077f,dark);
                a.Box(.04f*s,.086f,-.202f,.009f,.004f,.063f,light);
            }
            a.Hull(0,.102f,-.041f,.127f,.039f,.114f,.01f,dark);
            a.Hull(0,.113f,-.099f,.069f,.011f,.009f,.002f,light);
            a.Hull(0,.011f,-.283f,.101f,.083f,.022f,.016f,grey);
            a.Hull(0,.013f,-.296f,.081f,.059f,.006f,.009f,dark);
            a.Number("07",new V(-.027f,-.004f,-.3f),V.X*.0075f,V.Y*.0054f,light);
            SupportArm(a);
        }
        static void SupportArm(Art a)
        {
            const int dark=0x19273b,grey=0x475973,amber=0xfb5c21;
            V wrist=new V(-.104f,-.119f,.159f);
            a.Tube(new V(-.247f,-.32f,-.089f),wrist,.085f,.062f,8,grey);
            a.Tube(new V(-.164f,-.205f,.059f),wrist,.081f,.074f,8,amber);
            a.Tube(new V(-.13f,-.158f,.112f),wrist,.078f,.073f,8,dark);
            a.Hull(-.063f,-.09f,.191f,.143f,.118f,.143f,.031f,dark);
            for(int i=0;i<4;i++)a.Hull(-.085f,-.05f,.133f+i*.032f,.062f,.079f,.031f,.018f,grey);
            a.Line(new V(-.105f,-.073f,.126f),new V(-.086f,.013f,.185f),.026f,dark);
        }
    }
}
