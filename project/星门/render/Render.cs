using System;
using System.IO;
using System.Reflection;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using System.Collections.Generic;

// Windows 10+ built-in COM interfaces. Slots correspond to dcomp.h, d3d11.h and dxgi1_3.h.
sealed class Compositor : IDisposable {
    const int W=1920,H=1080;
    readonly List<IntPtr> refs=new List<IntPtr>();
    IntPtr device,ctx,rtv,vs,ps,buffer,back,tmp;
    
    [DllImport("dxgi.dll")] static extern int CreateDXGIFactory1(ref Guid iid,out IntPtr factory);
    delegate int EnumPreferred(IntPtr factory,int index,int preference,ref Guid iid,out IntPtr adapter);
    delegate int Desc(IntPtr adapter,IntPtr details);
    
    [DllImport("d3d11.dll")] static extern int D3D11CreateDevice(IntPtr adapter,int driver,IntPtr software,uint flags,IntPtr levels,int count,int version,out IntPtr device,out uint feature,out IntPtr context);
    [DllImport("dcomp.dll")] static extern int DCompositionCreateDevice(IntPtr dxgi,ref Guid iid,out IntPtr device);
    [DllImport("d3dcompiler_47.dll",CharSet=CharSet.Ansi)] static extern int D3DCompile(byte[] data,IntPtr length,string name,IntPtr defines,IntPtr inc,string entry,string model,uint flags,uint more,out IntPtr blob,out IntPtr errors);
    [DllImport("kernel32.dll")] static extern uint WaitForSingleObject(IntPtr h,uint ms);
    [DllImport("kernel32.dll")] static extern IntPtr CreateWaitableTimerEx(IntPtr attr,IntPtr name,uint flags,uint access);
    [DllImport("kernel32.dll")] static extern bool SetWaitableTimer(IntPtr h,ref long due,int period,IntPtr proc,IntPtr arg,bool resume);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
    [StructLayout(LayoutKind.Sequential)] struct SwapDesc {
        public int width,height,format,stereo,samples,quality,usage,count,scaling,effect,alpha,flags;
    }
    [StructLayout(LayoutKind.Sequential)] struct Viewport {public float x,y,w,h,min,max;}
    [StructLayout(LayoutKind.Sequential)] struct Matrix {public float xx,xy,yx,yy,x,y;}
    [StructLayout(LayoutKind.Sequential)] struct BufferDesc {public int bytes,usage,bind,cpu,misc,stride;}
    [StructLayout(LayoutKind.Sequential)] struct Scene {public float seconds,power,theme,meteor,w,h,invW,invH;}
    [StructLayout(LayoutKind.Sequential)] struct Stats {public uint present,refresh,sync; public long qpc,gpu;}
    [StructLayout(LayoutKind.Sequential)] struct Texture {public int w,h,mips,array,format,samples,quality,usage,bind,cpu,misc;}
    [StructLayout(LayoutKind.Sequential)] struct Mapping {public IntPtr ptr;public int pitch,depth;}
    delegate int MakeTexture(IntPtr d,ref Texture desc,IntPtr initial,out IntPtr value);
    delegate void CopyResource(IntPtr c,IntPtr dest,IntPtr source);
    delegate int Map(IntPtr c,IntPtr tex,int sub,int how,int flags,out Mapping result);
    delegate void Unmap(IntPtr c,IntPtr tex,int sub);
    delegate int GetObject(IntPtr self,out IntPtr val);
    delegate int GetParent(IntPtr self,ref Guid id,out IntPtr val);
    delegate int MakeSwap(IntPtr self,IntPtr gpu,ref SwapDesc desc,IntPtr output,out IntPtr chain);
    delegate int MakeTarget(IntPtr self,IntPtr hwnd,int top,out IntPtr target);
    delegate int SetObj(IntPtr self,IntPtr val);
    delegate int SetInt(IntPtr self,int i);
    delegate int SetTransform(IntPtr self,ref Matrix m);
    delegate int GetBuffer(IntPtr self,int index,ref Guid id,out IntPtr value);
    delegate int MakeView(IntPtr self,IntPtr back,IntPtr desc,out IntPtr view);
    delegate int MakeShader(IntPtr self,IntPtr ptr,IntPtr len,IntPtr link,out IntPtr shader);
    delegate int MakeBuffer(IntPtr self,ref BufferDesc desc,IntPtr init,out IntPtr buf);
    delegate int Commit(IntPtr self);
    delegate IntPtr GetPtr(IntPtr self);
    delegate void BindShader(IntPtr self,IntPtr shader,IntPtr classes,int count);
    delegate void SetTopology(IntPtr self,int kind);
    delegate void SetViewport(IntPtr self,int count,ref Viewport vp);
    delegate void SetTargets(IntPtr self,int count,ref IntPtr view,IntPtr depth);
    delegate void BindBuffers(IntPtr self,int start,int count,ref IntPtr buf);
    delegate void Upload(IntPtr self,IntPtr buf,int sub,IntPtr box,ref Scene data,int pitch,int slice);
    delegate void Draw(IntPtr self,int count,int start);
    delegate int Present(IntPtr self,int sync,int flags);
    delegate int Statistics(IntPtr self,out Stats data);
    SetTargets setTargets; Upload upload; Draw draw;
    static T Fn<T>(IntPtr obj,int slot) where T:class {
        var p=Marshal.ReadIntPtr(Marshal.ReadIntPtr(obj),slot*IntPtr.Size);
        return (T)(object)Marshal.GetDelegateForFunctionPointer(p,typeof(T));
    }
    static void Check(int hr){if(hr<0)Marshal.ThrowExceptionForHR(hr);}
    IntPtr Own(IntPtr obj){refs.Add(obj);return obj;}
    IntPtr Query(IntPtr o,string guid) {
        var id=new Guid(guid);IntPtr v;
        Check(Marshal.QueryInterface(o,ref id,out v));return Own(v);
    }
    IntPtr Shader(byte[] code,bool vertex){
        IntPtr blob,err,result;
        int hr=D3DCompile(code,(IntPtr)code.Length,"Sky.hlsl",IntPtr.Zero,IntPtr.Zero,vertex?"VS":"PS",vertex?"vs_4_0":"ps_4_0",1u<<15,0,out blob,out err);
        try {
            if(hr<0 && err!=IntPtr.Zero)throw new Exception(Marshal.PtrToStringAnsi(Fn<GetPtr>(err,3)(err)));
            Check(hr);
            Check(Fn<MakeShader>(device,vertex?12:15)(device,Fn<GetPtr>(blob,3)(blob),Fn<GetPtr>(blob,4)(blob),IntPtr.Zero,out result));
            return Own(result);
        } finally { if(blob!=IntPtr.Zero)Marshal.Release(blob); if(err!=IntPtr.Zero)Marshal.Release(err); }
    }
    public void Init(string asset){
        IntPtr n=IntPtr.Zero,adapter,factory,swap;uint level;
        var factory6id=new Guid("c1b6694f-ff09-44a9-b03c-77900a0a1d17");
        var adapterId=new Guid("29038f61-3839-4626-91fd-086879011a05");
        IntPtr f6,low;
        int created=-1;
        if(CreateDXGIFactory1(ref factory6id,out f6)>=0){
            try{
                if(Fn<EnumPreferred>(f6,29)(f6,0,2,ref adapterId,out low)>=0){
                    try{created=D3D11CreateDevice(low,0,n,0x20,n,0,7,out device,out level,out ctx);}
                    finally{Marshal.Release(low);}
                }
            }finally{Marshal.Release(f6);}
        }
        if(created<0)Check(D3D11CreateDevice(n,1,n,0x20,n,0,7,out device,out level,out ctx));
        Own(device);Own(ctx);
        var code=File.ReadAllBytes("render/Stages.hlsl");
        vs=Shader(code,true);ps=Shader(code,false);
        var tex=new Texture{w=W,h=H,mips=1,array=1,format=87,samples=1,bind=32};
        Check(Fn<MakeTexture>(device,5)(device,ref tex,n,out back));Own(back);
        Check(Fn<MakeView>(device,9)(device,back,n,out rtv));Own(rtv);
        tex.usage=3;tex.cpu=0x20000;tex.bind=0;
        Check(Fn<MakeTexture>(device,5)(device,ref tex,n,out tmp));Own(tmp);
        using(var img=new System.Drawing.Bitmap(asset)){
            int w=img.Width,h=img.Height;
            var raw=img.LockBits(new System.Drawing.Rectangle(0,0,w,h),System.Drawing.Imaging.ImageLockMode.ReadOnly,System.Drawing.Imaging.PixelFormat.Format32bppArgb);
            var data=new Raw{ptr=raw.Scan0,pitch=raw.Stride};
            tex.cpu=0;tex.usage=1;tex.bind=8;tex.w=w;tex.h=h;
            IntPtr texture,view,sampler;
            Check(Fn<LoadTex>(device,5)(device,ref tex,ref data,out texture));Own(texture);img.UnlockBits(raw);
            Check(Fn<MakeView>(device,7)(device,texture,n,out view));Own(view);
            var smp=new Sampler{filter=0x15,u=3,v=3,w=3,aniso=1,compare=1,max=100};
            Check(Fn<MakeSampler>(device,23)(device,ref smp,out sampler));Own(sampler);
            Fn<BindBuffers>(ctx,8)(ctx,0,1,ref view);Fn<BindBuffers>(ctx,10)(ctx,0,1,ref sampler);
        }
        var b=new BufferDesc{bytes=32,bind=4};
        Check(Fn<MakeBuffer>(device,3)(device,ref b,n,out buffer));Own(buffer);
        Fn<BindShader>(ctx,11)(ctx,vs,n,0);Fn<BindShader>(ctx,9)(ctx,ps,n,0);
        Fn<SetTopology>(ctx,24)(ctx,4);
        var vp=new Viewport{w=W,h=H,max=1};
        Fn<SetViewport>(ctx,44)(ctx,1,ref vp);
        Fn<BindBuffers>(ctx,16)(ctx,0,1,ref buffer);
        upload=Fn<Upload>(ctx,48);draw=Fn<Draw>(ctx,13);setTargets=Fn<SetTargets>(ctx,33);
    }
    [StructLayout(LayoutKind.Sequential)] struct Raw{public IntPtr ptr;public int pitch,slice;}
    [StructLayout(LayoutKind.Sequential)] struct Sampler{public int filter,u,v,w;public float bias;public int aniso,compare;public float a,b,c,d,min,max;}
    delegate int LoadTex(IntPtr d,ref Texture desc,ref Raw raw,out IntPtr value);
    delegate int MakeSampler(IntPtr d,ref Sampler s,out IntPtr ret);
    readonly byte[] rgb=new byte[W*H*4];
    void Frame(int i,double t,Stream output,string path){
        var d=new Scene{seconds=(float)t,theme=i,w=W,h=H,invW=1f/W,invH=1f/H};
        upload(ctx,buffer,0,IntPtr.Zero,ref d,0,0);
        setTargets(ctx,1,ref rtv,IntPtr.Zero);draw(ctx,3,0);
        Fn<CopyResource>(ctx,47)(ctx,tmp,back);
        Mapping m;Check(Fn<Map>(ctx,14)(ctx,tmp,0,1,0,out m));
        try{
            if(output==null){
                using(var im=new System.Drawing.Bitmap(W,H,m.pitch,System.Drawing.Imaging.PixelFormat.Format32bppRgb,m.ptr))
                using(var small=new System.Drawing.Bitmap(im,864,486)) small.Save(path,System.Drawing.Imaging.ImageFormat.Png);
            }else{
                if(m.pitch==W*4)Marshal.Copy(m.ptr,rgb,0,rgb.Length);
                else for(int y=0;y<H;y++)Marshal.Copy(IntPtr.Add(m.ptr,y*m.pitch),rgb,y*W*4,W*4);
            }
        }finally{Fn<Unmap>(ctx,15)(ctx,tmp,0);}
        if(output!=null)output.Write(rgb,0,rgb.Length);
    }
    public void Dispose(){for(int i=refs.Count-1;i>=0;i--)Marshal.Release(refs[i]);}
    static void Main(string[] args){
        var names=new[]{"aurora","warp","neon"};
        int which=Array.IndexOf(names,args[0]);if(which<0)throw new ArgumentException();
        string key=names[which];
        using(var r=new Compositor()){
            r.Init("media/"+key+".png");
            if(args.Length==1){
                foreach(double t in new[]{1.6,4.3,7.55})r.Frame(which,t,null,"check/"+key+"-"+(int)(t*10)+".png");return;
            }
            var p=new ProcessStartInfo(@"check\ffmpeg.exe","-hide_banner -loglevel error -f rawvideo -pixel_format bgra -video_size 1920x1080 -framerate 48 -i pipe:0 -an -vf scale=out_color_matrix=bt709 -color_primaries bt709 -color_trc bt709 -colorspace bt709 -pix_fmt yuv420p -c:v libx264 -preset veryfast -crf 16 -maxrate 32M -bufsize 42M -movflags +faststart -y media/"+key+".mp4");
            p.UseShellExecute=false;p.RedirectStandardInput=true;p.CreateNoWindow=true;
            using(var ff=Process.Start(p)){
                using(var stream=ff.StandardInput.BaseStream){
                    for(int f=0;f<432;f++){r.Frame(which,f/48.0,stream,null);if(f%96==0)Console.WriteLine(key+" "+f);}
                }
                ff.WaitForExit();if(ff.ExitCode!=0)throw new Exception("Encoding failed");
            }
        }
    }
}
