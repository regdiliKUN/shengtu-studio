"""通用控件：结果看图区、参考素材列表、历史缩略图条、图片转换工具。"""
from __future__ import annotations

import hashlib
import io
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image
from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap)
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem, QMenu, QWidget

from . import theme

KIND_LABEL = {"image": "", "3d": "3D", "sketch": "草图", "annotate": "标注", "result": "成品"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif", ".jfif", ".psd", ".tga"}
MODEL_EXT = {".obj", ".stl", ".ply", ".glb", ".gltf", ".off", ".3mf"}
TEXT_EXT = {".txt", ".md"}


# ---------------------------------------------------------------------- 图片转换
def pil_to_qimage(im: Image.Image) -> QImage:
    if im.mode not in ("RGB", "RGBA"):
        im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
    if im.mode == "RGB":
        data = im.tobytes("raw", "RGB")
        qi = QImage(data, im.width, im.height, im.width * 3, QImage.Format_RGB888)
    else:
        data = im.tobytes("raw", "RGBA")
        qi = QImage(data, im.width, im.height, im.width * 4, QImage.Format_RGBA8888)
    return qi.copy()


def qimage_to_pil(qi: QImage) -> Image.Image:
    qi = qi.convertToFormat(QImage.Format_RGBA8888)
    w, h = qi.width(), qi.height()
    ptr = qi.constBits()
    data = bytes(ptr)[: qi.bytesPerLine() * h]
    im = Image.frombuffer("RGBA", (w, h), data, "raw", "RGBA", qi.bytesPerLine(), 1).copy()
    if im.getchannel("A").getextrema()[0] >= 255:
        im = im.convert("RGB")
    return im


def open_image(path: str) -> Image.Image:
    im = Image.open(path)
    try:
        im.seek(0)
    except Exception:
        pass
    im.load()
    if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
        im = im.convert("RGBA")
        if im.getchannel("A").getextrema()[0] >= 255:
            im = im.convert("RGB")
    elif im.mode != "RGB":
        im = im.convert("RGB")
    return im


def store_image(im: Image.Image, folder: Path, max_side: int = 2048) -> str:
    """把参考图存成 PNG（按内容去重），返回路径。"""
    if max(im.size) > max_side:
        s = max_side / max(im.size)
        im = im.resize((max(1, round(im.width * s)), max(1, round(im.height * s))), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "PNG", compress_level=3)
    data = buf.getvalue()
    h = hashlib.sha1(data).hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{h}.png"
    if not path.exists():
        path.write_bytes(data)
    return str(path)


def checker_brush(size=12) -> QBrush:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(QColor("#3a3a46"))
    p = QPainter(pm)
    p.fillRect(0, 0, size, size, QColor("#2c2c36"))
    p.fillRect(size, size, size, size, QColor("#2c2c36"))
    p.end()
    return QBrush(pm)


# ---------------------------------------------------------------------- 参考素材
@dataclass
class RefItem:
    path: str
    kind: str = "image"              # image / 3d / sketch / annotate / result
    source: str = ""                 # 原始文件（图片、3D 模型、底图）
    extra: dict = field(default_factory=dict)

    def to_json(self):
        return {"path": self.path, "kind": self.kind, "source": self.source, "extra": self.extra}

    @staticmethod
    def from_json(d):
        return RefItem(d.get("path", ""), d.get("kind", "image"), d.get("source", ""), d.get("extra") or {})


def badge_thumb(path: str, index: int, kind: str, size: int = 92) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size, size), 9, 9)
    p.setClipPath(clip)
    p.fillRect(0, 0, size, size, checker_brush(6))
    img = QImage(path)
    if not img.isNull():
        sc = img.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage((size - sc.width()) // 2, (size - sc.height()) // 2, sc)
    p.setClipping(False)
    p.setPen(QPen(QColor(theme.BORDER), 1))
    p.setBrush(Qt.NoBrush)
    p.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 9, 9)
    # 编号徽标
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.ACCENT))
    p.drawRoundedRect(QRectF(4, 4, 34, 20), 10, 10)
    f = QFont("Microsoft YaHei UI", 8)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("white"))
    p.drawText(QRectF(4, 4, 34, 20), Qt.AlignCenter, f"图{index}")
    lab = KIND_LABEL.get(kind, "")
    if lab:
        w = 14 + 12 * len(lab)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(QRectF(4, size - 22, w, 18), 9, 9)
        p.setPen(QColor("#ffd27a"))
        p.drawText(QRectF(4, size - 22, w, 18), Qt.AlignCenter, lab)
    p.end()
    return pm


class RefList(QListWidget):
    files_dropped = Signal(list)
    image_dropped = Signal(QImage)
    edit_requested = Signal(int)
    view_requested = Signal(int)
    changed = Signal()

    THUMB = 92

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ListMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(True)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(self.THUMB, self.THUMB))
        self.setSpacing(4)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.InternalMove)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setAcceptDrops(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.itemDoubleClicked.connect(lambda it: self.edit_requested.emit(self.row(it)))
        self.model().rowsMoved.connect(lambda *a: self._after_change())
        self.setMinimumHeight(self.THUMB + 16)
        self.setToolTip("双击：编辑（标注 / 重新取景）\n拖动：调整顺序（图1、图2 的编号跟着变）\n右键：更多操作")

    def items(self) -> list[RefItem]:
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]

    def add_ref(self, ref: RefItem):
        it = QListWidgetItem()
        it.setData(Qt.UserRole, ref)
        it.setSizeHint(QSize(self.THUMB + 6, self.THUMB + 6))
        self.addItem(it)
        self._after_change()

    def replace_ref(self, row: int, ref: RefItem):
        it = self.item(row)
        if it:
            it.setData(Qt.UserRole, ref)
            self._after_change()

    def remove_rows(self, rows):
        for r in sorted(set(rows), reverse=True):
            self.takeItem(r)
        self._after_change()

    def set_refs(self, refs: list[RefItem]):
        self.clear()
        for r in refs:
            it = QListWidgetItem()
            it.setData(Qt.UserRole, r)
            it.setSizeHint(QSize(self.THUMB + 6, self.THUMB + 6))
            self.addItem(it)
        self._after_change()

    def _after_change(self):
        for i in range(self.count()):
            it = self.item(i)
            ref: RefItem = it.data(Qt.UserRole)
            it.setIcon(QIcon(badge_thumb(ref.path, i + 1, ref.kind, self.THUMB)))
            src = ref.source or ref.path
            it.setToolTip(f"图{i + 1}  {KIND_LABEL.get(ref.kind) or '图片'}\n{src}")
        self.changed.emit()
        self.updateGeometry()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.remove_rows([self.row(i) for i in self.selectedItems()])
            return
        super().keyPressEvent(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.count() == 0:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            r = QRectF(self.viewport().rect()).adjusted(2, 2, -2, -2)
            pen = QPen(QColor(theme.BORDER), 1.5, Qt.DashLine)
            p.setPen(pen)
            p.drawRoundedRect(r, 10, 10)
            p.setPen(QColor(theme.TEXT3))
            p.setFont(QFont("Microsoft YaHei UI", 10))
            p.drawText(r, Qt.AlignCenter, "把图片、3D 模型拖到这里\n或用下面的按钮添加 · Ctrl+V 粘贴截图\n\n"
                                          "没有参考素材 = 纯文字生图")
            p.end()

    def _menu(self, pos):
        it = self.itemAt(pos)
        if not it:
            return
        row = self.row(it)
        m = QMenu(self)
        ref: RefItem = it.data(Qt.UserRole)
        a_edit = m.addAction("重新取景（3D）" if ref.kind == "3d" else "编辑 / 画标注")
        a_view = m.addAction("查看大图")
        a_open = m.addAction("打开所在文件夹")
        m.addSeparator()
        a_del = m.addAction("移除")
        act = m.exec(self.viewport().mapToGlobal(pos))
        if act == a_edit:
            self.edit_requested.emit(row)
        elif act == a_view:
            self.view_requested.emit(row)
        elif act == a_open:
            p = ref.source if ref.source and os.path.exists(ref.source) else ref.path
            os.startfile(os.path.dirname(p)) if os.path.isdir(os.path.dirname(p)) else None
        elif act == a_del:
            self.remove_rows([row])

    # 外部拖入：文件 / 网页图片
    def dragEnterEvent(self, e):
        md = e.mimeData()
        if e.source() is not self and (md.hasUrls() or md.hasImage()):
            e.acceptProposedAction()
            return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        md = e.mimeData()
        if e.source() is not self and (md.hasUrls() or md.hasImage()):
            e.acceptProposedAction()
            return
        super().dragMoveEvent(e)

    def dropEvent(self, e):
        md = e.mimeData()
        if e.source() is not self:
            if md.hasUrls():
                files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
                if files:
                    self.files_dropped.emit(files)
                    e.acceptProposedAction()
                    return
            if md.hasImage():
                img = md.imageData()
                if isinstance(img, QImage) and not img.isNull():
                    self.image_dropped.emit(img)
                    e.acceptProposedAction()
                    return
        super().dropEvent(e)
        self._after_change()


# ---------------------------------------------------------------------- 结果看图区
class ImageView(QWidget):
    """自适应显示 / 滚轮缩放 / 拖动平移 / 双击 1:1 ↔ 适应窗口；透明图显示棋盘格。"""
    context_requested = Signal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.img: QImage | None = None
        self.path = ""
        self.fit = True
        self.scale = 1.0
        self.offset = QPointF(0, 0)
        self._drag = None
        self.overlay = ""
        self.busy_text = ""
        self.placeholder = QPixmap()
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_requested.emit)
        self._checker = checker_brush(10)

    def set_placeholder(self, pm: QPixmap):
        self.placeholder = pm
        self.update()

    def set_image(self, path_or_img, overlay: str = ""):
        if isinstance(path_or_img, QImage):
            self.img, self.path = path_or_img, ""
        else:
            img = QImage(str(path_or_img))
            self.img, self.path = (None if img.isNull() else img), str(path_or_img)
        self.overlay = overlay
        self.fit = True
        self.update()

    def clear(self):
        self.img, self.path, self.overlay = None, "", ""
        self.update()

    def set_busy(self, text: str):
        self.busy_text = text
        self.update()

    def _fit_scale(self):
        if not self.img:
            return 1.0
        return min(self.width() / self.img.width(), self.height() / self.img.height(), 1e9)

    def _rect(self) -> QRectF:
        s = self._fit_scale() if self.fit else self.scale
        w, h = self.img.width() * s, self.img.height() * s
        if self.fit:
            return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)
        return QRectF(self.width() / 2 - w / 2 + self.offset.x(), self.height() / 2 - h / 2 + self.offset.y(), w, h)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(theme.BG))
        if self.img is None:
            if not self.placeholder.isNull():
                pm = self.placeholder
                p.setOpacity(0.18)
                p.drawPixmap(int((self.width() - pm.width()) / 2), int(self.height() / 2 - pm.height() + 10), pm)
                p.setOpacity(1.0)
            p.setPen(QColor(theme.TEXT3))
            p.setFont(QFont("Microsoft YaHei UI", 11))
            p.drawText(QRectF(0, self.height() / 2 + 24, self.width(), 60), Qt.AlignHCenter | Qt.AlignTop,
                       "生成的图片会显示在这里\n写好描述、放好参考素材后点「生成」（Ctrl+Enter）")
        else:
            r = self._rect()
            if self.img.hasAlphaChannel():
                p.fillRect(r, self._checker)
            p.drawImage(r, self.img)
            if self.overlay:
                p.setFont(QFont("Microsoft YaHei UI", 9))
                fm = p.fontMetrics()
                tw = fm.horizontalAdvance(self.overlay) + 20
                box = QRectF(12, self.height() - 36, tw, 26)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, 150))
                p.drawRoundedRect(box, 13, 13)
                p.setPen(QColor("#e0dcef"))
                p.drawText(box, Qt.AlignCenter, self.overlay)
        if self.busy_text:
            p.setFont(QFont("Microsoft YaHei UI", 10))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(self.busy_text) + 32
            box = QRectF((self.width() - tw) / 2, 14, tw, 32)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(20, 16, 36, 215))
            p.drawRoundedRect(box, 16, 16)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, self.busy_text)
        p.end()

    def wheelEvent(self, e):
        if not self.img:
            return
        if self.fit:
            self.scale = self._fit_scale()
            self.offset = QPointF(0, 0)
            self.fit = False
        old = self.scale
        f = 1.15 if e.angleDelta().y() > 0 else 1 / 1.15
        self.scale = max(0.05, min(16.0, self.scale * f))
        # 以鼠标为中心缩放
        c = QPointF(self.width() / 2, self.height() / 2) + self.offset
        m = e.position()
        self.offset += (m - c) * (1 - self.scale / old)
        self.update()

    def mousePressEvent(self, e):
        if e.button() in (Qt.LeftButton, Qt.MiddleButton) and self.img:
            self._drag = (e.position(), QPointF(self.offset))
            if self.fit:
                self.scale = self._fit_scale()
                self.offset = QPointF(0, 0)
                self.fit = False
                self._drag = (e.position(), QPointF(0, 0))

    def mouseMoveEvent(self, e):
        if self._drag:
            start, off = self._drag
            self.offset = off + (e.position() - start)
            self.update()

    def mouseReleaseEvent(self, _e):
        self._drag = None

    def mouseDoubleClickEvent(self, _e):
        if not self.img:
            return
        if self.fit:
            self.fit, self.scale, self.offset = False, 1.0, QPointF(0, 0)
        else:
            self.fit = True
        self.update()


# ---------------------------------------------------------------------- 历史缩略图条
class HistoryStrip(QListWidget):
    picked = Signal(dict)
    menu_requested = Signal(dict, QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setViewMode(QListView.ListMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(False)
        self.setIconSize(QSize(84, 84))
        self.setFixedHeight(104)
        self.setSpacing(3)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.currentItemChanged.connect(lambda cur, _prev: cur and self.picked.emit(cur.data(Qt.UserRole)))

    def add_entry(self, entry: dict, front: bool = True, select: bool = False):
        it = QListWidgetItem()
        it.setData(Qt.UserRole, entry)
        img = QImage(entry["path"])
        if not img.isNull():
            pm = QPixmap.fromImage(img.scaled(84, 84, Qt.KeepAspectRatio, Qt.SmoothTransformation))
            it.setIcon(QIcon(pm))
        it.setSizeHint(QSize(90, 90))
        tip = (entry.get("prompt") or "（无描述）")[:200]
        it.setToolTip(f"{tip}\n{entry.get('model', '')} · 种子 {entry.get('seed', '')} · {entry.get('width', '')}×{entry.get('height', '')}")
        if front:
            self.insertItem(0, it)
        else:
            self.addItem(it)
        if select:
            self.blockSignals(True)
            self.setCurrentItem(it)
            self.blockSignals(False)
        return it

    def _menu(self, pos):
        it = self.itemAt(pos)
        if it:
            self.menu_requested.emit(it.data(Qt.UserRole), self.viewport().mapToGlobal(pos))

    def wheelEvent(self, e):
        # 竖向滚轮横向滚动
        bar = self.horizontalScrollBar()
        bar.setValue(bar.value() - e.angleDelta().y())
