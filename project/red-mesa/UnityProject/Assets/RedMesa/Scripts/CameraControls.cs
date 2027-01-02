using System;
using System.Globalization;
using System.IO;

namespace RedMesa
{
    // Windows supplies counts, Unity's legacy mouse axes use 0.1 per count.
    // Both hosts pass accumulated motion, not a velocity, to the simulation.
    public static class CameraControls
    {
        public const float RadiansPerCount=.00215f;
        public const float DefaultSens=.40f,DefaultZoom=.65f,DefaultFov=106,DefaultFilter=6;
        public const string FileName="RedMesa.camera.ini";
        static readonly float[] Min={.05f,.20f,80,0},Max={2,1.20f,120,30},Step={.05f,.05f,1,1};
        public static float Value(Rules r,int row)
        {
            switch(row){
                case 0:return r.mouseSensitivity;
                case 1:return r.zoomSensitivity;
                case 2:return r.horizontalFov;
                default:return r.smoothingMs;
            }
        }
        public static float Fraction(Rules r,int row){return (Value(r,row)-Min[row])/(Max[row]-Min[row]);}
        public static void Adjust(Rules r,int row,float position,int ticks)
        {
            float v=ticks!=0?Value(r,row)+Step[row]*ticks:Min[row]+M.Clamp(position)*(Max[row]-Min[row]);
            Set(r,row,(float)Math.Round(v/Step[row])*Step[row]);
        }
        static void Set(Rules r,int row,float value)
        {
            float v=M.Clamp(value,Min[row],Max[row]);
            switch(row){
                case 0:r.mouseSensitivity=v;break;
                case 1:r.zoomSensitivity=v;break;
                case 2:r.horizontalFov=v;break;
                case 3:r.smoothingMs=v;break;
            }
        }
        public static void Reset(Rules r)
        {
            r.mouseSensitivity=DefaultSens;r.zoomSensitivity=DefaultZoom;r.horizontalFov=DefaultFov;
            r.smoothingMs=DefaultFilter;r.thirdPerson=false;
        }
        public static void Clamp(Rules r)
        {
            for(int i=0;i<4;i++)Set(r,i,Value(r,i));
        }
        public static float Vertical(float horizontal)
        {return 2*M.Atan(M.Tan(horizontal*M.Deg*.5f)*9f/16f,1)/M.Deg;}
        static readonly string[] Keys={"sensitivity","aimMultiplier","fov16x9","smoothingMs","thirdPerson"};
        public static bool Load(Rules r,string path)
        {
            try{
                if(!File.Exists(path))return true;
                foreach(string line in File.ReadAllLines(path)){
                    int split=line.IndexOf('=');
                    if(split<=0)continue;
                    int row=Array.IndexOf(Keys,line.Substring(0,split).Trim());
                    float parsed;
                    if(row<0||!float.TryParse(line.Substring(split+1),NumberStyles.Float,CultureInfo.InvariantCulture,out parsed)
                        ||float.IsNaN(parsed)||float.IsInfinity(parsed))continue;
                    if(row==4)r.thirdPerson=parsed==1;else Set(r,row,parsed);
                }
                return true;
            }catch(IOException){return false;}catch(UnauthorizedAccessException){return false;}
        }
        public static bool Save(Rules r,string path)
        {
            string[] lines=new string[5];
            for(int i=0;i<4;i++)lines[i]=Keys[i]+"="+Value(r,i).ToString("0.###",CultureInfo.InvariantCulture);
            lines[4]=Keys[4]+"="+(r.thirdPerson?"1":"0");
            try{File.WriteAllLines(path,lines);return true;}
            catch(IOException){return false;}catch(UnauthorizedAccessException){return false;}
        }
    }

    public sealed class LookFilter
    {
        V tail;
        public void Reset(){tail=V.Zero;}

        // Integrate a first-order low-pass filter exactly over a frame. Keep
        // the unconsumed displacement so small mouse motions are never lost.
        public V Apply(float x,float y,float seconds,float ms)
        {
            V incoming=new V(x,y,0);
            // Preserve the selected damping for small corrections. At flick
            // speeds phase lag is more visible than noise. Reduce the delay
            // smoothly between 60 and 420 degrees/s. Always pay back the
            // outstanding motion, so a flick never changes the cm/turn.
            if(ms>0&&seconds>0){
                float f=M.Clamp((incoming.Length/seconds/M.Deg-60f)/360f);
                ms*=1-f*f*(3-2*f);
            }
            if(ms<=0||seconds<=0){V whole=incoming+tail;tail=V.Zero;return whole;}
            float t=seconds*1000/ms;
            float decay=(float)Math.Exp(-t);
            V rest=tail*decay+incoming*((1-decay)/t);
            V used=incoming+tail-rest;
            tail=rest;
            if(tail.Sqr<1e-16f){used+=tail;tail=V.Zero;}
            return used;
        }
    }
}
