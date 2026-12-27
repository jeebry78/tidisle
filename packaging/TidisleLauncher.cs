using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[assembly: AssemblyTitle("Tidisle")]
[assembly: AssemblyDescription("Tidisle 启动器")]
[assembly: AssemblyProduct("Tidisle")]
[assembly: AssemblyCompany("Tidisle")]
[assembly: AssemblyCopyright("Copyright (c) 2026 Tidisle contributors")]
[assembly: AssemblyVersion("__TIDISLE_VERSION__")]
[assembly: AssemblyFileVersion("__TIDISLE_VERSION__")]

internal static class Program
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern int MessageBoxW(IntPtr hWnd, string text, string caption, uint type);

    [STAThread]
    private static int Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string pythonw = Path.Combine(root, "runtime", "pythonw.exe");
        string script = Path.Combine(root, "run.pyw");
        if (!File.Exists(pythonw) || !File.Exists(script))
        {
            MessageBoxW(IntPtr.Zero, "找不到 Tidisle 的程序文件，请重新安装 Tidisle。", "Tidisle", 0x10);
            return 1;
        }
        try
        {
            ProcessStartInfo info = new ProcessStartInfo();
            info.FileName = pythonw;
            info.Arguments = "-B \"" + script + "\"";
            info.WorkingDirectory = root;
            info.UseShellExecute = false;
            info.CreateNoWindow = true;
            Process.Start(info);
            return 0;
        }
        catch (Exception ex)
        {
            MessageBoxW(IntPtr.Zero, "无法启动 Tidisle：" + ex.Message, "Tidisle", 0x10);
            return 1;
        }
    }
}
