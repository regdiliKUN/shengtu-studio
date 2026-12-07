"""打包 / 安装：生成图标 → 编译启动器 exe → （可选）建 runtime / models 目录链接 → 创建桌面、开始菜单快捷方式。

用法（用运行环境里的 python）：
  runtime\\python.exe -X utf8 tools\\build.py [--data-root D:\\ShengTuData] [--no-pin] [--no-shortcuts]

  --data-root  运行环境和模型放在别的盘（比如固态盘）时用：在程序目录里建 runtime、models 两个目录链接指过去
  --no-pin     不尝试固定到任务栏（Windows 10 新版本已不允许程序自己固定，失败也不影响）
  --no-shortcuts 只编译 exe，不动快捷方式
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = "生图工坊"
CSC = Path(os.environ.get("WINDIR", r"C:\Windows")) / r"Microsoft.NET\Framework64\v4.0.30319\csc.exe"


def run(cmd, **kw):
    print(">", " ".join(str(c) for c in cmd))
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr.strip())
        raise SystemExit(f"失败：{cmd[0]} 返回 {r.returncode}")
    return r


def junction(link: Path, target: Path):
    if link.exists() or os.path.islink(link):
        try:
            if Path(os.path.realpath(link)) == target.resolve():
                return
        except OSError:
            pass
        if link.is_dir() and not any(link.iterdir()):
            link.rmdir()
        else:
            print(f"跳过：{link} 已存在且不是指向 {target} 的链接")
            return
    target.mkdir(parents=True, exist_ok=True)
    run(["cmd", "/c", "mklink", "/J", str(link), str(target)])


def main():
    args = sys.argv[1:]
    data_root = None
    if "--data-root" in args:
        i = args.index("--data-root")
        data_root = Path(args[i + 1])
    assets = ROOT / "app" / "assets"
    run([sys.executable, "-X", "utf8", str(ROOT / "tools" / "make_icon.py"), str(assets)])
    ico = ROOT / f"{APP}.ico"
    shutil.copy2(assets / "icon.ico", ico)

    if not CSC.exists():
        raise SystemExit(f"找不到 C# 编译器 {CSC}（Windows 自带的 .NET Framework 4）")
    out_tmp = ROOT / "tools" / "launcher" / "ShengTuLauncher.exe"
    run([str(CSC), "/nologo", "/codepage:65001", "/target:winexe", "/platform:x64", "/optimize+",
         f"/win32icon:{assets / 'icon.ico'}", f"/out:{out_tmp}", "/r:System.Windows.Forms.dll",
         str(ROOT / "tools" / "launcher" / "Launcher.cs")])
    exe = ROOT / f"{APP}.exe"
    shutil.copy2(out_tmp, exe)
    print("exe:", exe, exe.stat().st_size, "bytes")

    if data_root:
        junction(ROOT / "runtime", data_root / "runtime")
        if not (ROOT / "模型库").exists():
            junction(ROOT / "models", data_root / "models")
    (ROOT / "outputs").mkdir(exist_ok=True)

    if "--no-shortcuts" not in args:
        cmd = [str(exe), "--install"] + (["--no-pin"] if "--no-pin" in args else [])
        run(cmd)
        run([str(exe), "--check-shortcuts"])


if __name__ == "__main__":
    main()
