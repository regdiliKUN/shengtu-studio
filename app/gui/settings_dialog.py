"""设置。"""
from __future__ import annotations

import os

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from common import LOG_DIR

from .prompt_tools import list_models

MEM_MODES = [("auto", "自动（按空闲显存选，推荐）"), ("gpu", "全部放显卡（最快，最吃显存）"),
             ("hybrid", "主模型常驻显卡，文本编码器流式（大模型推荐）"),
             ("offload", "组件轮流上显卡（省显存）"), ("lowvram", "全部流式卸载（最省显存，最慢）")]
FP8 = [("auto", "自动（显存不够时才用）"), ("off", "关闭（画质优先）"), ("on", "开启（主模型显存减半）")]


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("设置")
        self.resize(720, 560)
        self.cfg = dict(cfg)
        form = QFormLayout()
        form.setSpacing(10)

        self.ed_models = self._path_row(cfg["models_dir"])
        form.addRow("模型库位置", self.ed_models[0])
        self.ed_out = self._path_row(cfg["outputs_dir"])
        form.addRow("出图保存位置", self.ed_out[0])

        self.cmb_mem = QComboBox()
        for k, n in MEM_MODES:
            self.cmb_mem.addItem(n, k)
        self.cmb_mem.setCurrentIndex(max(0, self.cmb_mem.findData(cfg.get("memory_mode", "auto"))))
        form.addRow("显存模式", self.cmb_mem)
        self.cmb_fp8 = QComboBox()
        for k, n in FP8:
            self.cmb_fp8.addItem(n, k)
        self.cmb_fp8.setCurrentIndex(max(0, self.cmb_fp8.findData(cfg.get("fp8", "auto"))))
        form.addRow("FP8 存储", self.cmb_fp8)
        self.chk_preload = QCheckBox("打开软件时就加载当前内核（第一次生成更快）")
        self.chk_preload.setChecked(bool(cfg.get("preload", True)))
        form.addRow("", self.chk_preload)
        self.spin_idle = QSpinBox()
        self.spin_idle.setRange(0, 600)
        self.spin_idle.setSuffix(" 分钟")
        self.spin_idle.setSpecialValueText("从不")
        self.spin_idle.setValue(int(cfg.get("idle_unload_minutes", 15)))
        form.addRow("空闲多久自动释放显存", self.spin_idle)

        self.cmb_src = QComboBox()
        for k, n in (("auto", "自动（HF → 镜像 → 魔搭）"), ("huggingface", "HuggingFace"),
                     ("hf-mirror", "hf-mirror 镜像"), ("modelscope", "魔搭 ModelScope")):
            self.cmb_src.addItem(n, k)
        self.cmb_src.setCurrentIndex(max(0, self.cmb_src.findData(cfg.get("download_source", "auto"))))
        form.addRow("下载来源", self.cmb_src)
        self.ed_token = QLineEdit(cfg.get("hf_token", ""))
        self.ed_token.setEchoMode(QLineEdit.Password)
        self.ed_token.setPlaceholderText("下载需授权的模型（如 FLUX.2-klein-9B）才需要；只存在本机 config.json")
        form.addRow("HF Token", self.ed_token)

        self.ed_ollama = QLineEdit(cfg.get("ollama_url", "http://127.0.0.1:11434"))
        form.addRow("Ollama 地址", self.ed_ollama)
        models = list_models(self.ed_ollama.text()) or []
        self.cmb_text = self._combo(models, cfg.get("ollama_text_model", "qwen3:8b"))
        form.addRow("扩写/翻译用模型", self.cmb_text)
        self.cmb_vis = self._combo(models, cfg.get("ollama_vision_model", "qwen2.5vl:7b"))
        form.addRow("看图写描述用模型", self.cmb_vis)
        if not models:
            form.addRow("", self._hint("没连上 Ollama：描述辅助功能（扩写、翻译、看图写描述）会不可用，生图不受影响。"))

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self._hint("显存模式改了之后，点「释放显存」或重新加载内核才生效。模型库可以放任意盘，"
                                 "但放固态盘加载快得多。"))
        lay.addStretch(1)
        row = QHBoxLayout()
        b_logs = QPushButton("打开日志文件夹")
        b_logs.clicked.connect(lambda: (LOG_DIR.mkdir(exist_ok=True), os.startfile(str(LOG_DIR))))
        row.addWidget(b_logs)
        row.addStretch(1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("保存")
        ok.setObjectName("Primary")
        ok.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay.addLayout(row)

    def _hint(self, t):
        lab = QLabel(t)
        lab.setWordWrap(True)
        lab.setObjectName("Hint")
        return lab

    def _combo(self, items, cur):
        c = QComboBox()
        c.setEditable(True)
        for it in items:
            c.addItem(it)
        if cur and c.findText(cur) < 0:
            c.addItem(cur)
        c.setCurrentText(cur)
        return c

    def _path_row(self, value):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        ed = QLineEdit(value)
        b = QPushButton("选择…")
        b.clicked.connect(lambda: self._pick_dir(ed))
        h.addWidget(ed, 1)
        h.addWidget(b)
        return w, ed

    def _pick_dir(self, ed):
        d = QFileDialog.getExistingDirectory(self, "选择文件夹", ed.text())
        if d:
            ed.setText(os.path.normpath(d))

    def values(self) -> dict:
        return {
            "models_dir": self.ed_models[1].text().strip(),
            "outputs_dir": self.ed_out[1].text().strip(),
            "memory_mode": self.cmb_mem.currentData(),
            "fp8": self.cmb_fp8.currentData(),
            "preload": self.chk_preload.isChecked(),
            "idle_unload_minutes": self.spin_idle.value(),
            "download_source": self.cmb_src.currentData(),
            "hf_token": self.ed_token.text().strip(),
            "ollama_url": self.ed_ollama.text().strip(),
            "ollama_text_model": self.cmb_text.currentText().strip(),
            "ollama_vision_model": self.cmb_vis.currentText().strip(),
        }
