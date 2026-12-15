// SPDX-License-Identifier: GPL-2.0-or-later
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Runtime.InteropServices;
using System.Threading;
[assembly: AssemblyTitle("Aurora Nexus")]
[assembly: AssemblyProduct("Aurora Nexus")]
[assembly: AssemblyDescription("AI-Powered 3D Creation Studio")]
[assembly: AssemblyCompany("Aurora Systems")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]
[assembly: AssemblyCopyright("Aurora Systems; Blender engine retains upstream copyright and GPL notices")]
internal static class NexusLauncher {
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern bool SetWindowText(IntPtr hwnd, string text);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern int GetWindowText(IntPtr hwnd, StringBuilder text, int count);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr LoadImage(IntPtr instance, string name, uint type, int width, int height, uint flags);
    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")]
    static extern bool DestroyIcon(IntPtr icon);
    static void WatchWindow(Process child, string root) {
        IntPtr big = LoadImage(IntPtr.Zero, Path.Combine(root,"nexus-art","AuroraNexus.ico"), 1, 32, 32, 0x10);
        IntPtr small = LoadImage(IntPtr.Zero, Path.Combine(root,"nexus-art","AuroraNexus.ico"), 1, 16, 16, 0x10);
        IntPtr last = IntPtr.Zero;
        try {
            while(!child.HasExited) {
                child.Refresh();
                IntPtr hwnd = child.MainWindowHandle;
                if(hwnd != IntPtr.Zero) {
                    var title = new StringBuilder(2048);
                    GetWindowText(hwnd,title,title.Capacity);
                    string value = title.ToString();
                    int engine = value.LastIndexOf("Blender ", StringComparison.Ordinal);
                    if(engine >= 0 && engine + 8 < value.Length && Char.IsDigit(value[engine+8])) {
                        SetWindowText(hwnd, value.Substring(0,engine) + "Aurora Nexus " + Assembly.GetExecutingAssembly().GetName().Version.ToString(3));
                    }
                    if(hwnd != last) {
                        if(small != IntPtr.Zero) SendMessage(hwnd,0x80,IntPtr.Zero,small);
                        if(big != IntPtr.Zero) SendMessage(hwnd,0x80,new IntPtr(1),big);
                        last = hwnd;
                    }
                }
                Thread.Sleep(750);
            }
        } catch(InvalidOperationException) {} finally {
            if(big != IntPtr.Zero) DestroyIcon(big);
            if(small != IntPtr.Zero) DestroyIcon(small);
        }
    }
    static string Quote(string s) {
        var b = new StringBuilder("\""); int slashes = 0;
        foreach(char c in s) {
            if(c == '\\') { slashes++; continue; }
            if(c == '"') { b.Append('\\', slashes*2+1); b.Append(c); }
            else { b.Append('\\', slashes); b.Append(c); }
            slashes=0;
        }
        b.Append('\\', slashes*2); b.Append('"'); return b.ToString();
    }
    [STAThread]
    static int Main(string[] args) {
        if(args.Length==1 && args[0]=="--configure-alice") return AliceCredentials.Configure();
        if(args.Length==1 && args[0]=="--test-alice-credentials") return AliceCredentials.SelfTest();
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string config;
        if(File.Exists(Path.Combine(root,"AuroraNexus.portable-test")))
            config = Path.Combine(root,"portable-user-resources");
        else
            config = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Aurora Systems", "Aurora Nexus", "5.3");
        Directory.CreateDirectory(config);
        var info = new ProcessStartInfo(Path.Combine(root, "blender.exe"));
        info.UseShellExecute = false;
        // The console-subsystem engine must not own a visible Windows console.
        // Closing that console would terminate the graphical application.
        info.CreateNoWindow = true;
        info.WorkingDirectory = Environment.CurrentDirectory;
        foreach(string name in new[]{"BLENDER_USER_CONFIG","BLENDER_USER_SCRIPTS","BLENDER_USER_EXTENSIONS","BLENDER_USER_DATAFILES"})
            info.EnvironmentVariables.Remove(name);
        info.EnvironmentVariables["BLENDER_USER_RESOURCES"] = config;
        string splash = Path.Combine(root, "nexus-art", "splash.png");
        if(File.Exists(splash)) info.EnvironmentVariables["BLENDER_CUSTOM_SPLASH"] = splash;
        else info.EnvironmentVariables.Remove("BLENDER_CUSTOM_SPLASH");
        info.EnvironmentVariables["AURORA_NEXUS_LAUNCHER"] = "1";
        var cmd = new StringBuilder();
        foreach(string arg in args) { if(cmd.Length>0) cmd.Append(' '); cmd.Append(Quote(arg)); }
        bool background = Array.IndexOf(args,"--background")>=0 || Array.IndexOf(args,"-b")>=0;
        if(!background && args.Length == 0) {
            cmd.Append(" --python "); cmd.Append(Quote(Path.Combine(root,"nexus-art","first-run.py")));
        }
        info.Arguments=cmd.ToString();
        string log = Environment.GetEnvironmentVariable("AURORA_NEXUS_TEST_LOG");
        bool capture = background && !String.IsNullOrEmpty(log);
        if(capture) {
            info.RedirectStandardOutput = true;
            info.RedirectStandardError = true;
        }
        try {
            using(var child=Process.Start(info)) {
                if(capture) {
                    var stdout=child.StandardOutput.ReadToEndAsync();
                    var stderr=child.StandardError.ReadToEndAsync();
                    child.WaitForExit();
                    File.WriteAllText(log, stdout.Result + Environment.NewLine + stderr.Result);
                } else if (!background) { WatchWindow(child, root); child.WaitForExit(); }
                else child.WaitForExit();
                return child.ExitCode;
            }
        } catch(Exception ex) {
            if(capture) File.WriteAllText(log, ex.ToString());
            Console.Error.WriteLine("Aurora Nexus launch failed: " + ex.Message); return 1;
        }
    }
}
