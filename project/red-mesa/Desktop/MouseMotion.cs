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
        [DllImport("user32.dll")]
        static extern uint GetRawInputBuffer([Out] byte[] data,ref uint size,uint header);
        const uint Remove=1,ReadInput=0x10000003;
        static readonly uint DeviceBytes=(uint)Marshal.SizeOf(typeof(Device));
        static readonly uint PacketBytes=(uint)Marshal.SizeOf(typeof(Packet));
        static readonly uint HeaderBytes=(uint)(8+2*IntPtr.Size);
        // Blittable array pinned for one native call. A batch fits over a
        // thousand 64-bit mouse packets without a managed object per event.
        readonly byte[] buffer=new byte[64*1024];
        bool registered,absolute,unbuffered;
        int dx,dy,packets,lastRelative;
        bool relativeSeen;
        public bool Relative {get{return !absolute;}}
        public bool Active {get{return registered&&Relative;}}
        public int LastPackets {get;private set;}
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
            registered=absolute=relativeSeen=unbuffered=false;
            dx=dy=packets=LastPackets=0;
        }
        public void Read(IntPtr handle)
        {
            if(!registered)return;
            Packet raw;uint bytes=PacketBytes;
            if(GetRawInputData(handle,ReadInput,out raw,ref bytes,HeaderBytes)!=PacketBytes||raw.type!=0)return;
            PacketMotion(raw.flags,raw.dx,raw.dy,Environment.TickCount);
        }
        internal void PacketMotion(int flags,int x,int y,int now)
        {
            if((flags&1)!=0){
                // A pen/touch packet must not erase a mouse swipe or turn
                // off raw input for the rest of this session.
                if(!relativeSeen||(packets==0&&unchecked((uint)(now-lastRelative))>200))absolute=true;
                return;
            }
            if(x==0&&y==0)return;
            absolute=false;relativeSeen=true;lastRelative=now;
            Push(x,y);
        }
        public void Drain()
        {
            // WOW64 has special buffer alignment rules. Use WM_INPUT there.
            if(!registered||unbuffered||IntPtr.Size!=8)return;
            uint bytes=(uint)buffer.Length;
            uint count=GetRawInputBuffer(buffer,ref bytes,HeaderBytes);
            if(count==uint.MaxValue){unbuffered=true;return;}
            if(count>0)ReadBatch(buffer,(int)count,Environment.TickCount);
        }
        internal void ReadBatch(byte[] data,int count,int now)
        {
            int offset=0;
            for(int i=0;i<count&&offset<=data.Length-24;i++){
                int length=BitConverter.ToInt32(data,offset+4);
                if(length<24||length>data.Length-offset)break;
                if(BitConverter.ToInt32(data,offset)==0&&length>=48){
                    int mouse=offset+24;
                    PacketMotion(BitConverter.ToUInt16(data,mouse),BitConverter.ToInt32(data,mouse+12),
                        BitConverter.ToInt32(data,mouse+16),now);
                }
                offset+=(length+7)&~7;
            }
        }
        internal void Push(int x,int y){dx+=x;dy+=y;packets++;}
        public V Consume()
        {
            var result=new V(dx,-dy,0)*CameraControls.RadiansPerCount;
            dx=dy=0;LastPackets=packets;packets=0;
            return result;
        }
    }
}
