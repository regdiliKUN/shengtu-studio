"""生图工坊：路径、配置、共用小工具（界面进程和内核进程都会用到，不能 import torch / Qt）。"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

APP_NAME = "生图工坊"
APP_ID = "regdiliKUN.ShengTuStudio"  # 任务栏分组用的 AppUserModelID，快捷方式里写同一个
VERSION = "1.0.0"

APP_DIR = Path(__file__).resolve().parent
ROOT = APP_DIR.parent  # 本地包体根目录（I 盘）
ASSETS = APP_DIR / "assets"
CONFIG_PATH = ROOT / "config.json"
LOG_DIR = ROOT / "logs"


def default_models_dir() -> Path:
    """模型库默认位置：环境变量 SHENGTU_MODELS > 程序目录下已有的 models / 模型库（可以是指向固态盘的目录链接）。"""
    env = os.environ.get("SHENGTU_MODELS")
    if env:
        return Path(env)
    for name in ("models", "模型库"):
        if (ROOT / name).exists():
            return ROOT / name
    return ROOT / "models"


DEFAULTS: dict = {
    "models_dir": str(default_models_dir()),
    "outputs_dir": str(ROOT / "outputs"),
    "active_model": "",
    "memory_mode": "auto",
    "idle_unload_minutes": 15,
    "download_source": "auto",
    "hf_token": "",
    "ollama_url": "http://127.0.0.1:11434",
    "ollama_text_model": "qwen3:8b",
    "ollama_vision_model": "qwen2.5vl:7b",
    "fp8": "auto",
    "preload": True,
    "params": {},
    "window": {},
}

_lock = threading.Lock()


def runtime_python(windowed: bool = False) -> str:
    """内核/下载进程用的 python.exe（和界面同一个运行环境）。"""
    exe = Path(sys.executable)
    name = "pythonw.exe" if windowed else "python.exe"
    cand = exe.with_name(name)
    if cand.exists():
        return str(cand)
    return str(exe)


def load_config() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            cfg.update(data)
    except FileNotFoundError:
        pass
    except Exception:
        # 配置损坏：备份后用默认值，避免程序起不来
        try:
            CONFIG_PATH.replace(CONFIG_PATH.with_suffix(".json.broken"))
        except Exception:
            pass
    return cfg


def save_config(cfg: dict) -> None:
    with _lock:
        tmp = CONFIG_PATH.with_suffix(".json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)


def human_bytes(n: float) -> str:
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def human_secs(s: float) -> str:
    s = max(0, int(s))
    if s < 60:
        return f"{s} 秒"
    if s < 3600:
        return f"{s // 60} 分 {s % 60:02d} 秒"
    return f"{s // 3600} 小时 {s % 3600 // 60:02d} 分"


def dir_size(path: Path) -> int:
    total = 0
    for dp, _dn, fn in os.walk(path):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total
