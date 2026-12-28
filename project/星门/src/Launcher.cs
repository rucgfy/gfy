using System;
using System.IO;
using System.Diagnostics;
using System.Linq;
using System.Threading;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Threading;
namespace DragonCodexBoot {
 internal static class App {
  public static readonly string Root=AppDomain.CurrentDomain.BaseDirectory;
  static readonly Config target=new Config{AppLaunch=@"shell:AppsFolder\OpenAI.Codex_2p2nqsd0c76g0!App",
    ProcessPathContains=@"\OpenAI.Codex_",ProcessNames=new[]{"ChatGPT","Codex"}};
  public static void Log(string value){
   try { File.AppendAllText(Path.Combine(Root,"last-run.txt"),DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff")+" "+value+Environment.NewLine); } catch {}
  }
  // Invoked only after the player closes. The playback code never touches the client.
  static void EnterClient(){
   var h=Native.FindApp(target);
   if(h!=IntPtr.Zero && Native.IsWindow(h)){
    bool minimized=Native.IsIconic(h);
    Log("post-playback existing window minimized="+minimized);
    if(minimized)Native.ShowWindow(h,9);
    if(Native.GetForegroundWindow()!=h)Native.SetForegroundWindow(h);
    for(int i=0;i<10 && Native.GetForegroundWindow()!=h;i++)Thread.Sleep(20);
    if(Native.GetForegroundWindow()==h){Log("client foreground verified");return;}
   }
   Log("post-playback packaged activation");
   Process.Start(new ProcessStartInfo("explorer.exe",target.AppLaunch){UseShellExecute=true});
  }
  [STAThread] public static int Main(string[] args){
   bool preview=args.Contains("--preview");
   if(args.Contains("--check")){
    int[] counts=new int[4];
    for(int j=0;j<4000;j++)counts[Scene.Pick(new[]{0,1,2,3})]++;
    Log("random x4000: "+String.Join(",",counts));
    for(int j=0;j<4;j++)if(!File.Exists(Scene.Asset(j))||counts[j]==0)return 2;
    return 0;
   }
   bool held;
   using(var single=new Mutex(true,@"Local\StargateCodexFour",out held)){
    if(!held)return 0;
    int result=0;
    try{
     var pool=Enumerable.Range(0,4).Where(i=>File.Exists(Scene.Asset(i))).ToArray();
     if(pool.Length==0)throw new FileNotFoundException("No playable themes");
     int index=Array.FindIndex(Scene.Names,k=>args.Contains("--"+k));
     if(index<0||!pool.Contains(index))index=Scene.Pick(pool);
     Log("theme="+Scene.Names[index]+" preview="+preview);
     var app=new Application();
     var win=new Portal(index,preview && args.Contains("--probe"));
     app.Run(win);
     result=win.Result;
    }catch(Exception ex){Log("playback error "+ex.Message);result=1;}
    Log("player closed result="+result);
    if(!preview && (result==0 || MessageBox.Show("动画未能正常播放。现在打开 Codex 吗？","星门",MessageBoxButton.YesNo,MessageBoxImage.Warning)==MessageBoxResult.Yes)){
     try{EnterClient();}
     catch(Exception e){Log("activation failed "+e.Message);return 8;}
    }
    return result;
   }
  }
 }
 internal class Portal:Window {
  readonly Stopwatch wall=new Stopwatch();
  readonly DispatcherTimer timer=new DispatcherTimer();
  readonly MediaElement video;
  readonly TextBlock hint;
  bool opened,finished;
  double lastTime,progress;
  public int Result;
  public Portal(int index,bool probe){
   WindowStyle=WindowStyle.None;ResizeMode=ResizeMode.NoResize;Background=Brushes.Black;
   Topmost=!probe;ShowActivated=!probe;ShowInTaskbar=false;Title="星门 · "+Scene.Titles[index];
   WindowStartupLocation=WindowStartupLocation.Manual;
   var area=System.Windows.Forms.Screen.FromPoint(System.Windows.Forms.Cursor.Position).WorkingArea;
   int units=Math.Max(1,(int)Math.Min(120,Math.Min(area.Width/16.0,area.Height/9.0)*.92));
   int w=units*16,h=units*9;Width=w;Height=h;
   if(probe){Left=-30000;Top=-30000;}
   var grid=new Grid{ClipToBounds=true};Content=grid;
   video=new MediaElement{LoadedBehavior=MediaState.Manual,UnloadedBehavior=MediaState.Manual,Stretch=Stretch.Uniform,IsMuted=true};
   grid.Children.Add(video);
   hint=new TextBlock{Text="Esc  跳过",Foreground=Brushes.White,Opacity=.75,Background=new SolidColorBrush(Color.FromArgb(120,9,14,22)),Padding=new Thickness(11,5,11,5),Margin=new Thickness(15),FontSize=13,HorizontalAlignment=HorizontalAlignment.Right,VerticalAlignment=VerticalAlignment.Top};
   grid.Children.Add(hint);
   SourceInitialized+=delegate{
    var host=new WindowInteropHelper(this).Handle;
    HwndSource.FromHwnd(host).AddHook(delegate(IntPtr hwnd,int msg,IntPtr key,IntPtr flags,ref bool handled){
     if(msg==0x100&&(key.ToInt32()==27||key.ToInt32()==32)){
      handled=true;Dispatcher.BeginInvoke(new Action(delegate{Finish("skip",0);}));
     }
     return IntPtr.Zero;
    });
    if(probe)Native.SetWindowPos(host,new IntPtr(1),-30000,-30000,640,360,0x10);
    else Native.SetWindowPos(host,new IntPtr(-1),area.Left+(area.Width-w)/2,area.Top+(area.Height-h)/2,w,h,0x10);
   };
   video.MediaOpened+=delegate{
    opened=true;progress=wall.Elapsed.TotalSeconds;
    App.Log("video="+video.NaturalVideoWidth+"x"+video.NaturalVideoHeight+" duration="+video.NaturalDuration);
   };
   video.MediaEnded+=delegate{Finish("ended",0);};
   video.MediaFailed+=delegate(object s,ExceptionRoutedEventArgs e){Finish("failed "+e.ErrorException.Message,5);};
   Loaded+=delegate{
    wall.Start();if(!probe)Activate();
    timer.Interval=TimeSpan.FromMilliseconds(180);timer.Tick+=Step;timer.Start();
    video.Source=new Uri(Scene.Asset(index));video.Play();
   };
   PreviewKeyDown+=delegate(object sender,KeyEventArgs e){if(e.Key==Key.Escape||e.Key==Key.Space){e.Handled=true;Finish("skip",0);}};
   MouseLeftButtonDown+=delegate{Finish("click",0);};
   Closed+=delegate{finished=true;timer.Stop();video.Close();};
  }
  void Step(object sender,EventArgs args){
   if(finished)return;
   double now=wall.Elapsed.TotalSeconds;
   if(!opened){if(now>10)Finish("open timeout",6);return;}
   double t=video.Position.TotalSeconds;
   if(t>1.6)hint.Visibility=Visibility.Collapsed;
   if(t>lastTime+.01){lastTime=t;progress=now;}
   if(now-progress>6)Finish("decoder stalled",7);
  }
  void Finish(string reason,int code){
   if(finished)return;
   finished=true;timer.Stop();Result=code;
   App.Log("playback "+reason+" at="+video.Position.TotalSeconds.ToString("0.00"));
   Close();
  }
 }
}
