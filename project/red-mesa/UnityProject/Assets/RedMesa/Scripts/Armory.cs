namespace RedMesa
{
    public static partial class Models
    {
        // All receivers share their grip position, the sight axis at y = .157
        // and the muzzle plane at z = .48. Keep the centre of each optic clear.
        static void ScatterGun(Art a)
        {
            const int ember=0xfc4122, brass=0xffae30, hot=0xffdf68, black=0x1b273a, alloy=0x536077;
            a.Hull(0,-.023f,-.255f,.16f,.163f,.195f,.031f,black);
            a.Hull(0,-.013f,-.202f,.188f,.161f,.145f,.034f,ember);
            a.Hull(0,-.013f,-.275f,.201f,.173f,.021f,.034f,alloy);
            a.Hull(0,-.011f,-.092f,.211f,.199f,.211f,.041f,black);
            a.Hull(0,-.001f,-.083f,.218f,.193f,.156f,.041f,ember);
            a.Hull(0,.004f,.013f,.208f,.167f,.088f,.029f,alloy);
            a.Hull(0,.001f,.15f,.194f,.148f,.219f,.028f,black);
            // A short bank of four hexagonal barrels, enclosed by two straps.
            for(int s=-1;s<=1;s+=2){
                for(int k=-1;k<=1;k+=2){
                    V o=new V(.047f*s,.041f*k,0);
                    a.Tube(o+V.Z*.22f,o+V.Z*.474f,.045f,.043f,10,alloy);
                    a.Tube(o+V.Z*.355f,o+V.Z*.446f,.048f,.047f,10,black);
                    a.Tube(o+V.Z*.38f,o+V.Z*.393f,.049f,.049f,10,brass);
                    a.Disc(o+V.Z*.475f,V.X*.033f,V.Y*.033f,10,black);
                    a.Disc(o+V.Z*.476f,V.X*.017f,V.Y*.017f,10,hot);
                }
                a.Box(s*.092f,-.003f,.194f,.022f,.084f,.127f,ember);
                a.Box(s*.076f,.06f,.164f,.057f,.035f,.14f,ember);
                for(int i=0;i<5;i++)
                    a.Box(s*.078f,.079f,.106f+.03f*i,.046f,.009f,.014f,black);
                // Visible cartridge rack on both sides of the breech.
                a.Hull(s*.117f,-.018f,-.078f,.035f,.109f,.17f,.011f,black);
                for(int j=0;j<4;j++){
                    V o=new V(s*.127f,0,-.136f+j*.039f);
                    a.Tube(o-V.Y*.045f,o+V.Y*.018f,.017f,.017f,9,ember);
                    a.Tube(o+V.Y*.018f,o+V.Y*.044f,.018f,.018f,9,brass);
                    a.Tube(o+V.Y*.044f,o+V.Y*.049f,.02f,.02f,9,hot);
                }
                a.Hull(s*.044f,.087f,-.138f,.053f,.052f,.062f,.009f,black);
                a.Box(s*.044f,.119f,-.143f,.024f,.021f,.029f,alloy);
                a.Panel(s*.044f,.12f,-.159f,.016f,.014f,hot);
                a.Box(s*.057f,.062f,-.228f,.018f,.022f,.08f,brass);
            }
            a.Hull(0,0,.26f,.229f,.201f,.083f,.038f,ember);
            a.Hull(0,0,.326f,.218f,.189f,.043f,.038f,black);
            a.Box(0,.097f,.007f,.068f,.021f,.369f,black);
            for(int i=0;i<6;i++)a.Box(0,.112f,.042f*i-.056f,.048f,.013f,.022f,alloy);
            a.Box(0,.105f,.281f,.052f,.025f,.038f,black);
            a.Box(0,.125f,.273f,.013f,.022f,.022f,hot);
            a.Panel(0,.012f,-.287f,.118f,.049f,black);
            for(int i=-2;i<=2;i++)a.Panel(i*.021f,.012f,-.29f,.013f,.025f,hot);
            SupportArm(a);
        }

        static V Optic(float angle,float radius,float z)
        {return new V(M.Cos(angle)*radius,.157f+M.Sin(angle)*radius,z);}

        // Open polygonal optic. Its near and far rims both frame the camera ray.
        static void RailScope(Art a,float near,float far,float outside,float inside,int shell,int face)
        {
            for(int i=0;i<16;i++){
                float t=(i+.5f)*M.Two/16,f=t+M.Two/16;
                V a0=Optic(t,outside,near),b0=Optic(f,outside,near);
                V a1=Optic(t,inside,near),b1=Optic(f,inside,near);
                V delta=V.Z*(far-near);
                V normal=new V(M.Cos((t+f)*.5f),M.Sin((t+f)*.5f),0);
                a.Quad(a0,b0,b1,a1,face);
                a.Quad(a0+delta,b0+delta,b1+delta,a1+delta,face);
                a.Quad(a0,b0,b0+delta,a0+delta,a.Lit(shell,normal));
                a.Quad(a1,b1,b1+delta,a1+delta,a.Lit(0x2c3655,-normal));
            }
        }
        static void RailGun(Art a)
        {
            const int metal=0x1c1b3b,electric=0x6742ed,ceramic=0xd3ddff,violet=0xcd99ff,sky=0x5cfbff;
            a.Hull(0,-.025f,-.216f,.137f,.133f,.271f,.024f,metal);
            a.Hull(0,-.008f,-.245f,.146f,.121f,.11f,.024f,electric);
            a.Hull(0,-.003f,-.116f,.16f,.159f,.163f,.029f,ceramic);
            a.Hull(0,-.008f,-.033f,.173f,.163f,.03f,.027f,metal);
            a.Hull(0,-.017f,.086f,.141f,.129f,.192f,.023f,electric);
            a.Hull(0,-.016f,.17f,.163f,.126f,.063f,.03f,metal);
            a.Hull(0,.077f,-.045f,.081f,.066f,.168f,.011f,metal);
            // Parallel rails and the exposed core.
            a.Tube(V.Z*.162f,V.Z*.473f,.019f,.015f,8,sky,true);
            for(int s=-1;s<=1;s+=2){
                a.Hull(s*.041f,0,.316f,.037f,.091f,.307f,.012f,metal);
                a.Hull(s*.048f,.016f,.328f,.038f,.069f,.185f,.009f,ceramic);
                a.Box(s*.029f,.047f,.318f,.011f,.009f,.28f,violet);
                a.Box(s*.047f,.002f,.447f,.047f,.111f,.035f,electric);
                a.Box(s*.077f,-.009f,-.117f,.02f,.075f,.141f,metal);
                for(int i=0;i<5;i++){
                    float z=-.16f+.025f*i;
                    a.Box(s*.089f,.002f,z,.009f,.034f,.015f,i%2==0?sky:violet);
                }
                a.Box(s*.056f,.042f,-.247f,.014f,.017f,.078f,sky);
            }
            a.Box(0,.044f,-.268f,.073f,.03f,.09f,metal);
            for(int i=0;i<3;i++)a.Box(0,.06f,-.295f+i*.023f,.044f,.006f,.012f,violet);
            RailScope(a,-.138f,-.111f,.085f,.065f,metal,0x201e42);
            RailScope(a,-.111f,.068f,.079f,.066f,electric,ceramic);
            RailScope(a,.068f,.128f,.087f,.066f,metal,metal);
            RailScope(a,-.141f,-.139f,.072f,.068f,violet,0xa378ff);
            RailScope(a,.022f,.033f,.081f,.078f,ceramic,ceramic);
            for(int j=0;j<4;j++){
                V n=new V(M.Cos(M.Pi*.5f*j),M.Sin(M.Pi*.5f*j),0);
                V c=new V(0,.157f,-.143f);
                a.Tube(c+n*.064f,c+n*.077f,.0023f,.0023f,6,sky,true);
            }
            a.Tube(new V(-.076f,.157f,-.062f),new V(-.103f,.157f,-.062f),.029f,.027f,10,metal);
            a.Tube(new V(-.097f,.157f,-.062f),new V(-.101f,.157f,-.062f),.028f,.028f,10,sky,true);
            SupportArm(a);
        }
    }
}
