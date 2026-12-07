"""主窗口。"""
from __future__ import annotations

import json
import os
import random
import shutil
import time
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout,
                               QLabel, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QSplitter, QToolButton, QVBoxLayout, QWidget)

from common import APP_NAME, ASSETS, VERSION, human_bytes, human_secs, save_config
from engine.presets import RATIOS, preset_for, size_for
from engine.registry import scan

from . import theme
from .model_manager import ModelManager
from .prompt_tools import PromptHelper
from .settings_dialog import SettingsDialog
from .sketch import SketchDialog
from .viewer3d import Capture3DDialog
from .widgets import (IMG_EXT, MODEL_EXT, TEXT_EXT, HistoryStrip, ImageView, RefItem, RefList, open_image,
                      pil_to_qimage, qimage_to_pil, store_image)
from .worker_client import WorkerClient

TEMPLATES = [
    ("白模上色成手办照片", "把图1的白模手办做成精致上色的成品手办照片：保持造型、比例和姿势完全不变，"
                    "皮肤和衣服按角色设定上色，PVC 涂装质感，柔和棚拍布光，浅灰纯色背景，产品摄影。"),
    ("角色三视图", "根据图1的角色画出正面、侧面、背面三视图，全身，比例一致，白色背景，干净线条，角色设定图风格。"),
    ("多张参考组合", "让图1的人物穿上图2的服装，摆出图3的姿势，保持图1人物的脸和发型不变。"),
    ("换背景", "保持图1的主体完全不变，把背景换成：……，光线和主体协调。"),
    ("按标注局部修改", "按图1中红色圈出的地方修改：……；其它地方保持完全不变。"),
    ("照片转插画", "把图1转成日系动画插画风格，保持构图和人物特征，线条干净，色彩明快。"),
    ("透明背景贴纸", "一个可爱的卡通贴纸：……，白色描边，干净的边缘。"),
    ("产品海报（带文字）", "一张产品海报：……，画面上方用醒目的字写着“……”，构图简洁，商业摄影质感。"),
]

STATE_COLOR = {"stopped": theme.TEXT3, "idle": theme.TEXT3, "starting": theme.WARN, "loading": theme.WARN,
               "ready": theme.GOOD, "busy": theme.ACCENT, "error": theme.BAD, "crashed": theme.BAD}
MODE_NAME = {"gpu": "全显卡", "hybrid": "混合", "offload": "轮换", "lowvram": "省显存"}


class PromptEdit(QPlainTextEdit):
    """提示词输入框：粘贴/拖入图片或文件时交给主窗口当参考素材。"""

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner

    def canInsertFromMimeData(self, md):
        return md.hasImage() or md.hasUrls() or super().canInsertFromMimeData(md)

    def insertFromMimeData(self, md):
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            self.owner.open_files([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
            return
        if md.hasImage() and not md.hasText():
            img = md.imageData()
            if isinstance(img, QImage):
                self.owner.add_qimage_ref(img)
            return
        super().insertFromMimeData(md)


def section(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Section")
    return lab


def hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("Hint")
    lab.setWordWrap(True)
    return lab


class MainWindow(QMainWindow):
    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle(f"{APP_NAME}  {VERSION}")
        self.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))
        self.setAcceptDrops(True)
        self.worker = WorkerClient(self)
        self.worker.state_changed.connect(self._on_state)
        self.worker.event.connect(self._on_event)
        self.helper = PromptHelper(lambda: self.cfg, self)
        self.helper.done.connect(self._helper_done)
        self.helper.failed.connect(self._helper_failed)
        self.models = []
        self.model_key = ""
        self.job = None
        self.job_started = 0.0
        self.last_activity = time.time()
        self.current_entry: dict | None = None
        self._loading_params = False

        self._build()
        self.refresh_models(select=cfg.get("active_model", ""))
        self._load_history()
        geo = cfg.get("window", {})
        if geo.get("w"):
            self.resize(geo["w"], geo["h"])
            if geo.get("max"):
                QTimer.singleShot(0, self.showMaximized)
        else:
            self.resize(1560, 940)
        self.idle_timer = QTimer(self)
        self.idle_timer.timeout.connect(self._idle_check)
        self.idle_timer.start(30_000)
        QTimer.singleShot(200, self._startup)

    # ================================================================== 界面
    def _build(self):
        root = QWidget()
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        rl.addWidget(self._header())
        split = QSplitter(Qt.Horizontal)
        split.setHandleWidth(6)
        split.addWidget(self._left())
        split.addWidget(self._center())
        split.addWidget(self._right())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([430, 900, 300])
        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(8, 8, 8, 8)
        bl.addWidget(split)
        rl.addWidget(body, 1)
        self.setCentralWidget(root)
        self.status = QLabel("")
        self.statusBar().addWidget(self.status, 1)
        self.vram_label = QLabel("")
        self.statusBar().addPermanentWidget(self.vram_label)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.generate_or_stop)
        QShortcut(QKeySequence("Ctrl+Enter"), self, activated=self.generate_or_stop)
        QShortcut(QKeySequence("Escape"), self, activated=self._cancel_if_busy)
        QShortcut(QKeySequence.Paste, self, activated=self.paste)

    def _header(self):
        w = QWidget()
        w.setObjectName("Header")
        w.setFixedHeight(54)
        h = QHBoxLayout(w)
        h.setContentsMargins(14, 6, 14, 6)
        logo = QLabel()
        logo.setPixmap(QPixmap(str(ASSETS / "icon_64.png")).scaled(30, 30, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        h.addWidget(logo)
        t = QLabel(APP_NAME)
        t.setObjectName("Title")
        h.addWidget(t)
        h.addSpacing(24)
        h.addWidget(QLabel("内核"))
        self.cmb_model = QComboBox()
        self.cmb_model.setMinimumWidth(260)
        self.cmb_model.currentIndexChanged.connect(self._model_combo_changed)
        h.addWidget(self.cmb_model)
        self.dot = QLabel("●")
        h.addWidget(self.dot)
        self.state_label = QLabel("")
        self.state_label.setObjectName("Info")
        h.addWidget(self.state_label, 1)
        for text, fn, tip in (("模型管理", self.open_model_manager, "下载、切换、删除生图模型；升级内核库"),
                              ("释放显存", self.release_vram, "关掉内核进程，显存和内存全部还给系统；下次生成自动重新加载"),
                              ("输出文件夹", self.open_outputs, "打开出图保存的位置"),
                              ("设置", self.open_settings, "")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            h.addWidget(b)
        return w

    def _panel(self):
        p = QWidget()
        p.setObjectName("Panel")
        return p

    def _left(self):
        panel = self._panel()
        panel.setMinimumWidth(380)
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(section("画面描述"))
        row.addStretch(1)
        btn_tpl = QPushButton("常用模板")
        btn_tpl.setObjectName("Chip")
        m = QMenu(btn_tpl)
        for title, text in TEMPLATES:
            m.addAction(title, lambda t=text: self._insert_template(t))
        btn_tpl.setMenu(m)
        row.addWidget(btn_tpl)
        v.addLayout(row)
        self.prompt = PromptEdit(self)
        self.prompt.setPlaceholderText("用文字描述想要的画面，中文英文都行。\n有参考素材时用“图1”“图2”指代，例如：\n"
                                       "把图1的白模做成上色手办，衣服用图2的配色。")
        self.prompt.setMinimumHeight(150)
        self.prompt.textChanged.connect(self._touch)
        v.addWidget(self.prompt, 2)
        row = QHBoxLayout()
        self.btn_expand = QPushButton("✨ 扩写润色")
        self.btn_expand.setToolTip("用本机 Ollama 把简短想法扩写成详细描述（可 Ctrl+Z 撤销）")
        self.btn_expand.clicked.connect(lambda: self._helper("expand"))
        self.btn_trans = QPushButton("译成英文")
        self.btn_trans.setToolTip("有的模型英文提示词效果更好（如 FLUX 系列）")
        self.btn_trans.clicked.connect(lambda: self._helper("translate"))
        self.btn_caption = QPushButton("看图写描述")
        self.btn_caption.setToolTip("让本机看图模型描述选中的参考图（没选就用图1），写进描述框")
        self.btn_caption.clicked.connect(lambda: self._helper("caption"))
        for b in (self.btn_expand, self.btn_trans, self.btn_caption):
            b.setObjectName("Chip")
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.chk_neg = QCheckBox("反向提示词（不想出现的东西）")
        self.chk_neg.toggled.connect(lambda on: (self.neg.setVisible(on), self._apply_caps()))
        v.addWidget(self.chk_neg)
        self.neg = QPlainTextEdit()
        self.neg.setPlaceholderText("例如：模糊，畸形的手，多余的手指，水印，文字")
        self.neg.setFixedHeight(64)
        self.neg.setVisible(False)
        v.addWidget(self.neg)
        self.neg_hint = hint("")
        v.addWidget(self.neg_hint)

        row = QHBoxLayout()
        self.ref_title = section("参考素材")
        row.addWidget(self.ref_title)
        row.addStretch(1)
        b_clear = QPushButton("清空")
        b_clear.setObjectName("Flat")
        b_clear.clicked.connect(lambda: self.refs.set_refs([]))
        row.addWidget(b_clear)
        v.addLayout(row)
        self.refs = RefList()
        self.refs.files_dropped.connect(self.open_files)
        self.refs.image_dropped.connect(self.add_qimage_ref)
        self.refs.edit_requested.connect(self.edit_ref)
        self.refs.view_requested.connect(self._view_ref)
        self.refs.changed.connect(self._refs_changed)
        v.addWidget(self.refs, 3)
        row = QHBoxLayout()
        for text, fn, tip in (("＋ 图片", self.add_images, "可多选；也能直接拖进来"),
                              ("＋ 3D 模型", self.add_model3d, "OBJ / STL / PLY / GLB / GLTF / OFF / 3MF：转到想要的角度截图当参考"),
                              ("＋ 草图", self.add_sketch, "在白纸上随手画（支持数位板压感）"),
                              ("粘贴", self.paste, "粘贴剪贴板里的图片/截图（Ctrl+V）")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
        v.addLayout(row)
        self.ref_hint = hint("图片、3D 文件、文本文件都可以直接拖进窗口；双击参考图可以在上面圈画标注要改的地方。")
        v.addWidget(self.ref_hint)
        return panel

    def _center(self):
        panel = self._panel()
        v = QVBoxLayout(panel)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        self.view = ImageView()
        self.view.set_placeholder(QPixmap(str(ASSETS / "icon_256.png")))
        self.view.context_requested.connect(self._view_menu)
        v.addWidget(self.view, 1)
        row = QHBoxLayout()
        self.result_btns = []
        for text, fn, tip in (("用作参考", self.result_as_ref, "把这张结果加进参考素材，继续改"),
                              ("复制", self.result_copy, "复制到剪贴板"),
                              ("另存为…", self.result_save_as, ""),
                              ("打开位置", self.result_open_dir, ""),
                              ("载入这张的设置", self.result_load_settings, "描述、参考素材、尺寸、步数、种子全部还原")):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            b.setEnabled(False)
            row.addWidget(b)
            self.result_btns.append(b)
        row.addStretch(1)
        self.result_info = QLabel("")
        self.result_info.setObjectName("Info")
        row.addWidget(self.result_info)
        v.addLayout(row)
        self.history = HistoryStrip()
        self.history.picked.connect(self.show_entry)
        self.history.menu_requested.connect(self._history_menu)
        v.addWidget(self.history)
        return panel

    def _right(self):
        panel = self._panel()
        panel.setFixedWidth(300)
        v = QVBoxLayout(panel)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        v.addWidget(section("画幅比例"))
        self.cmb_ratio = QComboBox()
        for r in RATIOS:
            self.cmb_ratio.addItem(r, r)
        self.cmb_ratio.addItem("跟随图1", "ref")
        self.cmb_ratio.currentIndexChanged.connect(self._update_size)
        v.addWidget(self.cmb_ratio)
        v.addWidget(section("清晰度"))
        self.cmb_base = QComboBox()
        self.cmb_base.currentIndexChanged.connect(self._update_size)
        v.addWidget(self.cmb_base)
        self.size_label = hint("")
        v.addWidget(self.size_label)
        v.addWidget(section("步数"))
        self.spin_steps = QSpinBox()
        self.spin_steps.setRange(1, 150)
        v.addWidget(self.spin_steps)
        self.steps_hint = hint("")
        v.addWidget(self.steps_hint)
        v.addWidget(section("引导强度（CFG）"))
        self.spin_guid = QDoubleSpinBox()
        self.spin_guid.setRange(0.0, 20.0)
        self.spin_guid.setSingleStep(0.5)
        self.spin_guid.setDecimals(1)
        v.addWidget(self.spin_guid)
        self.guid_hint = hint("")
        v.addWidget(self.guid_hint)
        v.addWidget(section("随机种子"))
        row = QHBoxLayout()
        self.spin_seed = QSpinBox()
        self.spin_seed.setRange(0, 2_147_483_646)
        row.addWidget(self.spin_seed, 1)
        self.chk_rand = QCheckBox("每次随机")
        self.chk_rand.setChecked(True)
        self.chk_rand.toggled.connect(lambda on: self.spin_seed.setEnabled(not on))
        self.spin_seed.setEnabled(False)
        row.addWidget(self.chk_rand)
        v.addLayout(row)
        v.addWidget(section("一次生成张数"))
        self.spin_count = QSpinBox()
        self.spin_count.setRange(1, 16)
        v.addWidget(self.spin_count)
        self.ref_res_title = section("参考图精度")
        v.addWidget(self.ref_res_title)
        self.cmb_refres = QComboBox()
        for k, n in ((0, "自动（张数多时自动降低）"), (640, "640"), (768, "768"), (1024, "1024"), (1280, "1280（更像，更慢）")):
            self.cmb_refres.addItem(n, k)
        v.addWidget(self.cmb_refres)
        self.chk_alpha = QCheckBox("透明背景（输出 PNG 带透明通道）")
        v.addWidget(self.chk_alpha)
        v.addStretch(1)
        self.prog_label = hint("")
        v.addWidget(self.prog_label)
        self.prog = QProgressBar()
        self.prog.setRange(0, 1000)
        self.prog.setValue(0)
        v.addWidget(self.prog)
        self.btn_gen = QPushButton("生成")
        self.btn_gen.setObjectName("Primary")
        self.btn_gen.setMinimumHeight(52)
        self.btn_gen.setToolTip("Ctrl+Enter")
        self.btn_gen.clicked.connect(self.generate_or_stop)
        v.addWidget(self.btn_gen)
        return panel

    # ================================================================== 模型 / 内核
    def refresh_models(self, select: str = ""):
        self.models = scan(self.cfg["models_dir"])
        self.cmb_model.blockSignals(True)
        self.cmb_model.clear()
        for m in self.models:
            tag = "" if m.ok else "（不完整）"
            lic = "" if m.commercial is not False else "  · 非商用"
            self.cmb_model.addItem(f"{m.label}{tag}{lic}", m.key)
        if not self.models:
            self.cmb_model.addItem("（模型库是空的，点「模型管理」下载）", "")
        want = select or self.model_key
        idx = self.cmb_model.findData(want) if want else -1
        if idx < 0:
            ok = [i for i, m in enumerate(self.models) if m.ok]
            pref = [i for i in ok if "Qwen-Image-2.1" in self.models[i].key]
            idx = (pref or ok or [0])[0]
        self.cmb_model.setCurrentIndex(idx)
        self.cmb_model.blockSignals(False)
        self._select_model(self.cmb_model.currentData() or "", load=False)

    def _model_info(self, key=None):
        key = key if key is not None else self.model_key
        return next((m for m in self.models if m.key == key), None)

    def _model_combo_changed(self, _i):
        key = self.cmb_model.currentData() or ""
        if key and key != self.model_key:
            if self.job:
                QMessageBox.information(self, "正在生成", "等这次生成结束（或点停止）再换内核。")
                self.cmb_model.blockSignals(True)
                self.cmb_model.setCurrentIndex(self.cmb_model.findData(self.model_key))
                self.cmb_model.blockSignals(False)
                return
            self._select_model(key, load=True)

    def _select_model(self, key: str, load: bool):
        self._save_params()
        self.model_key = key
        self.cfg["active_model"] = key
        info = self._model_info()
        self._apply_preset(info)
        if load and info and info.ok:
            self.load_model()

    def load_model(self):
        info = self._model_info()
        if not info or not info.ok:
            return
        if self.worker.running and self.worker.model_key:
            self.worker.restart()   # 换模型 = 重启内核，显存彻底清空
        opts = {"memory_mode": self.cfg.get("memory_mode", "auto"), "fp8": self.cfg.get("fp8", "auto")}
        self.worker.load(str(info.path), opts)

    def _startup(self):
        self.worker.start()
        info = self._model_info()
        if self.cfg.get("preload", True) and info and info.ok:
            self.load_model()
        if not self.models:
            QTimer.singleShot(400, self.open_model_manager)

    def release_vram(self):
        if self.job:
            QMessageBox.information(self, "正在生成", "先等生成结束或点停止。")
            return
        self.worker.stop()
        self.status.setText("已释放显存和内存。下次点生成会自动重新加载内核。")

    def _idle_check(self):
        mins = int(self.cfg.get("idle_unload_minutes", 15) or 0)
        if mins <= 0 or self.job or self.worker.state not in ("ready", "idle"):
            return
        if time.time() - self.last_activity > mins * 60 and self.worker.running:
            self.worker.stop()
            self.status.setText(f"空闲 {mins} 分钟，已自动释放显存。下次生成会重新加载内核。")

    def _touch(self):
        self.last_activity = time.time()

    # ---------------- 预设 → 参数面板
    def _apply_preset(self, info):
        self._loading_params = True
        pr = info.preset if info else preset_for("")
        caps = self.worker.caps if (info and self.worker.model_key == info.key) else {}
        base_def = int(pr.get("base", 1024))
        lo, hi = int(pr.get("min_base", 512)), int(pr.get("max_base", 2048))
        self.cmb_base.blockSignals(True)
        self.cmb_base.clear()
        for b in (512, 768, 1024, 1280, 1536, 1792, 2048):
            if lo <= b <= hi:
                tag = "（原生，最清晰）" if b == base_def else ("（快）" if b <= 1024 and b < base_def else "")
                self.cmb_base.addItem(f"{b}{tag}", b)
        self.cmb_base.blockSignals(False)
        saved = (self.cfg.get("params") or {}).get(info.key if info else "", {})
        self.cmb_base.setCurrentIndex(max(0, self.cmb_base.findData(saved.get("base", pr.get("default_base", base_def)))))
        self.cmb_ratio.setCurrentIndex(max(0, self.cmb_ratio.findData(saved.get("ratio", "1:1"))))
        self.spin_steps.setValue(int(saved.get("steps", pr.get("steps", 30))))
        self.spin_guid.setValue(float(saved.get("guidance", pr.get("guidance", 4.0) or 0.0)))
        self.spin_count.setValue(int(saved.get("count", 1)))
        self.cmb_refres.setCurrentIndex(max(0, self.cmb_refres.findData(saved.get("ref_res", 0))))
        self.chk_alpha.setChecked(bool(saved.get("alpha", False)))
        self._loading_params = False
        self._apply_caps()
        self._update_size()

    def _apply_caps(self):
        info = self._model_info()
        pr = info.preset if info else {}
        caps = self.worker.caps if (info and self.worker.model_key == info.key) else {}
        pipeline = info.pipeline if info else ""
        max_refs = caps.get("max_refs", pr.get("max_refs"))
        self._max_refs = max_refs
        rgba = caps.get("rgba", pr.get("rgba", False))
        self.chk_alpha.setVisible(bool(rgba))
        qwen21 = pipeline == "QwenImage21Pipeline"
        self.ref_res_title.setVisible(qwen21)
        self.cmb_refres.setVisible(qwen21)
        gfixed = caps.get("guidance_fixed", False) or (pipeline == "Flux2KleinPipeline" and pr.get("steps") == 4)
        self.spin_guid.setEnabled(not gfixed)
        if gfixed:
            self.guid_hint.setText("这个模型是蒸馏版，不用调引导强度。")
        elif qwen21:
            self.guid_hint.setText("1 = 不开 CFG（官方推荐，最快）。大于 1 时反向提示词才生效，速度约慢一倍。")
        else:
            self.guid_hint.setText(f"推荐 {pr.get('guidance', 4.0)}。越大越贴描述，太大颜色会过饱和。")
        self.steps_hint.setText(f"推荐 {pr.get('steps', 30)} 步。")
        neg_ok = caps.get("negative", pipeline not in ("Flux2KleinPipeline",))
        self.chk_neg.setVisible(bool(neg_ok))
        if not neg_ok:
            self.neg.setVisible(False)
        self.neg_hint.setVisible(bool(neg_ok) and qwen21 and self.chk_neg.isChecked())
        self.neg_hint.setText("Qwen-Image-2.1：引导强度要大于 1 反向提示词才生效。")
        self._refs_changed()

    def _update_size(self):
        info = self._model_info()
        pr = info.preset if info else preset_for("")
        ratio = self.cmb_ratio.currentData() or "1:1"
        if ratio == "ref":
            refs = self.refs.items()
            ratio = "1:1"
            if refs:
                img = QImage(refs[0].path)
                if not img.isNull():
                    ratio = f"{img.width()}:{img.height()}"
        base = self.cmb_base.currentData() or pr.get("base", 1024)
        w, h = size_for(pr, ratio, base)
        self._size = (w, h)
        mp = w * h / 1e6
        self.size_label.setText(f"输出 {w} × {h}（{mp:.1f} 百万像素）")

    def _save_params(self):
        if self._loading_params or not self.model_key:
            return
        params = self.cfg.setdefault("params", {})
        params[self.model_key] = {"base": self.cmb_base.currentData(), "ratio": self.cmb_ratio.currentData(),
                                  "steps": self.spin_steps.value(), "guidance": self.spin_guid.value(),
                                  "count": self.spin_count.value(), "ref_res": self.cmb_refres.currentData(),
                                  "alpha": self.chk_alpha.isChecked()}

    # ---------------- 内核状态
    def _on_state(self, st: str, msg: str):
        self.dot.setStyleSheet(f"color:{STATE_COLOR.get(st, theme.TEXT3)}; font-size:14pt;")
        info = self._model_info()
        name = info.label if info else ""
        if st == "ready":
            li = self.worker.loaded_info
            mode = MODE_NAME.get(li.get("mode", ""), li.get("mode", ""))
            if li.get("fp8"):
                mode += "+FP8"
            text = f"就绪 · {name} · {mode}模式 · 加载用了 {li.get('seconds', 0):.0f} 秒"
        elif st == "loading":
            text = f"正在加载 {name} …（大模型从固态盘读取约半分钟）"
        elif st == "starting":
            text = "正在启动内核…"
        elif st == "busy":
            text = f"生成中 · {name}"
        elif st == "idle":
            text = "内核已启动，模型未加载"
        elif st in ("error", "crashed"):
            text = msg
        else:
            text = "内核未运行（点生成时自动启动）"
        self.state_label.setText(text)
        self.state_label.setToolTip(msg)
        if st == "ready":
            self._apply_caps()
        if st in ("error", "crashed") and self.job:
            self._job_finished()
            if st == "crashed":
                tail = chr(10).join(list(self.worker.logs)[-20:])
                self._show_error(f"生图内核意外退出（{msg}）。常见原因是显存或内存不够，"
                                 "可以降低清晰度、减少参考图，或先关掉占显存的程序再试。", tail)
        self._update_gen_button()

    def _on_event(self, ev: dict):
        k = ev.get("ev")
        if k in ("hello", "loaded", "done", "stats"):
            if ev.get("vram_total"):
                used = ev["vram_total"] - ev.get("vram_free", 0)
                self.vram_label.setText(f"显存 {used / 2**30:.1f} / {ev['vram_total'] / 2**30:.1f} GB")
        if k == "progress" and self.job and ev.get("id") == self.job["id"]:
            i, n, step, total = ev["image"], ev["count"], ev["step"], max(1, ev["total"])
            frac = (i + step / total) / n
            self.prog.setValue(int(frac * 1000))
            el = time.time() - self.job_started
            eta = el / frac - el if frac > 0.02 else 0
            phase = "准备中（编码描述和参考图）" if step == 0 else f"第 {step}/{total} 步"
            txt = f"第 {i + 1}/{n} 张 · {phase}" + (f" · 剩余约 {human_secs(eta)}" if eta else "")
            self.prog_label.setText(txt)
            self.view.set_busy(txt)
        elif k == "image" and self.job and ev.get("id") == self.job["id"]:
            self._add_result(ev)
        elif k == "done" and self.job and ev.get("id") == self.job["id"]:
            n = len(ev.get("images", []))
            if ev.get("cancelled"):
                self.status.setText(f"已停止（完成了 {n} 张）")
            else:
                self.status.setText(f"完成 {n} 张，用时 {human_secs(ev.get('seconds', 0))}")
            self._job_finished()
        elif k == "error":
            jid = ev.get("id")
            if jid and (not self.job or jid != self.job["id"]):
                return  # 过期任务的错误（例如加载失败后排在后面的生成）不再重复弹窗
            if self.job:
                self._job_finished()
            self._show_error(ev.get("msg", "出错了"), ev.get("detail", ""))
        elif k == "fatal":
            self._show_error(ev.get("msg", "内核启动失败"), ev.get("detail", ""))
        elif k == "loaded":
            self.status.setText(f"已加载 {ev.get('label', '')}，显存已用 {ev.get('vram_alloc', 0) / 2**30:.1f} GB")
        elif k == "log":
            self.status.setText(ev.get("msg", "")[:200])

    def _show_error(self, msg, detail=""):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("出错了")
        box.setText(msg)
        if detail:
            box.setDetailedText(detail)
        box.show()

    # ================================================================== 生成
    def _update_gen_button(self):
        if self.job:
            self.btn_gen.setText("停止（Esc）")
            self.btn_gen.setObjectName("Danger")
        else:
            self.btn_gen.setText("生成  Ctrl+Enter")
            self.btn_gen.setObjectName("Primary")
        self.btn_gen.style().unpolish(self.btn_gen)
        self.btn_gen.style().polish(self.btn_gen)
        self.cmb_model.setEnabled(not self.job)

    def generate_or_stop(self):
        if self.job:
            self.worker.cancel()
            self.prog_label.setText("正在停止（等当前这一步算完）…")
        else:
            self.generate()

    def _cancel_if_busy(self):
        if self.job:
            self.generate_or_stop()

    def generate(self):
        self._touch()
        info = self._model_info()
        if not info:
            QMessageBox.information(self, "没有模型", "模型库里还没有模型，先到「模型管理」下载一个。")
            return
        if not info.ok:
            QMessageBox.information(self, "模型不完整", "这个模型还没下载完或文件缺失：\n" + "\n".join(info.problems[:6]))
            return
        prompt = self.prompt.toPlainText().strip()
        refs = self.refs.items()
        if not prompt and not refs:
            QMessageBox.information(self, "还没有描述", "写一句描述，或者放一张参考素材。")
            return
        mx = self._max_refs
        if refs and mx == 0:
            QMessageBox.information(self, "不支持参考图", f"当前内核「{info.label}」只能文生图。\n"
                                                    "换成 Qwen-Image-2.1 或 FLUX.2 klein 这类支持参考图的模型。")
            return
        if refs and mx and len(refs) > mx:
            QMessageBox.information(self, "参考图太多", f"当前内核最多 {mx} 张参考图，现在有 {len(refs)} 张。")
            return
        self._update_size()
        w, h = self._size
        if self.chk_alpha.isVisible() and self.chk_alpha.isChecked():
            prompt = ("This is an RGBA image with transparency. " + prompt +
                      " The image has alpha channel and the background is transparent.")
        seed = random.randint(0, 2_147_483_000) if self.chk_rand.isChecked() else self.spin_seed.value()
        if self.chk_rand.isChecked():
            self.spin_seed.setValue(seed)
        day = time.strftime("%Y-%m-%d")
        out_dir = Path(self.cfg["outputs_dir"]) / day
        jid = f"{int(time.time() * 1000)}"
        params = {"prompt": prompt, "negative": self.neg.toPlainText().strip() if self.chk_neg.isChecked() else "",
                  "width": w, "height": h, "steps": self.spin_steps.value(),
                  "guidance": self.spin_guid.value() if self.spin_guid.isEnabled() else None,
                  "seed": seed, "count": self.spin_count.value(),
                  "ref_resolution": self.cmb_refres.currentData() or None,
                  "alpha": self.chk_alpha.isVisible() and self.chk_alpha.isChecked()}
        self.job = {"id": jid, "params": params, "refs": [r.path for r in refs],
                    "ref_names": [f"图{i + 1}:{r.kind}" for i, r in enumerate(refs)],
                    "out_dir": str(out_dir), "basename": time.strftime("%H%M%S"),
                    "_ref_items": [r.to_json() for r in refs], "_ratio": self.cmb_ratio.currentData(),
                    "_base": self.cmb_base.currentData(), "_model": info.key, "_raw_prompt": self.prompt.toPlainText(),
                    "_alpha": self.chk_alpha.isVisible() and self.chk_alpha.isChecked()}
        job = {k: v for k, v in self.job.items() if not k.startswith("_")}
        if self.worker.model_key != info.key:
            if self.worker.state not in ("loading", "starting") or not self.worker.running:
                self.load_model()
        self.worker.generate(job)
        self.job_started = time.time()
        self.prog.setValue(0)
        self.prog_label.setText("排队中…" if self.worker.state != "ready" else "开始…")
        self.view.set_busy("准备中…")
        self._save_params()
        self._update_gen_button()

    def _job_finished(self):
        self.job = None
        self.view.set_busy("")
        self.prog.setValue(0)
        self.prog_label.setText("")
        self._update_gen_button()
        self._touch()

    def _add_result(self, ev: dict):
        j = self.job
        entry = {"path": ev["path"], "time": time.strftime("%Y-%m-%d %H:%M:%S"), "model": j["_model"],
                 "prompt": j["_raw_prompt"], "negative": j["params"]["negative"], "seed": ev["seed"],
                 "steps": j["params"]["steps"], "guidance": j["params"]["guidance"], "width": ev["width"],
                 "height": ev["height"], "ratio": j["_ratio"], "base": j["_base"], "seconds": round(ev["seconds"], 1),
                 "refs": j["_ref_items"], "alpha": j["_alpha"], "ref_res": j["params"]["ref_resolution"]}
        hist = Path(self.cfg["outputs_dir"]) / "history.jsonl"
        hist.parent.mkdir(parents=True, exist_ok=True)
        with open(hist, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.history.add_entry(entry, front=True, select=True)
        self.show_entry(entry)

    # ================================================================== 结果 / 历史
    def show_entry(self, entry: dict):
        self.current_entry = entry
        info = self._model_info(entry.get("model"))
        label = info.label if info else entry.get("model", "")
        ov = f"{entry.get('width')}×{entry.get('height')} · 种子 {entry.get('seed')} · {entry.get('seconds', '?')} 秒 · {label}"
        self.view.set_image(entry["path"], ov)
        for b in self.result_btns:
            b.setEnabled(os.path.exists(entry["path"]))
        self.result_info.setText(os.path.basename(entry["path"]))

    def _load_history(self):
        hist = Path(self.cfg["outputs_dir"]) / "history.jsonl"
        if not hist.exists():
            return
        lines = hist.read_text(encoding="utf-8", errors="replace").splitlines()[-300:]
        entries = []
        for ln in lines:
            try:
                e = json.loads(ln)
                if os.path.exists(e.get("path", "")):
                    entries.append(e)
            except Exception:
                pass
        for e in entries:
            self.history.add_entry(e, front=True)
        if entries:
            self.history.blockSignals(True)
            self.history.setCurrentRow(0)
            self.history.blockSignals(False)
            self.show_entry(entries[-1])

    def _history_menu(self, entry, pos):
        m = QMenu(self)
        a1 = m.addAction("载入这张的设置")
        a2 = m.addAction("用作参考")
        a3 = m.addAction("打开所在文件夹")
        a4 = m.addAction("从历史里移除（不删文件）")
        act = m.exec(pos)
        if act == a1:
            self.load_entry_settings(entry)
        elif act == a2:
            self.add_ref_path(entry["path"], kind="result")
        elif act == a3:
            self._reveal(entry["path"])
        elif act == a4:
            row = self.history.currentRow()
            for i in range(self.history.count()):
                if self.history.item(i).data(Qt.UserRole) is entry:
                    row = i
                    break
            self.history.takeItem(row)

    def _view_menu(self, pos):
        if not self.current_entry:
            return
        m = QMenu(self)
        m.addAction("用作参考", self.result_as_ref)
        m.addAction("复制", self.result_copy)
        m.addAction("另存为…", self.result_save_as)
        m.addAction("打开位置", self.result_open_dir)
        m.addAction("载入这张的设置", self.result_load_settings)
        m.exec(self.view.mapToGlobal(pos))

    def result_as_ref(self):
        if self.current_entry:
            self.add_ref_path(self.current_entry["path"], kind="result")

    def result_copy(self):
        if self.current_entry:
            QApplication.clipboard().setImage(QImage(self.current_entry["path"]))
            self.status.setText("已复制到剪贴板")

    def result_save_as(self):
        if not self.current_entry:
            return
        src = self.current_entry["path"]
        dst, _ = QFileDialog.getSaveFileName(self, "另存为", os.path.basename(src), "PNG 图片 (*.png);;JPG 图片 (*.jpg)")
        if dst:
            if dst.lower().endswith((".jpg", ".jpeg")):
                im = open_image(src)
                if im.mode == "RGBA":
                    from PIL import Image as PILImage
                    bg = PILImage.new("RGB", im.size, (255, 255, 255))
                    bg.paste(im, mask=im.getchannel("A"))
                    im = bg
                im.save(dst, quality=95)
            else:
                shutil.copy2(src, dst)
            self.status.setText(f"已保存：{dst}")

    def result_open_dir(self):
        if self.current_entry:
            self._reveal(self.current_entry["path"])

    def result_load_settings(self):
        if self.current_entry:
            self.load_entry_settings(self.current_entry)

    def load_entry_settings(self, e: dict):
        if e.get("model") and e["model"] != self.model_key and self._model_info(e["model"]):
            r = QMessageBox.question(self, "换内核？", f"这张是用「{e['model']}」生成的，要切换过去吗？")
            if r == QMessageBox.Yes:
                self.cmb_model.setCurrentIndex(self.cmb_model.findData(e["model"]))
        self.prompt.setPlainText(e.get("prompt", ""))
        neg = e.get("negative", "")
        self.chk_neg.setChecked(bool(neg))
        self.neg.setPlainText(neg)
        if e.get("ratio"):
            self.cmb_ratio.setCurrentIndex(max(0, self.cmb_ratio.findData(e["ratio"])))
        if e.get("base"):
            self.cmb_base.setCurrentIndex(max(0, self.cmb_base.findData(e["base"])))
        if e.get("steps"):
            self.spin_steps.setValue(int(e["steps"]))
        if e.get("guidance") is not None:
            self.spin_guid.setValue(float(e["guidance"]))
        self.chk_rand.setChecked(False)
        self.spin_seed.setValue(int(e.get("seed", 0)))
        self.chk_alpha.setChecked(bool(e.get("alpha")))
        refs = [RefItem.from_json(r) for r in e.get("refs", []) if os.path.exists(r.get("path", ""))]
        self.refs.set_refs(refs)
        self.status.setText("已载入这张图的全部设置（种子已固定，想换新花样就勾“每次随机”）")

    def _reveal(self, path):
        import subprocess
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])

    # ================================================================== 参考素材
    def _ref_dir(self) -> Path:
        return Path(self.cfg["outputs_dir"]) / "refs"

    def _refs_changed(self):
        n = len(self.refs.items())
        mx = getattr(self, "_max_refs", None)
        if mx == 0:
            self.ref_title.setText("参考素材（当前内核不支持，只能文生图）")
            self.ref_title.setStyleSheet(f"color:{theme.WARN};" if n else "")
        else:
            self.ref_title.setText(f"参考素材  {n}/{mx}" if mx else f"参考素材  {n}")
            self.ref_title.setStyleSheet(f"color:{theme.BAD};" if (mx and n > mx) else "")
        if self.cmb_ratio.currentData() == "ref":
            self._update_size()

    def _aspect(self) -> float:
        self._update_size()
        w, h = self._size
        return w / h

    def add_images(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择参考图片", "",
                                                "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.gif *.psd *.tga)")
        if files:
            self.open_files(files)

    def add_ref_path(self, path: str, kind: str = "image"):
        try:
            im = open_image(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "打不开", f"{path}\n{e}")
            return
        stored = store_image(im, self._ref_dir())
        self.refs.add_ref(RefItem(stored, kind, path))

    def add_qimage_ref(self, img: QImage, kind="image"):
        im = qimage_to_pil(img)
        stored = store_image(im, self._ref_dir())
        self.refs.add_ref(RefItem(stored, kind, ""))

    def paste(self):
        md = QApplication.clipboard().mimeData()
        if md.hasUrls() and any(u.isLocalFile() for u in md.urls()):
            self.open_files([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
        elif md.hasImage():
            img = QApplication.clipboard().image()
            if not img.isNull():
                self.add_qimage_ref(img)
                self.status.setText("已从剪贴板加入参考图")
        elif md.hasText() and self.prompt.hasFocus() is False:
            self.prompt.insertPlainText(md.text())

    def add_model3d(self):
        f, _ = QFileDialog.getOpenFileName(self, "选择 3D 模型", "", "3D 模型 (*.obj *.stl *.ply *.glb *.gltf *.off *.3mf)")
        if f:
            self.open_3d(f)

    def open_3d(self, path: str, state: dict | None = None, replace_row: int | None = None):
        dlg = Capture3DDialog(path, self._aspect(), state, self)
        if dlg.exec() and dlg.results:
            for i, (im, label) in enumerate(dlg.results):
                stored = store_image(im, self._ref_dir(), max_side=4096)
                ref = RefItem(stored, "3d", path, {"view": dlg.view_state, "style": label})
                if replace_row is not None and i == 0:
                    self.refs.replace_ref(replace_row, ref)
                else:
                    self.refs.add_ref(ref)

    def add_sketch(self):
        w, h = self._size if hasattr(self, "_size") else (1024, 1024)
        s = 1024 / max(w, h)
        dlg = SketchDialog(None, QSize(int(w * s), int(h * s)), "草图", self)
        if dlg.exec():
            stored = store_image(qimage_to_pil(dlg.result_image()), self._ref_dir())
            self.refs.add_ref(RefItem(stored, "sketch", ""))

    def edit_ref(self, row: int):
        refs = self.refs.items()
        if not 0 <= row < len(refs):
            return
        ref = refs[row]
        if ref.kind == "3d" and ref.source and os.path.exists(ref.source):
            self.open_3d(ref.source, (ref.extra or {}).get("view"), replace_row=row)
            return
        base = QImage(ref.path)
        dlg = SketchDialog(base, None, f"在图{row + 1}上标注", self)
        if dlg.exec():
            stored = store_image(qimage_to_pil(dlg.result_image()), self._ref_dir())
            self.refs.replace_ref(row, RefItem(stored, "annotate", ref.source or ref.path))

    def _view_ref(self, row):
        refs = self.refs.items()
        if 0 <= row < len(refs):
            self.current_entry = None
            self.view.set_image(refs[row].path, f"参考 图{row + 1}")
            for b in self.result_btns:
                b.setEnabled(False)

    def open_files(self, files):
        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in IMG_EXT:
                self.add_ref_path(f)
            elif ext in MODEL_EXT:
                self.open_3d(f)
            elif ext in TEXT_EXT:
                try:
                    self.prompt.setPlainText(Path(f).read_text(encoding="utf-8", errors="replace")[:8000])
                except Exception:
                    pass
            elif ext == ".svg":
                from PySide6.QtSvg import QSvgRenderer
                r = QSvgRenderer(f)
                sz = r.defaultSize()
                s = 1024 / max(1, max(sz.width(), sz.height()))
                img = QImage(int(sz.width() * s), int(sz.height() * s), QImage.Format_ARGB32_Premultiplied)
                img.fill(Qt.transparent)
                p = QPainter(img)
                r.render(p)
                p.end()
                self.add_qimage_ref(img)
            elif os.path.isdir(f):
                continue
            else:
                self.status.setText(f"不认识的文件类型：{os.path.basename(f)}")
        self._touch()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasUrls():
            self.open_files([u.toLocalFile() for u in md.urls() if u.isLocalFile()])
        elif md.hasImage():
            self.add_qimage_ref(md.imageData())

    # ================================================================== 描述辅助
    def _helper(self, kind):
        text = self.prompt.toPlainText().strip()
        img = None
        if kind == "caption":
            refs = self.refs.items()
            sel = self.refs.selectedItems()
            if sel:
                img = sel[0].data(Qt.UserRole).path
            elif refs:
                img = refs[0].path
            if not img:
                QMessageBox.information(self, "没有图", "先放一张参考图（会描述选中的那张，没选就描述图1）。")
                return
        elif not text:
            QMessageBox.information(self, "没有内容", "先在描述框里写点东西。")
            return
        for b in (self.btn_expand, self.btn_trans, self.btn_caption):
            b.setEnabled(False)
        self.status.setText({"expand": "正在扩写…", "translate": "正在翻译…", "caption": "正在看图写描述…"}[kind] +
                            "（本机 Ollama，第一次加载模型要等十几秒）")
        self.helper.run(kind, text, img)

    def _helper_done(self, kind, text):
        for b in (self.btn_expand, self.btn_trans, self.btn_caption):
            b.setEnabled(True)
        cur = self.prompt.textCursor()
        if kind == "caption" and self.prompt.toPlainText().strip():
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n" + text)
        else:
            cur.select(cur.SelectionType.Document)
            cur.insertText(text)
        self.status.setText("完成（不满意可以 Ctrl+Z 撤销）")

    def _helper_failed(self, kind, msg):
        for b in (self.btn_expand, self.btn_trans, self.btn_caption):
            b.setEnabled(True)
        self.status.setText("描述辅助失败：" + msg)
        QMessageBox.warning(self, "描述辅助失败", msg)

    def _insert_template(self, text):
        if self.prompt.toPlainText().strip():
            self.prompt.textCursor().insertText(text)
        else:
            self.prompt.setPlainText(text)
        self.prompt.setFocus()

    # ================================================================== 其它
    def open_outputs(self):
        d = Path(self.cfg["outputs_dir"])
        d.mkdir(parents=True, exist_ok=True)
        os.startfile(str(d))

    def open_model_manager(self):
        dlg = ModelManager(self.cfg, self.model_key, self.worker.hello, self)
        dlg.use_model.connect(lambda key: (self.refresh_models(select=key), self._select_model(key, load=True)))
        dlg.models_changed.connect(lambda: self.refresh_models(select=self.model_key))
        dlg.stop_worker.connect(self.worker.stop)
        dlg.restart_worker.connect(lambda: (self.worker.start(), self.load_model()))
        dlg.exec()
        self.refresh_models(select=self.model_key)

    def open_settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            old = (self.cfg.get("models_dir"), self.cfg.get("memory_mode"), self.cfg.get("fp8"))
            self.cfg.update(dlg.values())
            save_config(self.cfg)
            if old[0] != self.cfg["models_dir"]:
                self.refresh_models()
            if old[1:] != (self.cfg.get("memory_mode"), self.cfg.get("fp8")) and self.worker.model_key:
                r = QMessageBox.question(self, "重新加载？", "显存模式改了，现在重新加载内核让它生效？")
                if r == QMessageBox.Yes:
                    self.worker.restart()
                    self.load_model()

    def closeEvent(self, e):
        if self.job:
            r = QMessageBox.question(self, "正在生成", "还在生成，确定退出？")
            if r != QMessageBox.Yes:
                e.ignore()
                return
        self._save_params()
        self.cfg["window"] = {"w": self.normalGeometry().width(), "h": self.normalGeometry().height(),
                              "max": self.isMaximized()}
        try:
            save_config(self.cfg)
        except Exception:
            pass
        self.worker.stop(wait=3)
        super().closeEvent(e)
