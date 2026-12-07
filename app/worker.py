"""生图内核进程。界面通过 stdin/stdout 的 JSON 行和它通信：

界面 → 内核：{"cmd":"load","model":路径,"opts":{...}} / {"cmd":"generate","job":{...}} / {"cmd":"cancel"} /
              {"cmd":"stats"} / {"cmd":"quit"}
内核 → 界面：{"ev":"hello"|"status"|"loaded"|"started"|"progress"|"image"|"done"|"error"|"log"|"stats", ...}

一个进程只服务一个界面；界面退出（stdin 关闭）内核自动退出，显存和内存全部归还。
换模型 / 释放显存时界面直接重启这个进程，最干净。
"""
from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
# transformers 装了 kernels 包时会去 HF 拉“加速算子”，离线时报错/拖慢；本地生图用不上，关掉
os.environ.setdefault("USE_HUB_KERNELS", "0")
os.environ.setdefault("HF_HUB_OFFLINE", "1")


def main():
    # 协议走原始 stdout；其它 print、库的日志全部改去 stderr，避免污染协议
    proto = os.fdopen(os.dup(1), "w", encoding="utf-8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    # 命令管道也改成私有句柄，标准输入指向 NUL。
    # Windows 上一个线程在管道上同步读时，别的线程对同一管道调 GetFileType/isatty 会一直卡住
    # （import torch 等库时就会这样，实测内核卡死在启动阶段）。
    cmd_in = os.fdopen(os.dup(0), "rb", buffering=0)
    _nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(_nul, 0)
    os.close(_nul)
    sys.stdin = open(os.devnull, "r", encoding="utf-8")
    lock = threading.Lock()

    def emit(ev: dict):
        with lock:
            proto.write(json.dumps(ev, ensure_ascii=False) + "\n")
            proto.flush()

    def log(msg: str):
        print(time.strftime("[%H:%M:%S] ") + msg, file=sys.stderr, flush=True)
        emit({"ev": "log", "msg": msg})

    cmds: queue.Queue = queue.Queue()
    cancel = threading.Event()

    def reader():
        for raw in iter(cmd_in.readline, b""):
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("cmd") == "cancel":
                cancel.set()
            else:
                cmds.put(msg)
        cmds.put({"cmd": "quit"})

    threading.Thread(target=reader, daemon=True).start()

    emit({"ev": "status", "state": "starting", "msg": "正在启动内核（加载 PyTorch）…"})
    t0 = time.time()
    try:
        import torch
        import diffusers
        import transformers
        from engine.diffusers_engine import DiffusersEngine, EngineError, gpu_info, set_vram_cap
        from engine.registry import inspect_model
        diffusers.utils.logging.set_verbosity_error()
        transformers.utils.logging.set_verbosity_error()
    except Exception as e:  # noqa: BLE001
        emit({"ev": "fatal", "msg": f"内核启动失败：{type(e).__name__}: {e}", "detail": traceback.format_exc()})
        return 2
    if torch.cuda.is_available():
        cap = set_vram_cap()
        print(f"显存上限 {cap / 2**30:.1f} GB", file=sys.stderr, flush=True)
    emit({"ev": "hello", "torch": torch.__version__, "diffusers": diffusers.__version__,
          "transformers": transformers.__version__, "startup": time.time() - t0, "pid": os.getpid(), **gpu_info()})

    engine = None
    while True:
        msg = cmds.get()
        cmd = msg.get("cmd")
        if cmd == "quit":
            break
        jid = (msg.get("job") or {}).get("id")
        try:
            if cmd == "load":
                if engine is not None:
                    engine.unload()
                    engine = None
                info = inspect_model(Path(msg["model"]))
                if info is None:
                    raise EngineError(f"不是可用的模型文件夹：{msg['model']}")
                if info.problems:
                    raise EngineError("模型文件不完整：\n" + "\n".join(info.problems[:8]))
                emit({"ev": "status", "state": "loading", "msg": f"正在加载 {info.label} …", "model": info.key})
                engine = DiffusersEngine(info.path, info.preset, msg.get("opts") or {}, log)
                res = engine.load()
                emit({"ev": "loaded", "model": info.key, "label": info.label, **res})
            elif cmd == "generate":
                cancel.clear()
                if engine is None:
                    raise EngineError("还没有加载内核")
                job = msg["job"]
                emit({"ev": "started", "id": jid})

                def prog(i, n, step, total, _jid=jid):
                    emit({"ev": "progress", "id": _jid, "image": i, "count": n, "step": step, "total": total})

                job["_on_image"] = lambda r, _jid=jid: emit({"ev": "image", "id": _jid, **r})
                t = time.time()
                res = engine.generate(job, prog, cancel.is_set)
                emit({"ev": "done", "id": jid, "images": res, "cancelled": cancel.is_set(),
                      "seconds": time.time() - t, **gpu_info()})
            elif cmd == "unload":
                if engine is not None:
                    engine.unload()
                    engine = None
                emit({"ev": "status", "state": "unloaded", "msg": "已释放模型"})
            elif cmd == "stats":
                emit({"ev": "stats", **gpu_info()})
        except EngineError as e:
            emit({"ev": "error", "id": jid, "cmd": cmd, "msg": str(e)})
        except Exception as e:  # noqa: BLE001
            tb = traceback.format_exc()
            print(tb, file=sys.stderr, flush=True)
            emit({"ev": "error", "id": jid, "cmd": cmd, "msg": f"{type(e).__name__}: {e}", "detail": tb})
    return 0


if __name__ == "__main__":
    sys.exit(main())
