// SPDX-License-Identifier: GPL-2.0-or-later
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Text;
using System.Runtime.InteropServices;
using System.Threading;
using System.Collections.Generic;
[assembly: AssemblyTitle("Nexus Studio")]
[assembly: AssemblyProduct("Nexus Studio")]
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
    delegate bool EnumWindowsProc(IntPtr hwnd, IntPtr lParam);
    [DllImport("user32.dll")]
    static extern bool EnumWindows(EnumWindowsProc callback, IntPtr lParam);
    [DllImport("user32.dll")]
    static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint processId);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr LoadImage(IntPtr instance, string name, uint type, int width, int height, uint flags);
    [DllImport("user32.dll")]
    static extern IntPtr SendMessage(IntPtr hwnd, uint msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")]
    static extern bool DestroyIcon(IntPtr icon);
    static void BrandWindow(IntPtr hwnd, IntPtr big, IntPtr small, string version, bool applyIcon) {
        var title = new StringBuilder(2048);
        GetWindowText(hwnd,title,title.Capacity);
        string value = title.ToString();
        string branded = value.Replace("Blender Info Log", "Nexus Studio Info Log")
                              .Replace("Blender File View", "Nexus Studio File View");
        int engine = branded.LastIndexOf("Blender ", StringComparison.Ordinal);
        if(engine >= 0 && engine + 8 < branded.Length && Char.IsDigit(branded[engine+8]))
            branded = branded.Substring(0,engine) + "Nexus Studio " + version;
        if(branded != value) SetWindowText(hwnd,branded);
        if(applyIcon) {
            if(small != IntPtr.Zero) SendMessage(hwnd,0x80,IntPtr.Zero,small);
            if(big != IntPtr.Zero) SendMessage(hwnd,0x80,new IntPtr(1),big);
        }
    }
    static void WatchWindow(Process child, string root) {
        IntPtr big = LoadImage(IntPtr.Zero, Path.Combine(root,"nexus-art","NS_Emblem_Clean.ico"), 1, 32, 32, 0x10);
        IntPtr small = LoadImage(IntPtr.Zero, Path.Combine(root,"nexus-art","NS_Emblem_Clean.ico"), 1, 16, 16, 0x10);
        string version = Assembly.GetExecutingAssembly().GetName().Version.ToString(3);
        var brandedWindows = new HashSet<IntPtr>();
        try {
            while(!child.HasExited) {
                var currentWindows = new HashSet<IntPtr>();
                uint processId = (uint)child.Id;
                EnumWindows(delegate(IntPtr hwnd, IntPtr _unused) {
                    uint owner;
                    GetWindowThreadProcessId(hwnd, out owner);
                    if(owner == processId) {
                        currentWindows.Add(hwnd);
                        BrandWindow(hwnd, big, small, version, !brandedWindows.Contains(hwnd));
                    }
                    return true;
                }, IntPtr.Zero);
                brandedWindows.IntersectWith(currentWindows);
                brandedWindows.UnionWith(currentWindows);
                Thread.Sleep(250);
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
        if(File.Exists(Path.Combine(root,"NexusStudio.portable-test")))
            config = Path.Combine(root,"portable-user-resources");
        else {
            config = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Aurora Systems", "Nexus Studio", "5.3");
            string legacy = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), "Aurora Systems", "Aurora Nexus", "5.3");
            CopyMissingUserFiles(legacy, config);
        }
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
        info.EnvironmentVariables["NEXUS_STUDIO_LAUNCHER"] = "1";
        var cmd = new StringBuilder();
        foreach(string arg in args) { if(cmd.Length>0) cmd.Append(' '); cmd.Append(Quote(arg)); }
        bool background = Array.IndexOf(args,"--background")>=0 || Array.IndexOf(args,"-b")>=0;
        if(!background && args.Length == 0) {
            cmd.Append(" --python "); cmd.Append(Quote(Path.Combine(root,"nexus-art","first-run.py")));
        }
        info.Arguments=cmd.ToString();
        string log = Environment.GetEnvironmentVariable("NEXUS_STUDIO_TEST_LOG");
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
            Console.Error.WriteLine("Nexus Studio launch failed: " + ex.Message); return 1;
        }
    }
    static void CopyMissingUserFiles(string source, string destination) {
        if(!Directory.Exists(source) || String.Equals(Path.GetFullPath(source),Path.GetFullPath(destination),StringComparison.OrdinalIgnoreCase)) return;
        CopyMissingUserFilesRecursive(Path.GetFullPath(source),Path.GetFullPath(destination));
    }
    static void CopyMissingUserFilesRecursive(string source, string destination) {
        Directory.CreateDirectory(destination);
        foreach(string file in Directory.GetFiles(source)) {
            try {
                var attributes=File.GetAttributes(file);
                if((attributes & FileAttributes.ReparsePoint)!=0) continue;
                string target=Path.Combine(destination,Path.GetFileName(file));
                if(!File.Exists(target)) File.Copy(file,target,false);
            } catch(IOException) { }
              catch(UnauthorizedAccessException) { }
        }
        foreach(string directory in Directory.GetDirectories(source)) {
            try {
                if((File.GetAttributes(directory) & FileAttributes.ReparsePoint)!=0) continue;
                CopyMissingUserFilesRecursive(directory,Path.Combine(destination,Path.GetFileName(directory)));
            } catch(IOException) { }
              catch(UnauthorizedAccessException) { }
        }
    }
}
