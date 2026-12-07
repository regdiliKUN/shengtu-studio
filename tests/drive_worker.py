"""不开界面，直接驱动内核进程跑一组生成任务（端到端测试协议 + 引擎）。

用法：python drive_worker.py spec.json
spec = {"model": 模型文件夹, "opts": {"memory_mode": "auto"}, "out_dir": 输出目录,
        "jobs": [{"name": "t2i", "params": {...}, "refs": [图片路径...]}, ...]}
"""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def main():
    spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    # 相对路径按当前目录解析（内核进程的工作目录是 app\，要传绝对路径）
    spec["model"] = str(Path(spec["model"]).resolve())
    spec["out_dir"] = str(Path(spec["out_dir"]).resolve())
    Path(spec["out_dir"]).mkdir(parents=True, exist_ok=True)
    for job in spec["jobs"]:
        job["refs"] = [str(Path(r).resolve()) for r in job.get("refs", [])]
    p = subprocess.Popen([PY, "-X", "utf8", "-u", str(ROOT / "app" / "worker.py")], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(ROOT / "app"),
                         env={**__import__("os").environ, "HF_HUB_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"})
    errlog = open(Path(spec["out_dir"]) / "worker_stderr.log", "w", encoding="utf-8")
    threading.Thread(target=lambda: [errlog.write(l.decode("utf-8", "replace")) or errlog.flush()
                                     for l in iter(p.stderr.readline, b"")], daemon=True).start()

    peak = {"rss": 0, "private": 0}

    def sample():
        import psutil
        try:
            pr = psutil.Process(p.pid)
        except Exception:
            return
        while p.poll() is None:
            try:
                mi = pr.memory_info()
                peak["rss"] = max(peak["rss"], mi.rss)
                peak["private"] = max(peak["private"], getattr(mi, "private", 0))
            except Exception:
                pass
            time.sleep(0.5)

    threading.Thread(target=sample, daemon=True).start()

    def send(m):
        p.stdin.write((json.dumps(m, ensure_ascii=False) + "\n").encode())
        p.stdin.flush()

    def wait_for(kinds, jid=None, verbose=True):
        while True:
            line = p.stdout.readline()
            if not line:
                return {"ev": "exit"}
            ev = json.loads(line)
            k = ev.get("ev")
            if k == "progress":
                if ev["step"] in (0, 1) or ev["step"] == ev["total"] or ev["step"] % 10 == 0:
                    print(f"  progress img{ev['image']} step {ev['step']}/{ev['total']} t={time.time() - t0:.1f}s", flush=True)
                continue
            if verbose:
                s = {k2: v for k2, v in ev.items() if k2 not in ("caps",)}
                print(" ", json.dumps(s, ensure_ascii=False)[:600], flush=True)
                if "caps" in ev:
                    print("   caps:", json.dumps(ev["caps"], ensure_ascii=False), flush=True)
            if k in kinds or k in ("error", "fatal", "exit"):
                return ev

    t0 = time.time()
    ev = wait_for({"hello"})
    send({"cmd": "load", "model": spec["model"], "opts": spec.get("opts", {})})
    t0 = time.time()
    ev = wait_for({"loaded"})
    if ev.get("ev") != "loaded":
        print("LOAD FAILED")
        send({"cmd": "quit"})
        return 1
    for i, job in enumerate(spec["jobs"]):
        jid = f"job{i}"
        print(f"== {job.get('name', jid)}", flush=True)
        t0 = time.time()
        send({"cmd": "generate", "job": {"id": jid, "params": job["params"], "refs": job.get("refs", []),
                                         "ref_names": [], "out_dir": spec["out_dir"],
                                         "basename": job.get("name", jid)}})
        ev = wait_for({"done"})
        print(f"   -> {time.time() - t0:.1f}s", flush=True)
    print(f"内核进程内存峰值：工作集 {peak['rss'] / 2**30:.1f} GB，私有 {peak['private'] / 2**30:.1f} GB", flush=True)
    send({"cmd": "quit"})
    p.wait(timeout=60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
