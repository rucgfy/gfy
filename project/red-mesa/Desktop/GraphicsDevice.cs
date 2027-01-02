using System;
using System.Drawing;
using System.Drawing.Imaging;
using System.Runtime.InteropServices;
using System.ComponentModel;
using System.Collections.Generic;

namespace RedMesa.Desktop
{
    // Minimal Windows compatibility OpenGL renderer. This host doesn't use
    // any Unity binaries, downloaded drivers, or third-party game libraries.
    public sealed class GraphicsDevice : IDisposable
    {
        const string lib="opengl32.dll";
        [DllImport("user32.dll")] static extern IntPtr GetDC(IntPtr h);
        [DllImport("user32.dll")] static extern int ReleaseDC(IntPtr h, IntPtr dc);
        [DllImport("gdi32.dll")] static extern int ChoosePixelFormat(IntPtr dc,byte[] p);
        [DllImport("gdi32.dll")] static extern bool SetPixelFormat(IntPtr dc,int i,byte[] p);
        [DllImport("gdi32.dll")] static extern bool SwapBuffers(IntPtr dc);
        [DllImport(lib)] static extern IntPtr wglCreateContext(IntPtr dc);
        [DllImport(lib)] static extern bool wglMakeCurrent(IntPtr dc,IntPtr ctx);
        [DllImport(lib)] static extern bool wglDeleteContext(IntPtr ctx);
        [DllImport(lib,CharSet=CharSet.Ansi,ExactSpelling=true)] static extern IntPtr wglGetProcAddress(string name);
        [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int SetInterval(int interval);
        [DllImport(lib)] static extern IntPtr glGetString(uint name);
        [DllImport(lib)] static extern void glClearColor(float r,float g,float b,float a);
        [DllImport(lib)] static extern void glClear(int flags);
        [DllImport(lib)] static extern void glViewport(int x,int y,int w,int h);
        [DllImport(lib)] static extern void glMatrixMode(int m);
        [DllImport(lib)] static extern void glLoadIdentity();
        [DllImport(lib)] static extern void glLoadMatrixf(float[] m);
        [DllImport(lib)] static extern void glFrustum(double l,double r,double b,double t,double n,double f);
        [DllImport(lib)] static extern void glEnable(int mode);
        [DllImport(lib)] static extern void glDisable(int mode);
        [DllImport(lib)] static extern void glBlendFunc(int s,int d);
        [DllImport(lib)] static extern void glInterleavedArrays(int format,int stride,IntPtr data);
        [DllImport(lib)] static extern void glDrawArrays(int mode,int first,int count);
        [DllImport(lib)] static extern void glReadPixels(int x,int y,int w,int h,int f,int type,IntPtr p);
        [DllImport(lib)] static extern void glTexImage2D(int target,int lod,int format,int w,int h,int b,int f,int type,IntPtr p);
        [DllImport(lib)] static extern void glTexSubImage2D(int target,int lod,int x,int y,int w,int h,int f,int type,IntPtr p);
        [DllImport(lib)] static extern void glTexParameteri(int target,int name,int value);
        [DllImport(lib)] static extern void glBegin(int mode);
        [DllImport(lib)] static extern void glEnd();
        [DllImport(lib)] static extern void glTexCoord2f(float s,float t);
        [DllImport(lib)] static extern void glVertex2f(float x,float y);
        [DllImport(lib)] static extern void glColor4f(float r,float g,float b,float a);

        readonly IntPtr handle,dc,context;
        readonly Dictionary<Model,GCHandle> buffers=new Dictionary<Model,GCHandle>();
        readonly float[] matrix=new float[16];
        Pose view;
        int width,height,tw,th;
        public bool Synced {get; private set;}
        public string Driver { get {return Marshal.PtrToStringAnsi(glGetString(0x1f01));} }
        public GraphicsDevice(IntPtr window)
        {
            handle=window;
            dc=GetDC(handle);
            var format=new byte[40];
            format[0]=40; format[2]=1; format[4]=37; // double buffer, window, OpenGL
            format[9]=32; format[23]=24;
            int match=ChoosePixelFormat(dc,format);
            if(match==0 || !SetPixelFormat(dc,match,format))throw new Win32Exception();
            context=wglCreateContext(dc);
            if(context==IntPtr.Zero || !wglMakeCurrent(dc,context))throw new Win32Exception();
            var address=wglGetProcAddress("wglSwapIntervalEXT");
            if(address.ToInt64()>3){
                var swap=(SetInterval)Marshal.GetDelegateForFunctionPointer(address,typeof(SetInterval));
                Synced=swap(1)!=0;
            }
            glClearColor(.12f,.4f,.6f,1);
        }
        public void Begin(int w,int h,Pose camera,float verticalFov)
        {
            width=w;height=h;view=camera;
            glViewport(0,0,w,h);
            glClear(0x4100);
            glEnable(0xb71);
            glMatrixMode(0x1701); glLoadIdentity();
            double top=.045*Math.Tan(verticalFov*M.Deg*.5),right=top*w/h;
            glFrustum(-right,right,-top,top,.045,250);
            glMatrixMode(0x1700);
        }
        void Column(int i,V v)
        {
            matrix[i]=V.Dot(v,view.r); matrix[i+1]=V.Dot(v,view.u); matrix[i+2]=-V.Dot(v,view.f);
        }
        public void Draw(Piece part)
        {
            GCHandle mem;
            if(!buffers.TryGetValue(part.model,out mem)){
                mem=GCHandle.Alloc(Models.Make(part.model),GCHandleType.Pinned);
                buffers.Add(part.model,mem);
            }
            Pose pose=part.pose;
            Column(0,pose.r*part.size.x); Column(4,pose.u*part.size.y); Column(8,pose.f*part.size.z);
            Column(12,pose.p-view.p); matrix[15]=1;
            glLoadMatrixf(matrix);
            glInterleavedArrays(0x2a23,0,mem.AddrOfPinnedObject()); // GL_C4UB_V3F
            glDrawArrays(4,0,((Vertex[])mem.Target).Length);
        }
        public void Overlay(Bitmap overlay)
        {
            glDisable(0xb71); glEnable(0xde1); glEnable(0xbe2); glBlendFunc(1,0x303);
            glMatrixMode(0x1701); glLoadIdentity(); glMatrixMode(0x1700); glLoadIdentity();
            var data=overlay.LockBits(new Rectangle(0,0,overlay.Width,overlay.Height),ImageLockMode.ReadOnly,PixelFormat.Format32bppPArgb);
            if(tw!=overlay.Width||th!=overlay.Height){
                tw=overlay.Width; th=overlay.Height;
                glTexParameteri(0xde1,0x2801,0x2601); glTexParameteri(0xde1,0x2800,0x2601);
                glTexParameteri(0xde1,0x2802,0x812f); glTexParameteri(0xde1,0x2803,0x812f);
                glTexImage2D(0xde1,0,0x1908,tw,th,0,0x80e1,0x1401,data.Scan0);
            } else glTexSubImage2D(0xde1,0,0,0,tw,th,0x80e1,0x1401,data.Scan0);
            overlay.UnlockBits(data);
            glColor4f(1,1,1,1); glBegin(7);
            glTexCoord2f(0,0); glVertex2f(-1,1);
            glTexCoord2f(0,1); glVertex2f(-1,-1);
            glTexCoord2f(1,1); glVertex2f(1,-1);
            glTexCoord2f(1,0); glVertex2f(1,1);
            glEnd(); glDisable(0xde1); glDisable(0xbe2);
        }
        public void Present() { SwapBuffers(dc); }
        public void ReadBgra(byte[] buffer)
        {
            if(buffer.Length!=width*height*4)throw new ArgumentException("Unexpected frame size");
            var pin=GCHandle.Alloc(buffer,GCHandleType.Pinned);
            try{glReadPixels(0,0,width,height,0x80e1,0x1401,pin.AddrOfPinnedObject());}
            finally{pin.Free();}
        }
        public void Screenshot(string path)
        {
            using(var image=new Bitmap(width,height,PixelFormat.Format32bppRgb)){
                var d=image.LockBits(new Rectangle(0,0,width,height),ImageLockMode.WriteOnly,PixelFormat.Format32bppRgb);
                glReadPixels(0,0,width,height,0x80e1,0x1401,d.Scan0);
                image.UnlockBits(d);
                image.RotateFlip(RotateFlipType.RotateNoneFlipY);
                image.Save(path,ImageFormat.Png);
            }
        }
        public void Dispose()
        {
            foreach(var mem in buffers.Values)mem.Free();
            wglMakeCurrent(IntPtr.Zero,IntPtr.Zero); wglDeleteContext(context); ReleaseDC(handle,dc);
        }
    }
}
