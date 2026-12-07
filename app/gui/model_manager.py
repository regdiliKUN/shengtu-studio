"""模型管理：已安装内核列表 / 切换 / 下载新模型 / 升级内核库（diffusers）。

“内核”就是模型库里的一个文件夹。任何 diffusers 格式（有 model_index.json）的模型都能直接用；
新模型出来：在这里输入仓库名下载，或自己把文件夹放进模型库再点刷新。
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path

import requests
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from common import APP_DIR, ROOT, human_bytes, human_secs, runtime_python
from engine.presets import CATALOG, DIFFUSERS_INCLUDE
from engine.registry import scan

from . import theme


# ---------------------------------------------------------------------- 回收站
class SHFILEOPSTRUCTW(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_uint16), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def send_to_recycle_bin(path: str) -> bool:
    FO_DELETE, FOF_ALLOWUNDO, FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI = 3, 0x40, 0x10, 0x4, 0x400
    op = SHFILEOPSTRUCTW()
    op.wFunc = FO_DELETE
    op.pFrom = str(Path(path).resolve()) + "\0"
    op.fFlags = FOF_ALLOWUNDO | FOF_NOCONFIRMATION | FOF_SILENT | FOF_NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    return res == 0 and not op.fAnyOperationsAborted


# ---------------------------------------------------------------------- 子进程（下载 / pip）
class ProcRunner(QObject):
    line = Signal(str)
    event = Signal(dict)
    finished = Signal(int)
    _sig = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = None
        self._sig.connect(self._dispatch)

    def start(self, args, env_extra=None, json_lines=False):
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env.update(env_extra or {})
        self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=str(APP_DIR),
                                     env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        threading.Thread(target=self._read, args=(self.proc, json_lines), daemon=True).start()

    def _read(self, proc, json_lines):
        for raw in iter(proc.stdout.readline, b""):
            s = raw.decode("utf-8", "replace").rstrip()
            if not s:
                continue
            if json_lines:
                try:
                    self._sig.emit(("ev", json.loads(s)))
                    continue
                except Exception:
                    pass
            self._sig.emit(("line", s))
        self._sig.emit(("end", proc.wait()))

    def _dispatch(self, item):
        kind, val = item
        if kind == "ev":
            self.event.emit(val)
        elif kind == "line":
            self.line.emit(val)
        else:
            self.proc = None
            self.finished.emit(val)

    @property
    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def stop(self):
        if self.running:
            try:
                self.proc.kill()
            except Exception:
                pass


# ---------------------------------------------------------------------- 对话框
class ModelManager(QDialog):
    use_model = Signal(str)
    models_changed = Signal()
    stop_worker = Signal()
    restart_worker = Signal()

    def __init__(self, cfg: dict, current_key: str, worker_versions: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("模型管理（可替换的生图内核）")
        self.resize(1020, 680)
        self.cfg = cfg
        self.current_key = current_key
        self.versions = worker_versions or {}
        self.models = []
        self.dl = ProcRunner(self)
        self.dl.event.connect(self._dl_event)
        self.dl.line.connect(lambda s: self.dl_log.appendPlainText(s))
        self.dl.finished.connect(self._dl_finished)
        self.pip = ProcRunner(self)
        self.pip.line.connect(lambda s: self.pip_log.appendPlainText(s))
        self.pip.finished.connect(self._pip_finished)

        tabs = QTabWidget()
        tabs.addTab(self._tab_installed(), "已安装的内核")
        tabs.addTab(self._tab_download(), "下载新模型")
        tabs.addTab(self._tab_core(), "内核库（diffusers）")
        lay = QVBoxLayout(self)
        lay.addWidget(tabs)
        self.refresh()

    # ---------------- 已安装
    def _tab_installed(self):
        w = QWidget()
        v = QVBoxLayout(w)
        top = QLabel(f"模型库：{self.cfg['models_dir']}（放在固态盘上，加载更快）")
        top.setObjectName("Info")
        v.addWidget(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["名称", "类型（管线）", "大小", "许可", "状态"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4):
            self.table.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._sel_changed)
        self.table.itemDoubleClicked.connect(lambda _it: self._use())
        v.addWidget(self.table, 1)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setObjectName("Info")
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.detail.setMinimumHeight(70)
        v.addWidget(self.detail)
        row = QHBoxLayout()
        self.btn_use = QPushButton("设为当前内核")
        self.btn_use.setObjectName("Primary")
        self.btn_use.clicked.connect(self._use)
        b_open = QPushButton("打开模型文件夹")
        b_open.clicked.connect(self._open_sel)
        b_lib = QPushButton("打开模型库")
        b_lib.clicked.connect(lambda: os.startfile(self.cfg["models_dir"]))
        b_ref = QPushButton("刷新")
        b_ref.clicked.connect(self.refresh)
        b_del = QPushButton("移到回收站…")
        b_del.clicked.connect(self._delete)
        row.addWidget(self.btn_use)
        row.addWidget(b_open)
        row.addWidget(b_lib)
        row.addWidget(b_ref)
        row.addStretch(1)
        row.addWidget(b_del)
        v.addLayout(row)
        hint = QLabel("换内核 = 选一个模型点「设为当前内核」。自己下载的 diffusers 格式模型文件夹（里面有 model_index.json）"
                      "直接放进模型库，点刷新就会出现在这里。")
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        v.addWidget(hint)
        return w

    def refresh(self):
        self.models = scan(self.cfg["models_dir"])
        self.table.setRowCount(len(self.models))
        for r, m in enumerate(self.models):
            name = m.label + ("   ★ 当前" if m.key == self.current_key else "")
            vals = [name, m.pipeline or "?", human_bytes(m.size), m.license or "未知",
                    "可用" if m.ok else "不完整"]
            for c, val in enumerate(vals):
                it = QTableWidgetItem(val)
                if c == 4:
                    it.setForeground(Qt.green if m.ok else Qt.yellow)
                if c == 3 and m.commercial is False:
                    it.setForeground(Qt.yellow)
                self.table.setItem(r, c, it)
        self._refresh_catalog()
        self._update_space()
        if self.models:
            idx = next((i for i, m in enumerate(self.models) if m.key == self.current_key), 0)
            self.table.selectRow(idx)

    def _sel(self):
        r = self.table.currentRow()
        return self.models[r] if 0 <= r < len(self.models) else None

    def _sel_changed(self):
        m = self._sel()
        if not m:
            self.detail.setText("")
            return
        txt = f"<b>{m.label}</b>　{m.desc}<br>位置：{m.path}"
        if m.repo:
            txt += f"　　来源：{m.repo}"
        if m.problems:
            txt += "<br><span style='color:#f5b84b'>问题：" + "；".join(m.problems[:5]) + "</span>"
        self.detail.setText(txt)
        self.btn_use.setEnabled(m.ok)

    def _use(self):
        m = self._sel()
        if m and m.ok:
            self.current_key = m.key
            self.use_model.emit(m.key)
            self.refresh()

    def _open_sel(self):
        m = self._sel()
        if m:
            os.startfile(str(m.path))

    def _delete(self):
        m = self._sel()
        if not m:
            return
        if m.key == self.current_key:
            QMessageBox.information(self, "不能删除", "这是正在使用的内核，先换成别的再删除。")
            return
        r = QMessageBox.question(self, "移到回收站",
                                 f"把模型「{m.label}」（{human_bytes(m.size)}）移到回收站？\n{m.path}\n\n"
                                 "回收站里还能还原；清空回收站后才真正删除。")
        if r != QMessageBox.Yes:
            return
        if send_to_recycle_bin(str(m.path)):
            self.refresh()
            self.models_changed.emit()
        else:
            QMessageBox.warning(self, "失败", "没能移到回收站（文件可能被占用）。")

    # ---------------- 下载
    def _tab_download(self):
        w = QWidget()
        v = QVBoxLayout(w)
        intro = QLabel("推荐的模型（下载到模型库后就能在「已安装的内核」里切换）。标“需授权”的要先在 huggingface.co "
                       "登录并同意模型协议，再到「设置」里填 HF Token。")
        intro.setWordWrap(True)
        intro.setObjectName("Info")
        v.addWidget(intro)
        self.cat = QTableWidget(0, 4)
        self.cat.setHorizontalHeaderLabels(["模型", "大小", "说明", "状态"])
        self.cat.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        for c in (0, 1, 3):
            self.cat.horizontalHeader().setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.cat.verticalHeader().setVisible(False)
        self.cat.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.cat.setSelectionMode(QAbstractItemView.SingleSelection)
        self.cat.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.cat.itemSelectionChanged.connect(self._cat_sel)
        v.addWidget(self.cat, 1)

        row = QHBoxLayout()
        row.addWidget(QLabel("仓库名"))
        self.ed_repo = QLineEdit()
        self.ed_repo.setPlaceholderText("例如 Qwen/Qwen-Image-2.1（HuggingFace 或魔搭上的模型 ID）")
        self.ed_repo.textChanged.connect(self._repo_changed)
        row.addWidget(self.ed_repo, 2)
        row.addWidget(QLabel("存为"))
        self.ed_folder = QLineEdit()
        self.ed_folder.setPlaceholderText("文件夹名")
        row.addWidget(self.ed_folder, 1)
        row.addWidget(QLabel("来源"))
        self.cmb_src = QComboBox()
        for k, n in (("auto", "自动"), ("huggingface", "HuggingFace"), ("hf-mirror", "hf-mirror 镜像"),
                     ("modelscope", "魔搭 ModelScope")):
            self.cmb_src.addItem(n, k)
        self.cmb_src.setCurrentIndex(max(0, self.cmb_src.findData(self.cfg.get("download_source", "auto"))))
        row.addWidget(self.cmb_src)
        self.btn_dl = QPushButton("开始下载")
        self.btn_dl.setObjectName("Primary")
        self.btn_dl.clicked.connect(self._start_dl)
        row.addWidget(self.btn_dl)
        v.addLayout(row)
        row = QHBoxLayout()
        self.dl_label = QLabel("")
        self.dl_label.setObjectName("Info")
        row.addWidget(self.dl_label, 1)
        self.space_label = QLabel("")
        self.space_label.setObjectName("Hint")
        row.addWidget(self.space_label)
        self.btn_stop = QPushButton("暂停")
        self.btn_stop.setEnabled(False)
        self.btn_stop.setToolTip("停下后再点开始下载会从断点续传")
        self.btn_stop.clicked.connect(self.dl.stop)
        row.addWidget(self.btn_stop)
        v.addLayout(row)
        self.dl_bar = QProgressBar()
        self.dl_bar.setRange(0, 1000)
        v.addWidget(self.dl_bar)
        self.dl_log = QPlainTextEdit()
        self.dl_log.setReadOnly(True)
        self.dl_log.setMaximumHeight(110)
        v.addWidget(self.dl_log)
        return w

    def _refresh_catalog(self):
        have = {m.repo for m in self.models if m.repo} | {m.key for m in self.models}
        self.cat.setRowCount(len(CATALOG))
        for r, c in enumerate(CATALOG):
            st = "已安装" if (c["repo"] in have or c["name"] in have) else ("需授权" if c.get("gated") else "")
            for col, val in enumerate([c["name"], f"{c['size_gb']:.0f} GB", c["note"], st]):
                self.cat.setItem(r, col, QTableWidgetItem(val))

    def _cat_sel(self):
        r = self.cat.currentRow()
        if 0 <= r < len(CATALOG):
            self.ed_repo.setText(CATALOG[r]["repo"])
            self.ed_folder.setText(CATALOG[r]["name"])

    def _repo_changed(self, t):
        t = t.strip()
        if "/" in t and not self.ed_folder.isModified():
            self.ed_folder.setText(re.sub(r"[^\w.\-]+", "_", t.split("/")[-1]))

    def _update_space(self):
        try:
            d = Path(self.cfg["models_dir"])
            d.mkdir(parents=True, exist_ok=True)
            free = shutil.disk_usage(d).free
            self.space_label.setText(f"模型库所在盘剩余 {human_bytes(free)}")
        except Exception:
            pass

    def _start_dl(self):
        if self.dl.running:
            return
        repo = self.ed_repo.text().strip()
        folder = self.ed_folder.text().strip() or (repo.split("/")[-1] if repo else "")
        if not re.match(r"^[\w.\-]+/[\w.\-]+$", repo):
            QMessageBox.information(self, "仓库名不对", "请填 作者/模型名 这种格式，例如 Qwen/Qwen-Image-2.1")
            return
        dest = Path(self.cfg["models_dir"]) / folder
        token = self.cfg.get("hf_token", "")
        args = [runtime_python(), "-X", "utf8", str(APP_DIR / "downloader.py"), "--repo", repo, "--dest", str(dest),
                "--source", self.cmb_src.currentData(), "--include", *DIFFUSERS_INCLUDE]
        self.dl_log.clear()
        self.dl_log.appendPlainText(f"开始：{repo} → {dest}")
        self.dl.start(args, {"SHENGTU_HF_TOKEN": token} if token else None, json_lines=True)
        self.btn_dl.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self._dl_total = 0

    def _dl_event(self, ev):
        k = ev.get("ev")
        if k == "start":
            self._dl_total = ev.get("total", 0)
            free = shutil.disk_usage(self.cfg["models_dir"]).free
            self.dl_log.appendPlainText(f"来源 {ev.get('source')}，{ev.get('files')} 个文件，共 {human_bytes(self._dl_total)}")
            if self._dl_total > free:
                self.dl_log.appendPlainText("⚠ 磁盘空间不够！已停止。")
                self.dl.stop()
        elif k == "progress":
            done, total, spd = ev.get("done", 0), ev.get("total", 1), ev.get("speed", 0)
            self.dl_bar.setValue(int(1000 * done / max(total, 1)))
            eta = (total - done) / spd if spd > 1 else 0
            self.dl_label.setText(f"{human_bytes(done)} / {human_bytes(total)} · {human_bytes(spd)}/s · "
                                  f"剩余约 {human_secs(eta)} · {ev.get('file', '')}")
        elif k in ("log", "file_done"):
            self.dl_log.appendPlainText(ev.get("msg") or f"完成 {ev.get('file')}（{ev.get('index')}/{ev.get('count')}）")
        elif k == "done":
            self.dl_bar.setValue(1000)
            self.dl_label.setText(f"下载完成：{ev.get('dest')}（用时 {human_secs(ev.get('seconds', 0))}）")
        elif k == "error":
            self.dl_log.appendPlainText("出错：" + ev.get("msg", ""))
            self.dl_label.setText("下载出错，见下方日志")

    def _dl_finished(self, code):
        self.btn_dl.setEnabled(True)
        self.btn_stop.setEnabled(False)
        if code != 0 and "完成" not in self.dl_label.text():
            self.dl_log.appendPlainText("已停止（再点开始下载会断点续传）")
        self.refresh()
        self.models_changed.emit()

    # ---------------- 内核库
    def _tab_core(self):
        w = QWidget()
        v = QVBoxLayout(w)
        txt = QLabel("生图内核由 diffusers 库驱动。新模型发布时通常需要较新的 diffusers 才认识它的管线；"
                     "如果加载新模型时提示“diffusers 不认识 XxxPipeline”，在这里升级即可。升级前会自动备份当前版本清单，"
                     "出问题可以一键回滚。升级期间内核会暂停。")
        txt.setWordWrap(True)
        txt.setObjectName("Info")
        v.addWidget(txt)
        self.ver_label = QLabel(self._ver_text())
        v.addWidget(self.ver_label)
        row = QHBoxLayout()
        b_chk = QPushButton("查最新版本")
        b_chk.clicked.connect(self._check_latest)
        self.btn_up = QPushButton("升级 diffusers / transformers / accelerate")
        self.btn_up.clicked.connect(self._upgrade)
        self.btn_rb = QPushButton("回滚到上次升级前")
        self.btn_rb.clicked.connect(self._rollback)
        row.addWidget(b_chk)
        row.addWidget(self.btn_up)
        row.addWidget(self.btn_rb)
        row.addStretch(1)
        v.addLayout(row)
        self.pip_log = QPlainTextEdit()
        self.pip_log.setReadOnly(True)
        v.addWidget(self.pip_log, 1)
        return w

    def _ver_text(self):
        v = self.versions
        if not v:
            return "当前版本：内核未启动（启动后显示）"
        return (f"当前版本：torch {v.get('torch', '?')} · diffusers {v.get('diffusers', '?')} · "
                f"transformers {v.get('transformers', '?')} · 显卡 {v.get('gpu', '?')}")

    def _check_latest(self):
        out = []
        for p in ("diffusers", "transformers", "accelerate"):
            try:
                out.append(f"{p} 最新 {requests.get(f'https://pypi.org/pypi/{p}/json', timeout=15).json()['info']['version']}")
            except Exception as e:  # noqa: BLE001
                out.append(f"{p} 查询失败：{e.__class__.__name__}")
        self.pip_log.appendPlainText("；".join(out))

    def _backup_path(self):
        return ROOT / "tools" / f"requirements.backup-{time.strftime('%Y%m%d-%H%M%S')}.txt"

    def _upgrade(self):
        if self.pip.running:
            return
        r = QMessageBox.question(self, "升级内核库",
                                 "将用 pip 把 diffusers、transformers、accelerate 升到最新版（需要联网，约 1~3 分钟）。\n"
                                 "升级前自动备份当前版本清单，出问题可回滚。继续？")
        if r != QMessageBox.Yes:
            return
        self.stop_worker.emit()
        bk = self._backup_path()
        frz = subprocess.run([runtime_python(), "-m", "pip", "freeze"], capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        bk.write_text(frz.stdout, encoding="utf-8")
        self.pip_log.appendPlainText(f"已备份版本清单：{bk}")
        self.pip.start([runtime_python(), "-m", "pip", "install", "-U", "--no-warn-script-location",
                        "diffusers", "transformers", "accelerate"])
        self.btn_up.setEnabled(False)
        self.btn_rb.setEnabled(False)

    def _rollback(self):
        if self.pip.running:
            return
        backups = sorted((ROOT / "tools").glob("requirements.backup-*.txt"))
        if not backups:
            QMessageBox.information(self, "没有备份", "还没有升级过，没有可回滚的备份。")
            return
        bk = backups[-1]
        pins = [ln.strip() for ln in bk.read_text(encoding="utf-8").splitlines()
                if ln.split("==")[0].lower() in ("diffusers", "transformers", "accelerate", "tokenizers",
                                                 "huggingface-hub", "safetensors")]
        r = QMessageBox.question(self, "回滚", f"按备份 {bk.name} 装回：\n" + "\n".join(pins) + "\n继续？")
        if r != QMessageBox.Yes:
            return
        self.stop_worker.emit()
        self.pip.start([runtime_python(), "-m", "pip", "install", "--no-warn-script-location", *pins])
        self.btn_up.setEnabled(False)
        self.btn_rb.setEnabled(False)

    def _pip_finished(self, code):
        self.pip_log.appendPlainText("完成。" if code == 0 else f"pip 失败（代码 {code}），可以点回滚。")
        self.btn_up.setEnabled(True)
        self.btn_rb.setEnabled(True)
        self.restart_worker.emit()

    def closeEvent(self, e):
        if self.dl.running:
            r = QMessageBox.question(self, "正在下载", "关闭窗口会暂停下载（以后可以断点续传）。确定关闭？")
            if r != QMessageBox.Yes:
                e.ignore()
                return
            self.dl.stop()
        super().closeEvent(e)
