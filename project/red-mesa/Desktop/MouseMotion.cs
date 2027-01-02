using System;
using System.Runtime.InteropServices;

namespace RedMesa.Desktop
{
    // Foreground mouse only. Standard mouse messages remain enabled for
    // menu interactions. There is no global mouse hook or background input.
    sealed class MouseMotion
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Device { public ushort page,usage; public uint flags; public IntPtr window; }
        [StructLayout(LayoutKind.Sequential)]
        struct Packet
        {
            public uint type,size;
            public IntPtr device,parameter;
            public ushort flags,padding;
            public uint buttons,rawButtons;
            public int dx,dy;
            public uint extra;
        }
        [DllImport("user32.dll",SetLastError=true)]
        static extern bool RegisterRawInputDevices(ref Device list,uint count,uint stride);
        [DllImport("user32.dll")]
        static extern uint GetRawInputData(IntPtr handle,uint command,out Packet packet,ref uint size,uint header);
        const uint Remove=1,ReadInput=0x10000003;
        static readonly uint DeviceBytes=(uint)Marshal.SizeOf(typeof(Device));
        static readonly uint PacketBytes=(uint)Marshal.SizeOf(typeof(Packet));
        static readonly uint HeaderBytes=(uint)(8+2*IntPtr.Size);
        bool registered,absolute;
        int dx,dy;
        public bool Active {get{return registered&&!absolute;}}
        public bool Start(IntPtr window)
        {
            Stop();
            Device d=new Device{page=1,usage=2,window=window};
            registered=RegisterRawInputDevices(ref d,1,DeviceBytes);
            return registered;
        }
        public void Stop()
        {
            if(registered){
                Device d=new Device{page=1,usage=2,flags=Remove};
                RegisterRawInputDevices(ref d,1,DeviceBytes);
            }
            registered=absolute=false;
            dx=dy=0;
        }
        public void Read(IntPtr handle)
        {
            if(!Active)return;
            Packet raw;uint bytes=PacketBytes;
            if(GetRawInputData(handle,ReadInput,out raw,ref bytes,HeaderBytes)!=PacketBytes||raw.type!=0)return;
            if((raw.flags&1)!=0){absolute=true;dx=dy=0;return;}
            Push(raw.dx,raw.dy);
        }
        internal void Push(int x,int y){dx+=x;dy+=y;}
        public V Consume()
        {
            var result=new V(dx,-dy,0)*CameraControls.RadiansPerCount;
            dx=dy=0;
            return result;
        }
    }
}
