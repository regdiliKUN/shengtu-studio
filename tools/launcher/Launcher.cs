// 生图工坊 启动器（csc 编译，图标内嵌）。
//   生图工坊.exe [文件...]        启动界面（runtime\pythonw.exe app\main.py），文件会加进参考素材
//   生图工坊.exe --install        创建桌面/开始菜单快捷方式并固定到任务栏（都带同一个 AppUserModelID，任务栏分组正确）
//   生图工坊.exe --uninstall      删除上述快捷方式
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;
using System.Windows.Forms;
using Microsoft.Win32;

[ComImport, Guid("00021401-0000-0000-C000-000000000046")]
class CShellLink { }

[ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
interface IShellLinkW
{
    void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
    void GetIDList(out IntPtr ppidl);
    void SetIDList(IntPtr pidl);
    void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cch);
    void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
    void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cch);
    void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
    void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cch);
    void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
    void GetHotkey(out short pwHotkey);
    void SetHotkey(short wHotkey);
    void GetShowCmd(out int piShowCmd);
    void SetShowCmd(int iShowCmd);
    void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cch, out int piIcon);
    void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
    void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
    void Resolve(IntPtr hwnd, uint fFlags);
    void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
}

[ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")]
interface IPropertyStore
{
    void GetCount(out uint cProps);
    void GetAt(uint iProp, out PROPERTYKEY pkey);
    void GetValue(ref PROPERTYKEY key, out PROPVARIANT pv);
    void SetValue(ref PROPERTYKEY key, ref PROPVARIANT pv);
    void Commit();
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
struct PROPERTYKEY { public Guid fmtid; public uint pid; }

[StructLayout(LayoutKind.Explicit, Size = 24)]
struct PROPVARIANT
{
    [FieldOffset(0)] public ushort vt;
    [FieldOffset(8)] public IntPtr p;
}

static class Program
{
    const string AppId = "regdiliKUN.ShengTuStudio";
    const string AppName = "生图工坊";

    [DllImport("ole32.dll")] static extern int PropVariantClear(ref PROPVARIANT pvar);

    static string Root { get { return AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'); } }

    [STAThread]
    static int Main(string[] args)
    {
        try
        {
            if (args.Length > 0 && args[0] == "--install") return Install(args.Length > 1 && args[1] == "--no-pin");
            if (args.Length > 0 && args[0] == "--uninstall") return Uninstall();
            if (args.Length > 0 && args[0] == "--check-shortcuts") return CheckShortcuts();
            return Launch(args);
        }
        catch (Exception e)
        {
            MessageBox.Show(e.ToString(), AppName + " 启动器出错", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }

    static string FindPythonW()
    {
        // 程序目录下的 runtime（可以是指向固态盘的目录链接），或环境变量 SHENGTU_RUNTIME 指定的位置
        var cands = new System.Collections.Generic.List<string>();
        cands.Add(Path.Combine(Root, "runtime", "pythonw.exe"));
        string env = Environment.GetEnvironmentVariable("SHENGTU_RUNTIME");
        if (!string.IsNullOrEmpty(env)) cands.Add(Path.Combine(env, "pythonw.exe"));
        foreach (var c in cands) if (File.Exists(c)) return c;
        return null;
    }

    static string Quote(string a)
    {
        if (a.Length > 0 && a.IndexOfAny(new[] { ' ', '\t', '"' }) < 0) return a;
        return "\"" + a.Replace("\\\"", "\\\\\"").Replace("\"", "\\\"") + "\"";
    }

    static int Launch(string[] args)
    {
        string py = FindPythonW();
        string main = Path.Combine(Root, "app", "main.py");
        if (py == null || !File.Exists(main))
        {
            MessageBox.Show(
                "找不到运行环境或程序文件：\n" +
                (py == null ? "  runtime\\pythonw.exe（程序目录下的 runtime 文件夹或链接）\n" : "") +
                (!File.Exists(main) ? "  " + main + "\n" : "") +
                "\n修复方法：在程序目录用 PowerShell 运行\n  powershell -ExecutionPolicy Bypass -File tools\\setup_runtime.ps1\n安装运行环境（约 4 GB）。",
                AppName, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return 2;
        }
        var sb = new StringBuilder();
        sb.Append("-X utf8 ").Append(Quote(main));
        foreach (var a in args) sb.Append(' ').Append(Quote(a));
        var psi = new ProcessStartInfo(py, sb.ToString());
        psi.WorkingDirectory = Root;
        psi.UseShellExecute = false;
        Process.Start(psi);
        return 0;
    }

    // ------------------------------------------------------------------ 快捷方式
    static string ExePath { get { return Path.Combine(Root, AppName + ".exe"); } }
    static string IcoPath { get { return Path.Combine(Root, AppName + ".ico"); } }
    static string DesktopLnk { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), AppName + ".lnk"); } }
    static string StartLnk { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), AppName + ".lnk"); } }
    static string PinnedDir { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData), @"Microsoft\Internet Explorer\Quick Launch\User Pinned\TaskBar"); } }

    static PROPERTYKEY AumidKey()
    {
        var k = new PROPERTYKEY();
        k.fmtid = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3");
        k.pid = 5;
        return k;
    }

    static void MakeShortcut(string lnk, string desc)
    {
        var link = (IShellLinkW)new CShellLink();
        link.SetPath(ExePath);
        link.SetWorkingDirectory(Root);
        link.SetIconLocation(File.Exists(IcoPath) ? IcoPath : ExePath, 0);
        link.SetDescription(desc);
        SetAumid(link);
        ((IPersistFile)link).Save(lnk, true);
        Marshal.ReleaseComObject(link);
    }

    static void SetAumid(object link)
    {
        var store = (IPropertyStore)link;
        var key = AumidKey();
        var pv = new PROPVARIANT();
        pv.vt = 31; // VT_LPWSTR
        pv.p = Marshal.StringToCoTaskMemUni(AppId);
        store.SetValue(ref key, ref pv);
        store.Commit();
        Marshal.FreeCoTaskMem(pv.p);
    }

    static string ReadAumid(string lnk)
    {
        var link = (IShellLinkW)new CShellLink();
        ((IPersistFile)link).Load(lnk, 0);
        var store = (IPropertyStore)link;
        var key = AumidKey();
        PROPVARIANT pv;
        store.GetValue(ref key, out pv);
        string s = pv.vt == 31 ? Marshal.PtrToStringUni(pv.p) : null;
        PropVariantClear(ref pv);
        var sb = new StringBuilder(1024);
        link.GetPath(sb, sb.Capacity, IntPtr.Zero, 0);
        var ib = new StringBuilder(1024);
        int idx;
        link.GetIconLocation(ib, ib.Capacity, out idx);
        Marshal.ReleaseComObject(link);
        return (s ?? "(无)") + " | " + sb + " | " + ib;
    }

    static bool PinToTaskbar(string lnk)
    {
        // Windows 10：借用资源管理器的“固定到任务栏”命令处理器（临时注册一个动词，用完删掉）
        string handler = null;
        using (var k = Registry.LocalMachine.OpenSubKey(@"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\CommandStore\shell\Windows.taskbarpin"))
            if (k != null) handler = k.GetValue("ExplorerCommandHandler") as string;
        if (string.IsNullOrEmpty(handler)) return false;
        const string verbKey = @"Software\Classes\*\shell\{:}";
        using (var k = Registry.CurrentUser.CreateSubKey(verbKey)) k.SetValue("ExplorerCommandHandler", handler);
        try
        {
            Type t = Type.GetTypeFromProgID("Shell.Application");
            object shell = Activator.CreateInstance(t);
            object folder = t.InvokeMember("Namespace", BindingFlags.InvokeMethod, null, shell, new object[] { Path.GetDirectoryName(lnk) });
            object item = folder.GetType().InvokeMember("ParseName", BindingFlags.InvokeMethod, null, folder, new object[] { Path.GetFileName(lnk) });
            item.GetType().InvokeMember("InvokeVerb", BindingFlags.InvokeMethod, null, item, new object[] { "{:}" });
        }
        finally
        {
            Registry.CurrentUser.DeleteSubKeyTree(verbKey, false);
        }
        System.Threading.Thread.Sleep(800);
        return File.Exists(Path.Combine(PinnedDir, AppName + ".lnk"));
    }

    static int Install(bool noPin)
    {
        MakeShortcut(DesktopLnk, "生图工坊：文字 / 参考图 / 3D 模型 → 生成图片");
        MakeShortcut(StartLnk, "生图工坊：文字 / 参考图 / 3D 模型 → 生成图片");
        bool pinned = File.Exists(Path.Combine(PinnedDir, AppName + ".lnk"));
        if (!noPin && !pinned) pinned = PinToTaskbar(StartLnk);
        string pin = Path.Combine(PinnedDir, AppName + ".lnk");
        if (File.Exists(pin))
        {
            // 确保任务栏上的那个快捷方式也带 AppUserModelID 和独立图标
            var link = (IShellLinkW)new CShellLink();
            ((IPersistFile)link).Load(pin, 2);
            link.SetIconLocation(File.Exists(IcoPath) ? IcoPath : ExePath, 0);
            SetAumid(link);
            ((IPersistFile)link).Save(pin, true);
            Marshal.ReleaseComObject(link);
        }
        Console.WriteLine("desktop=" + DesktopLnk);
        Console.WriteLine("start=" + StartLnk);
        Console.WriteLine("pinned=" + (File.Exists(pin) ? pin : "NO"));
        return 0;
    }

    static int CheckShortcuts()
    {
        foreach (var p in new[] { DesktopLnk, StartLnk, Path.Combine(PinnedDir, AppName + ".lnk") })
            Console.WriteLine(p + " => " + (File.Exists(p) ? ReadAumid(p) : "不存在"));
        return 0;
    }

    static int Uninstall()
    {
        foreach (var p in new[] { DesktopLnk, StartLnk }) if (File.Exists(p)) File.Delete(p);
        return 0;
    }
}
