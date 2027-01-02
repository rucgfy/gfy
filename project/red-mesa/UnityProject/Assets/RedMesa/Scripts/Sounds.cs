using System;
namespace RedMesa
{
    // Short synthesised game effects. No music or external audio files.
    public static class Sounds
    {
        public const int Rate=24000;
        public static float[] Samples(Sfx id)
        {
            float[] lengths={.19f,.23f,.46f,.48f,.16f,.33f,.44f,.28f,.14f,.47f,.76f,
                .49f,.59f,.55f,.47f,.40f,.81f};
            float[] pcm=new float[(int)(Rate*lengths[(int)id])];
            var noise=new Random(7+(int)id);
            float low=0;
            for(int i=0;i<pcm.Length;i++){
                float t=i/(float)Rate,k=i/(float)pcm.Length;
                float n=(float)noise.NextDouble()*2-1;
                low+=(n-low)*.21f;
                float v=0;
                switch(id){
                case Sfx.Shot:case Sfx.Impact:case Sfx.Kill:
                    v=(n*.34f+M.Sin(t*M.Two*(171-459*t))*.76f+low)*Fall(t,27);
                    v+=M.Sin(t*M.Two*(1640-6023*t))*.17f*Fall(t,46);
                    if(id==Sfx.Impact)v+=.24f*M.Sin(t*M.Two*1160)*Fall(t,18);
                    if(id==Sfx.Kill)v+=(low*1.55f+M.Sin(t*M.Two*(96-102*t))*.38f)*Fall(t,7);
                    break;
                case Sfx.Reload:case Sfx.Ready:
                    float tap=t>.31f?t-.31f:t>.086f?t-.086f:t;
                    v=(n*.46f+M.Sin(tap*M.Two*(id==Sfx.Ready?602:322))*.36f)*Fall(tap,61);
                    break;
                case Sfx.Dash:v=(.67f*low+.18f*M.Sin(t*M.Two*(144+495*t)))*M.Sin(k*M.Pi);break;
                case Sfx.Hit:v=(low+M.Sin(t*M.Two*(92-88*t))*.58f)*Fall(t,8);break;
                case Sfx.Plasma:v=(.16f*M.Sin(t*M.Two*(518-852*t))+.16f*low)*Fall(t,11);break;
                case Sfx.Select:v=.34f*M.Sin(t*M.Two*(768+420*t))*Fall(t,28);break;
                case Sfx.Clear:v=(.25f*M.Sin(t*M.Two*(248+897*t))+.24f*low)*M.Sin(k*M.Pi);break;
                case Sfx.Fail:v=.51f*M.Sin(t*M.Two*(173-101*t))*Fall(t,4);break;
                case Sfx.Scatter:
                    // A short broad report, followed by the cycling mechanism.
                    v=(.61f*n+1.26f*low)*Fall(t,16)+.64f*M.Sin(t*M.Two*(113-176*t))*Fall(t,12);
                    if(t>.19f&&t<.27f)v+=.65f*(n-low)*Fall(t-.19f,42);
                    if(t>.28f)v+=(.69f*n+.35f*M.Sin(t*M.Two*359))*Fall(t-.28f,54);
                    break;
                case Sfx.Rail:
                    v=(n*.46f+M.Sin(t*M.Two*(211-440*t))*.74f)*Fall(t,22);
                    v+=.47f*M.Sin(M.Two*(340*t+147*(1-Fall(t,15))))*Fall(t,7);
                    v+=.19f*M.Sin(M.Two*(810*t+243*(1-Fall(t,11))))*Fall(t,9);
                    break;
                case Sfx.Pulse:
                    v=.62f*M.Sin(M.Two*(50*t+26*(1-Fall(t,18))))*Fall(t,5);
                    v+=.78f*low*Fall(t,7)+.13f*(n-low)*Fall(t,3)*M.Sin(73*t);
                    break;
                case Sfx.Capture:
                    v=.33f*M.Sin(M.Two*(393*t+834*t*t))*M.Sin(k*M.Pi)*Fall(t,2);
                    v+=.25f*M.Sin(M.Two*(1325*t+44*t*t))*Fall(t,8);
                    break;
                case Sfx.Alarm:
                    float blink=t<.18f?t:t-.18f;
                    v=.32f*M.Sin(M.Two*(905*blink-477*blink*blink))*Fall(blink,13)*M.Clamp(blink*400);
                    break;
                case Sfx.Blast:
                    v=(1.64f*low+.34f*n)*Fall(t,5)+.71f*M.Sin(M.Two*(56*t+6*(1-Fall(t,19))))*Fall(t,6);
                    if(t>.098f)v+=low*.67f*Fall(t-.098f,5);
                    break;
                }
                pcm[i]=M.Clamp(v,-1,1)*.41f*M.Clamp((1-k)*12)*M.Clamp(i*.16f);
            }
            return pcm;
        }
        static float Fall(float t,float exponent) {return (float)Math.Exp(-t*exponent);}
    }
}
