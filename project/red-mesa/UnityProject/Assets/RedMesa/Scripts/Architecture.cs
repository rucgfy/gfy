using System;
namespace RedMesa
{
    public static partial class Models
    {
        const int ink=0x282639,steel=0x45506a,ivory=0xfff2cf,orange=0xff662e,teal=0x237b88,light=0x8dfbff;

        static void Cargo(Art a,bool tall)
        {
            int body=tall?0x258692:0xd7793b;
            a.Box(0,0,0,.98f,.88f,.96f,body);
            a.Box(0,-.427f,0,1,.14f,1,ink);
            a.Box(0,.445f,0,1,.11f,1,tall?0x44546a:ivory);
            a.Box(0,.5f,0,.84f,.014f,.82f,body);
            for(int i=-1;i<=1;i+=2){
                a.Box(i*.465f,0,0,.065f,.92f,.99f,steel);
                a.Box(0,0,i*.483f,.88f,.57f,.012f,tall?0x145769:0x974132);
                for(int k=-3;k<=3;k++){
                    a.Box(k*.114f,0,i*.493f,.079f,.54f,.015f,body);
                    a.Box(i*.498f,0,k*.12f,.018f,.54f,.088f,body);
                }
                for(int j=-1;j<=1;j+=2){
                    a.Box(j*.412f,.01f,i*.497f,.039f,.8f,.035f,ivory);
                    a.Box(i*.445f,j*.4f,0,.11f,.13f,1.023f,0x263141);
                    a.Box(i*.495f,j*.4f,0,.02f,.038f,.3f,orange);
                }
                a.Box(0,.08f,i*.503f,.37f,.32f,.012f,tall?0x20505a:ink);
                if(tall){
                    a.Number("07",new V(i*.115f,-.044f,i*.511f),-V.X*i*.033f,V.Y*.036f,ivory);
                } else {
                    for(int k=-1;k<=1;k++){
                        V p=new V(k*.102f,-.007f,i*.511f);
                        a.Quad(p-V.X*.048f,p+V.X*.012f,p+V.X*.074f+V.Y*.17f,p+V.X*.014f+V.Y*.17f,0xffb948);
                    }
                }
                a.Box(0,.33f,i*.49f,.24f,.038f,.03f,light);
            }
            // Footprint and hard-edged shadow projected along the sun.
            a.Floor(.04f,.04f,1.17f,1.16f,0x655363,-.493f);
            V v=new V(.48f,-.491f,-.48f);
            a.Quad(v,v+new V(.48f,0,.31f),v+new V(.48f,0,1.3f),v+V.Z*.99f,0x7d6570);
            a.Quad(v+V.Z*.99f,v+new V(.48f,0,1.3f),v+new V(-.5f,0,1.3f),v+new V(-.97f,0,.99f),0x7d6570);
        }

        static void Deck(Art a)
        {
            Random rand=new Random(17);
            a.Box(0,-.55f,0,30,1,30,0x453647);
            for(int i=-5;i<5;i++)for(int j=-5;j<5;j++){
                int ground=(i==-1||i==0)?0xbe916c:Math.Abs(i+.5f)>3?0x8a7674:0xc5a184;
                a.Floor(i*3+1.5f,j*3+1.5f,2.977f,2.977f,M.Tint(ground,rand.Next(97,104)*.01f),0);
                for(int k=0;k<4;k++){
                    float x=i*3+.14f+(k%2)*2.72f,z=j*3+.14f+(k/2)*2.72f;
                    a.Floor(x,z,.057f,.057f,0x735c56,.002f);
                }
                for(int k=0;k<5;k++){
                    float x=i*3+(float)rand.NextDouble()*3,z=j*3+(float)rand.NextDouble()*3;
                    a.Floor(x,z,(float)rand.NextDouble()*.54f+.05f,.025f,M.Tint(ground,k%2==0?1.09f:.89f),.003f);
                }
            }
            for(int s=-1;s<=1;s+=2){
                a.Floor(2.68f*s,0,.075f,29,0xffe5b9);
                a.Floor(2.51f*s,0,.13f,29,0xe88334);
                a.Floor(10.3f*s,0,.17f,29,0xeabb82);
                a.Floor(0,s*10.55f,21,.09f,0xf2d5a8);
                for(int k=-7;k<=7;k++) {
                    a.Floor(2.95f*s,k*2,.29f,.11f,0xffe5b9);
                    a.Floor(10.61f*s,k*2,.22f,1.22f,0xeabb82);
                }
                for(int k=-3;k<=3;k++) {
                    a.Floor(s*9,k*4,.38f,3.6f,0x5d5359);
                    for(int j=-6;j<=6;j++)a.Floor(s*9,k*4+j*.25f,.32f,.05f,0x85716b,.009f);
                }
            }
            for(int i=-5;i<=5;i++)a.Floor(0,i*2.55f,.082f,1.24f,0xffd294,.01f);
            // Landing zone and perimeter.
            for(int i=0;i<40;i++){
                float r=i*M.Two/40,n=r+M.Two/40*.9f;
                a.Quad(Horizon(r,.016f,3.6f),Horizon(n,.016f,3.6f),Horizon(n,.016f,3.41f),Horizon(r,.016f,3.41f),0xffdea2);
            }
            for(int i=0;i<4;i++){
                a.local=new Pose(V.Zero,i*M.Pi*.5f);
                for(int k=-3;k<=3;k++){
                    if(k==0&&i%2==0) continue;
                    a.Box(k*4,.41f,14.65f,3.96f,.92f,.72f,0x534957);
                    a.Box(k*4,.8f,14.65f,3.95f,.21f,.84f,0xd9c5a9);
                    a.Panel(k*4,.52f,14.28f,3.3f,.13f,0xe3833e);
                    a.Box(k*4+1.83f,.62f,14.5f,.26f,1.31f,1,steel);
                    a.Box(k*4+1.83f,1.3f,14.5f,.19f,.17f,.44f,light);
                    for(int j=-2;j<=2;j++)a.Box(k*4+j*.39f,.33f,14.28f,.23f,.17f,.06f,ink);
                }
                if(i%2==0) continue;
                for(int s=-1;s<=1;s+=2){
                    a.Box(s*6,1.3f,17,6,4.8f,4.75f,steel);
                    a.Box(s*6,3.8f,17,6.2f,.27f,5,ivory);
                    a.Panel(s*6,2.72f,14.6f,5.86f,1,0x1e3846);
                    for(int w=-2;w<=2;w++) a.Panel(s*6+w*1.09f,2.88f,14.58f,.99f,.42f,0x548b93);
                    a.Box(s*7,4.3f,17,2,1.3f,2,teal);
                    a.Box(s*6,1.42f,14.58f,5.8f,.17f,.09f,orange);
                }
            }
        }
        static void Station(Art a)
        {
            // Two hangar wings and a central tracking dish.
            a.Box(0,2.45f,0,7,7,6.8f,0xc65e36);
            a.Box(0,4.08f,0,7.25f,3.5f,7,0xf5e2c0);
            a.Box(0,5.91f,0,7.74f,.45f,7.56f,ink);
            a.Box(0,6.14f,0,7.6f,.11f,7.5f,orange);
            a.Panel(0,4,-3.51f,6.9f,2.94f,0xe3642e);
            a.Panel(0,4,-3.53f,3.36f,2.94f,0x294254);
            a.Number("07",new V(-1.23f,2.87f,-3.54f),V.X*.35f,V.Y*.322f,ivory);
            a.Panel(0,1.13f,-3.55f,5.6f,2.34f,0x212636);
            for(int k=0;k<9;k++)a.Panel(0,.12f+k*.24f,-3.59f,5.08f,.19f,0x425064);
            for(int s=-1;s<=1;s+=2) {
                a.Box(2.94f*s,1.2f,-3.6f,.46f,2.5f,.61f,steel);
                a.Box(2.94f*s,1.21f,-3.91f,.09f,1.84f,.05f,light);
                a.Box(5.82f*s,1.5f,.95f,4.53f,5.2f,6.4f,teal);
                a.Box(5.82f*s,3.97f,.95f,4.76f,.49f,6.7f,ivory);
                a.Panel(5.82f*s,3,-2.26f,4.41f,1.16f,0x1a2233);
                for(int k=-2;k<=2;k++) a.Panel(5.82f*s+k*.84f,3.11f,-2.27f,.77f,.67f,0x416a7c);
                for(int k=-1;k<=1;k++) a.Panel(2.58f*s,3.94f+k*.34f,-3.56f,.93f,.12f,0x533345);
                float height=s<0?10.8f:8.44f;
                a.Line(new V(s*3,6,0),new V(s*3,height,0),.075f,steel);
                a.Box(s*3,height-.55f,0,.15f,.7f,.15f,ivory);
                a.Box(s*3,height,0,.2f,.2f,.2f,0xff5326);
                a.Box(s*3,7.01f,0,.32f,1.31f,.32f,orange);
                for(int k=0;k<6;k++)a.Box(s*(3.5f+k*.86f),4.49f,-2,.049f,.65f,.05f,ink);
                a.Box(5.66f*s,4.83f,-2,4.4f,.06f,.05f,ink);
            }
            a.Box(0,6.55f,0,2.4f,.74f,2.42f,steel);
            a.Box(0,7.5f,0,.96f,1.4f,1.2f,ivory);
            a.local=Pose.Aim(new V(0,8.14f,0),new V(.64f,.72f,-.49f));
            a.Tube(V.Zero,V.Z*.66f,.67f,2.53f,18,ivory);
            a.Tube(V.Z*.66f,V.Z*.79f,2.54f,2.56f,18,orange);
            a.Tube(V.Z*.79f,V.Z*.8f,2.49f,2.49f,18,0xffebc9);
            for(int i=0;i<3;i++){
                float t=i*M.Two/3;
                a.Line(new V(M.Sin(t)*2.15f,M.Cos(t)*2.15f,.81f),V.Z*2.62f,.051f,steel);
            }
            a.Tube(V.Z*2.46f,V.Z*2.93f,.28f,.18f,8,ink);
        }
    }
}
