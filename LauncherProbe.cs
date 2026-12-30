using System;
using System.IO;
using System.Diagnostics;
using System.Threading;
class Probe {
 static int Main(string[] args) {
  string dir = Environment.GetEnvironmentVariable("PROBE_ROOT");
  if (String.IsNullOrEmpty(dir)) return 8;
  string mode = Environment.GetEnvironmentVariable("PROBE_MODE");
  string name = Path.GetFileName(Process.GetCurrentProcess().MainModule.FileName);
  if (name == "claude-desktop.exe") {
   File.WriteAllText(Path.Combine(dir,"alias"),mode);
   if (mode == "rejected" || mode == "existing" || mode == "unknown") return 1;
   if (mode == "cold") Thread.Sleep(6500);
   Process.Start(new ProcessStartInfo(Path.Combine(dir,@"Microsoft\WindowsApps\Claude_Probe\app\Claude.exe")) {UseShellExecute=false});
   return 0;
  }
  File.WriteAllText(Path.Combine(dir,"started"),Process.GetCurrentProcess().Id+"|"+Environment.GetEnvironmentVariable("CLAUDE_CODE_MAX_CONTEXT_TOKENS")+"|"+String.Join(" ",args));
  for(int i=0;i<(mode=="transient"?7:450) && !File.Exists(Path.Combine(dir,"stop"));i++) Thread.Sleep(100);
  File.WriteAllText(Path.Combine(dir,"done"),"ok");
  return 0;
 }
}