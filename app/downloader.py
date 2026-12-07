"""模型下载器：HuggingFace / hf-mirror / 魔搭(ModelScope) 三个源，断点续传 + SHA256 校验。

既可被界面当子进程调用（stdout 输出 JSON 行进度），也可命令行单独用：
  python downloader.py --repo Qwen/Qwen-Image-2.1 --dest models\\Qwen-Image-2.1
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import requests

SOURCES = {
    "huggingface": "https://huggingface.co",
    "hf-mirror": "https://hf-mirror.com",
    "modelscope": "https://www.modelscope.cn",
}
AUTO_ORDER = ["huggingface", "hf-mirror", "modelscope"]
CHUNK = 1 << 20
MANIFEST = ".shengtu_download.json"


class DownloadError(Exception):
    pass


def _session(token: str | None, source: str) -> requests.Session:
    s = requests.Session()
    s.headers["User-Agent"] = "ShengTuStudio-downloader/1.0"
    if token and source in ("huggingface", "hf-mirror"):
        s.headers["Authorization"] = f"Bearer {token}"
    return s


def list_files(repo: str, source: str, token: str | None = None, revision: str | None = None) -> list[dict]:
    """返回 [{path, size, sha256|None}]。"""
    s = _session(token, source)
    if source == "modelscope":
        rev = revision or "master"
        url = f"{SOURCES[source]}/api/v1/models/{repo}/repo/files"
        r = s.get(url, params={"Revision": rev, "Recursive": "True"}, timeout=30)
        if r.status_code != 200:
            raise DownloadError(f"魔搭列文件失败 HTTP {r.status_code}")
        d = r.json()
        if d.get("Code") != 200:
            raise DownloadError(f"魔搭：{d.get('Message')}")
        out = []
        for f in d["Data"]["Files"]:
            if f.get("Type") != "blob":
                continue
            out.append({"path": f["Path"], "size": int(f.get("Size") or 0), "sha256": (f.get("Sha256") or None)})
        return out
    rev = revision or "main"
    url = f"{SOURCES[source]}/api/models/{repo}/tree/{rev}"
    out = []
    params = {"recursive": "true"}
    while url:
        r = s.get(url, params=params, timeout=30)
        if r.status_code in (401, 403):
            raise DownloadError("这个模型需要登录授权（gated）：请在 huggingface.co 同意协议，并在设置里填 HF Token")
        if r.status_code != 200:
            raise DownloadError(f"{source} 列文件失败 HTTP {r.status_code}")
        for f in r.json():
            if f.get("type") != "file":
                continue
            lfs = f.get("lfs") or {}
            out.append({"path": f["path"], "size": int(f.get("size") or 0), "sha256": lfs.get("oid")})
        nxt = r.links.get("next", {}).get("url") if r.links else None
        url, params = nxt, None
    return out


def file_url(repo: str, source: str, path: str, revision: str | None = None) -> str:
    if source == "modelscope":
        return f"{SOURCES[source]}/models/{repo}/resolve/{revision or 'master'}/{path}"
    return f"{SOURCES[source]}/{repo}/resolve/{revision or 'main'}/{path}"


def _match(path: str, patterns: list[str] | None) -> bool:
    return any(fnmatch.fnmatch(path, p) for p in patterns or [])


def select_files(files, include=None, exclude=None):
    sel = []
    for f in files:
        p = f["path"]
        if include and not _match(p, include):
            continue
        if exclude and _match(p, exclude):
            continue
        sel.append(f)
    return sel


class Reporter:
    def __init__(self, emit):
        self.emit = emit
        self.last = 0.0

    def __call__(self, ev: dict, force=False):
        now = time.time()
        if force or ev.get("ev") != "progress" or now - self.last > 0.5:
            self.last = now
            self.emit(ev)


def _sha256_file(path: Path, h=None):
    h = h or hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(8 * CHUNK)
            if not b:
                break
            h.update(b)
    return h


def download(repo: str, dest: str | Path, source: str = "auto", include=None, exclude=None,
             token: str | None = None, emit=None, should_stop=None) -> dict:
    emit = emit or (lambda ev: None)
    rep = Reporter(emit)
    should_stop = should_stop or (lambda: False)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)

    order = AUTO_ORDER if source == "auto" else [source]
    files, used, errors = None, None, []
    for src in order:
        try:
            rep({"ev": "log", "msg": f"从 {src} 读取文件列表…"}, True)
            files = list_files(repo, src, token)
            used = src
            break
        except Exception as e:  # noqa: BLE001
            errors.append(f"{src}: {e}")
    if files is None:
        raise DownloadError("所有下载源都失败：\n" + "\n".join(errors))

    files = select_files(files, include, exclude)
    if not files:
        raise DownloadError("没有匹配的文件（检查 include/exclude）")
    total = sum(f["size"] for f in files)
    man_path = dest / MANIFEST
    try:
        manifest = json.loads(man_path.read_text(encoding="utf-8"))
    except Exception:
        manifest = {}
    manifest.update({"repo": repo, "source": used})
    verified = manifest.setdefault("verified", {})

    def save_manifest():
        man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    rep({"ev": "start", "repo": repo, "source": used, "files": len(files), "total": total}, True)
    done_bytes = 0
    t0 = time.time()
    sess = _session(token, used)
    speed_window: list[tuple[float, int]] = []

    def progress(cur_file, file_done):
        now = time.time()
        speed_window.append((now, done_bytes + file_done))
        while len(speed_window) > 2 and now - speed_window[0][0] > 8:
            speed_window.pop(0)
        dt = now - speed_window[0][0]
        spd = (speed_window[-1][1] - speed_window[0][1]) / dt if dt > 0.5 else 0.0
        rep({"ev": "progress", "file": cur_file, "done": done_bytes + file_done, "total": total, "speed": spd,
             "elapsed": now - t0})

    for i, f in enumerate(sorted(files, key=lambda x: x["size"])):
        if should_stop():
            raise DownloadError("已取消")
        rel = f["path"]
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        sha = f.get("sha256")
        if target.exists() and target.stat().st_size == f["size"]:
            if not sha or verified.get(rel) == sha:
                done_bytes += f["size"]
                continue
            rep({"ev": "log", "msg": f"校验已有文件 {rel} …"}, True)
            if _sha256_file(target).hexdigest() == sha:
                verified[rel] = sha
                save_manifest()
                done_bytes += f["size"]
                continue
            target.unlink()
        part = target.with_name(target.name + ".part")
        url = file_url(repo, used, rel)
        attempts = 0
        while True:
            attempts += 1
            try:
                have = part.stat().st_size if part.exists() else 0
                if have > f["size"]:
                    part.unlink(); have = 0
                h = hashlib.sha256() if sha else None
                if h and have:
                    rep({"ev": "log", "msg": f"续传 {rel}（已有 {have/1e9:.2f} GB，先校验已下载部分）"}, True)
                    _sha256_file(part, h)
                headers = {"Range": f"bytes={have}-"} if have else {}
                if have < f["size"] or f["size"] == 0:
                    with sess.get(url, headers=headers, stream=True, timeout=(20, 90), allow_redirects=True) as r:
                        if r.status_code == 416:
                            pass
                        elif r.status_code == 200 and have:
                            have = 0
                            h = hashlib.sha256() if sha else None
                            part.unlink(missing_ok=True)
                        elif r.status_code not in (200, 206):
                            raise DownloadError(f"HTTP {r.status_code}")
                        if r.status_code in (200, 206):
                            with open(part, "ab") as out:
                                got = have
                                for chunk in r.iter_content(CHUNK):
                                    if should_stop():
                                        raise DownloadError("已取消")
                                    if not chunk:
                                        continue
                                    out.write(chunk)
                                    if h:
                                        h.update(chunk)
                                    got += len(chunk)
                                    progress(rel, got)
                size_now = part.stat().st_size if part.exists() else 0
                if f["size"] and size_now != f["size"]:
                    raise DownloadError(f"大小不符 {size_now} != {f['size']}")
                if h and h.hexdigest() != sha:
                    part.unlink(missing_ok=True)
                    raise DownloadError("SHA256 校验失败，已删除重下")
                os.replace(part, target)
                if sha:
                    verified[rel] = sha
                    save_manifest()
                break
            except DownloadError as e:
                if "已取消" in str(e):
                    raise
                if attempts >= 6:
                    raise DownloadError(f"{rel} 下载失败：{e}")
                rep({"ev": "log", "msg": f"{rel}：{e}，{attempts * 5} 秒后重试"}, True)
                time.sleep(attempts * 5)
            except (requests.RequestException, OSError) as e:
                if attempts >= 6:
                    raise DownloadError(f"{rel} 下载失败：{e}")
                rep({"ev": "log", "msg": f"{rel}：网络错误 {e.__class__.__name__}，{attempts * 5} 秒后重试"}, True)
                time.sleep(attempts * 5)
        done_bytes += f["size"]
        rep({"ev": "file_done", "file": rel, "index": i + 1, "count": len(files)}, True)

    save_manifest()
    rep({"ev": "done", "repo": repo, "dest": str(dest), "total": total, "seconds": time.time() - t0}, True)
    return {"source": used, "total": total}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--dest", required=True)
    ap.add_argument("--source", default="auto", choices=["auto"] + list(SOURCES))
    ap.add_argument("--include", nargs="*")
    ap.add_argument("--exclude", nargs="*")
    ap.add_argument("--token-env", default="SHENGTU_HF_TOKEN", help="从这个环境变量读 HF Token（不走命令行，避免泄露）")
    a = ap.parse_args()
    out = sys.stdout

    def emit(ev):
        out.write(json.dumps(ev, ensure_ascii=False) + "\n")
        out.flush()

    try:
        download(a.repo, a.dest, a.source, a.include, a.exclude, os.environ.get(a.token_env) or None, emit)
    except Exception as e:  # noqa: BLE001
        emit({"ev": "error", "msg": str(e)})
        sys.exit(1)


if __name__ == "__main__":
    main()
