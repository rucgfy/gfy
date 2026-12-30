using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;
class Studio {
  [STAThread]
  static void Main(){
    try {
      string root=AppDomain.CurrentDomain.BaseDirectory;
      string python=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),@"AppData\Local\Programs\Python\Python313\pythonw.exe");
      if(!File.Exists(python)) python="pythonw.exe";
      var start=new ProcessStartInfo(python,"-X utf8 \""+Path.Combine(root,"desktop.py")+"\"");
      start.WorkingDirectory=root;
      start.UseShellExecute=false;
      start.CreateNoWindow=true;
      Process.Start(start);
    } catch(Exception ex) { MessageBox.Show(ex.Message,"DSGPT Studio"); }
  }
}
