"""界面这边管理内核进程：启动/重启/发命令，把内核的 JSON 事件转成 Qt 信号。"""
from __future__ import annotations

import collections
import json
import os
import subprocess
import threading
import time

from PySide6.QtCore import QObject, Signal

from common import APP_DIR, LOG_DIR, runtime_python


class WorkerClient(QObject):
    event = Signal(dict)          # 内核发来的每个事件（已在主线程）
    state_changed = Signal(str, str)
    log_line = Signal(str)
    _raw = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc: subprocess.Popen | None = None
        self.state = "stopped"
        self.state_msg = ""
        self.model_key = ""
        self.loaded_info: dict = {}
        self.caps: dict = {}
        self.hello: dict = {}
        self._pending: list[dict] = []
        self._gen = 0
        self.logs = collections.deque(maxlen=800)
        self._raw.connect(self._on_raw)
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        self._log_path = LOG_DIR / "worker.log"
        try:
            if self._log_path.exists() and self._log_path.stat().st_size > 5 * 1024 * 1024:
                self._log_path.replace(LOG_DIR / "worker.old.log")
        except OSError:
            pass

    # ------------------------------------------------------------------ 进程
    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def start(self):
        if self.running:
            return
        self._gen += 1
        gen = self._gen
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["HF_HUB_OFFLINE"] = "1"           # 内核只读本地模型，从不联网
        env["TOKENIZERS_PARALLELISM"] = "false"
        cmd = [runtime_python(windowed=False), "-X", "utf8", "-u", str(APP_DIR / "worker.py")]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     cwd=str(APP_DIR), env=env, creationflags=flags, bufsize=0)
        self._set_state("starting", "正在启动内核…")
        self.model_key, self.caps, self.loaded_info = "", {}, {}
        threading.Thread(target=self._read_out, args=(self.proc, gen), daemon=True).start()
        threading.Thread(target=self._read_err, args=(self.proc,), daemon=True).start()

    def stop(self, wait: float = 4.0):
        p = self.proc
        if p is None:
            return
        self._gen += 1  # 旧进程的事件一律忽略
        try:
            if p.poll() is None:
                p.stdin.write(b'{"cmd":"quit"}\n')
                p.stdin.flush()
                p.stdin.close()
        except Exception:
            pass
        t0 = time.time()
        while p.poll() is None and time.time() - t0 < wait:
            time.sleep(0.05)
        if p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass
        self.proc = None
        self.model_key, self.caps, self.loaded_info = "", {}, {}
        self._pending.clear()
        self._set_state("stopped", "内核已停止")

    def restart(self):
        self.stop()
        self.start()

    def send(self, msg: dict):
        if not self.running:
            self.start()
        if self.state == "starting":
            self._pending.append(msg)
            return
        self._write(msg)

    def _write(self, msg: dict):
        try:
            self.proc.stdin.write((json.dumps(msg, ensure_ascii=False) + "\n").encode("utf-8"))
            self.proc.stdin.flush()
        except Exception as e:  # noqa: BLE001
            self._set_state("error", f"内核通信失败：{e}")

    # ------------------------------------------------------------------ 命令
    def load(self, model_path: str, opts: dict):
        self.model_key = ""
        self.caps = {}
        self._set_state("loading", "正在加载模型…")
        self.send({"cmd": "load", "model": model_path, "opts": opts})

    def generate(self, job: dict):
        self.send({"cmd": "generate", "job": job})

    def cancel(self):
        if self.running:
            self._write({"cmd": "cancel"})

    # ------------------------------------------------------------------ 读线程
    def _read_out(self, proc, gen):
        for raw in iter(proc.stdout.readline, b""):
            try:
                ev = json.loads(raw.decode("utf-8", "replace"))
            except Exception:
                continue
            self._raw.emit((gen, ev))
        code = proc.wait()
        self._raw.emit((gen, {"ev": "exit", "code": code}))

    def _read_err(self, proc):
        try:
            f = open(self._log_path, "a", encoding="utf-8")
        except OSError:
            f = None
        if f:
            f.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 内核启动 pid={proc.pid} =====\n")
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            if not line:
                continue
            self.logs.append(line)
            if f:
                f.write(line + "\n")
                f.flush()
        if f:
            f.close()

    # ------------------------------------------------------------------ 事件（主线程）
    def _on_raw(self, item):
        gen, ev = item
        if gen != self._gen:
            return
        kind = ev.get("ev")
        if kind == "hello":
            self.hello = ev
            self._set_state("idle", "内核就绪，未加载模型")
            pend, self._pending = self._pending, []
            for m in pend:
                if m.get("cmd") == "load":
                    self._set_state("loading", "正在加载模型…")
                self._write(m)
        elif kind == "status":
            st = ev.get("state")
            if st in ("loading", "starting"):
                self._set_state(st, ev.get("msg", ""))
            elif st == "unloaded":
                self.model_key, self.caps = "", {}
                self._set_state("idle", ev.get("msg", ""))
        elif kind == "loaded":
            self.model_key = ev.get("model", "")
            self.caps = ev.get("caps", {})
            self.loaded_info = ev
            self._set_state("ready", "就绪")
        elif kind == "started":
            self._set_state("busy", "生成中…")
        elif kind == "done":
            self._set_state("ready", "就绪")
        elif kind == "error":
            if ev.get("cmd") == "load":
                self.model_key, self.caps = "", {}
                self._set_state("error", ev.get("msg", "加载失败"))
            else:
                self._set_state("ready" if self.model_key else "idle", "就绪" if self.model_key else "")
        elif kind == "fatal":
            self._set_state("error", ev.get("msg", "内核启动失败"))
        elif kind == "exit":
            if self.proc is not None and self.proc.poll() is not None:
                self.proc = None
            code = ev.get("code")
            self.model_key, self.caps = "", {}
            self._set_state("crashed" if code not in (0, None) else "stopped",
                            f"内核已退出（代码 {code}）" if code else "内核已停止")
        elif kind == "log":
            self.log_line.emit(ev.get("msg", ""))
        self.event.emit(ev)

    def _set_state(self, st: str, msg: str):
        self.state, self.state_msg = st, msg
        self.state_changed.emit(st, msg)
