using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;

namespace RedMesa
{
    // Coordinates match Unity. Distances are in metres and angles are in radians.
    public struct V
    {
        public float x,y,z;
        public V(float x, float y, float z) { this.x=x; this.y=y; this.z=z; }
        public static readonly V Zero = new V(), X = new V(1,0,0), Y = new V(0,1,0), Z = new V(0,0,1), One = new V(1,1,1);
        public static V operator +(V a, V b) { return new V(a.x+b.x,a.y+b.y,a.z+b.z); }
        public static V operator -(V a, V b) { return new V(a.x-b.x,a.y-b.y,a.z-b.z); }
        public static V operator -(V a) { return new V(-a.x,-a.y,-a.z); }
        public static V operator *(V a, float f) { return new V(a.x*f,a.y*f,a.z*f); }
        public static V operator *(V a, V b) { return new V(a.x*b.x,a.y*b.y,a.z*b.z); }
        public static V operator /(V a, float f) { return a*(1/f); }
        public static float Dot(V a, V b) { return a.x*b.x+a.y*b.y+a.z*b.z; }
        public static V Cross(V a, V b) { return new V(a.y*b.z-a.z*b.y,a.z*b.x-a.x*b.z,a.x*b.y-a.y*b.x); }
        public float Sqr { get { return Dot(this,this); } }
        public float Length { get { return (float)Math.Sqrt(Sqr); } }
        public V Unit { get { float m=Length; return m>0.00001f?this/m:Zero; } }
        public V Flat { get { return new V(x,0,z); } }
        public static V Mix(V a,V b,float t) { return a+(b-a)*t; }
    }

    public static class M
    {
        public const float Pi=(float)Math.PI, Two=Pi*2, Deg=Pi/180;
        public static float Sin(float a) { return (float)Math.Sin(a); }
        public static float Cos(float a) { return (float)Math.Cos(a); }
        public static float Tan(float a) { return (float)Math.Tan(a); }
        public static float Atan(float x,float z) { return (float)Math.Atan2(x,z); }
        public static float Clamp(float a,float lo=0,float hi=1) { return a<lo?lo:a>hi?hi:a; }
        public static float Dec(float a,float dt) { return Math.Max(a-dt,0); }
        public static float Exp(float rate,float dt) { return 1-(float)Math.Exp(-rate*dt); }
        public static int RGB(float r,float g,float b) { return ((int)Clamp(r,0,255)<<16)|((int)Clamp(g,0,255)<<8)|(int)Clamp(b,0,255); }
        public static int Tint(int c,float value) { return RGB((c>>16)*value,((c>>8)&255)*value,(c&255)*value); }
        public static int Blend(int a,int b,float k)
        {
            return RGB((a>>16)*(1-k)+(b>>16)*k,((a>>8)&255)*(1-k)+((b>>8)&255)*k,(a&255)*(1-k)+(b&255)*k);
        }
    }

    public struct Pose
    {
        public V p,r,u,f;
        public Pose(V p, V right, V up, V forward) {this.p=p; r=right; u=up; f=forward;}
        public Pose(V p,float yaw=0,float pitch=0,float roll=0)
        {
            this.p=p;
            V h=new V(M.Sin(yaw),0,M.Cos(yaw));
            f=h*M.Cos(pitch)+V.Y*M.Sin(pitch);
            V x=new V(h.z,0,-h.x), y=V.Cross(f,x);
            r=x*M.Cos(roll)+y*M.Sin(roll); u=y*M.Cos(roll)-x*M.Sin(roll);
        }
        public static Pose Aim(V p,V dir)
        {
            V f=dir.Unit;
            V r=V.Cross(Math.Abs(f.y)>.999f?V.Z:V.Y,f).Unit;
            return new Pose(p,r,V.Cross(f,r),f);
        }
        public V Vector(V a) { return r*a.x+u*a.y+f*a.z; }
        public V Point(V a) { return p+Vector(a); }
        public V Local(V a) { a-=p; return new V(V.Dot(a,r),V.Dot(a,u),V.Dot(a,f)); }
        public Pose Child(Pose b) { return new Pose(Point(b.p),Vector(b.r),Vector(b.u),Vector(b.f)); }
    }

    [StructLayout(LayoutKind.Sequential,Pack=1)]
    public struct Vertex
    {
        public byte red,green,blue,alpha;
        public V point;
        public Vertex(V p,int c) {point=p; red=(byte)(c>>16); green=(byte)(c>>8); blue=(byte)c; alpha=255;}
    }

    // Procedural flat-shaded geometry, shared by both renderers. The static props
    // are built once, while the game only changes object transforms.
    public sealed class Art
    {
        public readonly List<Vertex> vertices=new List<Vertex>();
        public Pose local=new Pose(V.Zero);
        public void Tri(V a,V b,V c,int color)
        { Grad(a,b,c,color,color,color); }
        public void Grad(V a,V b,V c,int ca,int cb,int cc)
        {
            vertices.Add(new Vertex(local.Point(a),ca)); vertices.Add(new Vertex(local.Point(b),cb)); vertices.Add(new Vertex(local.Point(c),cc));
        }
        public void Quad(V a,V b,V c,V d,int color)
        { Tri(a,b,c,color); Tri(a,c,d,color); }
        public void Band(V a,V b,V c,V d,int bottom,int top)
        { Grad(a,b,c,bottom,bottom,top); Grad(a,c,d,bottom,top,top); }
        public int Lit(int c,V n)
        {
            n=local.Vector(n);
            float k=V.Dot(n,new V(-.49f,.79f,-.36f));
            float ambient=.72f+.08f*n.y;
            int baseC=M.Tint(c,ambient+Math.Max(0,k)*.38f);
            return k<0?M.Blend(baseC,0x473d62,-k*.22f):baseC;
        }
        public void Box(float x,float y,float z,float w,float h,float d,int c)
        { Box(new V(x,y,z),new V(w,h,d),c); }
        public void Box(V p,V size,int c)
        {
            V x=V.X*(size.x*.5f),y=V.Y*(size.y*.5f),z=V.Z*(size.z*.5f);
            Quad(p-x-y-z,p+x-y-z,p+x+y-z,p-x+y-z,Lit(c,-V.Z));
            Quad(p+x-y+z,p-x-y+z,p-x+y+z,p+x+y+z,Lit(c,V.Z));
            Quad(p-x-y+z,p-x-y-z,p-x+y-z,p-x+y+z,Lit(c,-V.X));
            Quad(p+x-y-z,p+x-y+z,p+x+y+z,p+x+y-z,Lit(c,V.X));
            Quad(p-x+y-z,p+x+y-z,p+x+y+z,p-x+y+z,Lit(c,V.Y));
            Quad(p-x-y+z,p+x-y+z,p+x-y-z,p-x-y-z,Lit(c,-V.Y));
        }
        // Octagonal fuselage with a chamfer along the Z axis.
        public void Hull(float x,float y,float z,float w,float h,float d,float cut,int c)
        {
            V p=new V(x,y,z),off=V.Z*(d*.5f);
            float a=w*.5f,b=h*.5f,t=Math.Min(Math.Min(a,b),cut);
            V[] v={new V(-a+t,-b,0),new V(a-t,-b,0),new V(a,-b+t,0),new V(a,b-t,0),
                new V(a-t,b,0),new V(-a+t,b,0),new V(-a,b-t,0),new V(-a,-b+t,0)};
            for(int i=0;i<8;i++){
                V l=p+v[i],r=p+v[(i+1)%8];
                Quad(l-off,r-off,r+off,l+off,Lit(c,V.Cross(r-l,V.Z).Unit));
                Tri(p-off,l-off,r-off,Lit(c,-V.Z)); Tri(p+off,l+off,r+off,Lit(c,V.Z));
            }
        }
        public void Tube(V start,V end,float rad0,float rad1,int sides,int c,bool flat=false)
        {
            Pose basis=Pose.Aim(start,end-start);
            V before=basis.r;
            for(int i=1;i<=sides;i++){
                float a=i*M.Two/sides;
                V next=basis.r*M.Cos(a)+basis.u*M.Sin(a);
                Quad(start+before*rad0,start+next*rad0,end+next*rad1,end+before*rad1,flat?c:Lit(c,(before+next).Unit));
                Tri(start,start+next*rad0,start+before*rad0,flat?c:Lit(c,-basis.f));
                Tri(end,end+before*rad1,end+next*rad1,flat?c:Lit(c,basis.f));
                before=next;
            }
        }
        public void Disc(V p,V x,V y,int n,int color)
        {
            V before=x;
            for(int i=1;i<=n;i++){
                V next=x*M.Cos(M.Two*i/n)+y*M.Sin(M.Two*i/n);
                Tri(p,p+before,p+next,color); before=next;
            }
        }
        public void Line(V a,V b,float radius,int c) { Tube(a,b,radius,radius,5,c); }
        public void Floor(float x,float z,float w,float d,int c,float y=.006f)
        { V p=new V(x,y,z),a=V.X*(w/2),b=V.Z*(d/2); Quad(p-a-b,p+a-b,p+a+b,p-a+b,c); }
        public void Panel(float x,float y,float z,float w,float h,int c)
        { V p=new V(x,y,z),a=V.X*(w/2),b=V.Y*(h/2); Quad(p-a-b,p+a-b,p+a+b,p-a+b,c); }

        // Stencil digits on the architecture and the cargo containers.
        static readonly string[] digits={"7555557","2622227","7174447","7171117","5571111","7471117","7475557","7111111","7575557","7571117"};
        public void Number(string value,V anchor,V x,V y,int color)
        {
            foreach(char ch in value){
                string pattern=digits[ch-'0'];
                for(int j=0;j<7;j++) for(int i=0;i<3;i++){
                    if(((pattern[j]-'0') & (4>>i))==0) continue;
                    V p=anchor+x*i+y*(6-j);
                    Quad(p,p+x,p+x+y,p+y,color);
                }
                anchor+=x*4;
            }
        }
    }
}
