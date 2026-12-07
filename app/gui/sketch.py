"""草图 / 标注画板：白纸上画草图，或者在参考图上圈画要改的地方。支持数位板压感。"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (QAction, QColor, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QPolygonF,
                           QShortcut)
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDialog, QHBoxLayout, QLabel, QPushButton, QSlider,
                               QToolButton, QVBoxLayout, QWidget)

from . import theme
from .widgets import checker_brush

TOOLS = [("brush", "画笔", "B"), ("eraser", "橡皮", "E"), ("line", "直线", "L"), ("rect", "方框", "R"),
         ("ellipse", "圈", "O"), ("arrow", "箭头", "A")]
SWATCHES = ["#000000", "#ffffff", "#ff3b30", "#ff9500", "#ffcc00", "#34c759", "#0a84ff", "#af52de", "#8e5a3c"]


class SketchCanvas(QWidget):
    changed = Signal()

    def __init__(self, base: QImage, parent=None):
        super().__init__(parent)
        self.base = base.convertToFormat(QImage.Format_ARGB32_Premultiplied)
        self.layer = QImage(self.base.size(), QImage.Format_ARGB32_Premultiplied)
        self.layer.fill(Qt.transparent)
        self.tool = "brush"
        self.color = QColor("#ff3b30")
        self.width_px = max(4, self.base.width() // 160)
        self.undo: list[QImage] = []
        self.redo: list[QImage] = []
        self._start: QPointF | None = None
        self._last: QPointF | None = None
        self._preview: QPointF | None = None
        self._pressure = 1.0
        self._checker = checker_brush(10)
        self.setMouseTracking(True)
        self.setMinimumSize(480, 420)
        self.setCursor(Qt.CrossCursor)

    # 坐标变换：画布按比例适应控件
    def _geom(self):
        W, H = self.width(), self.height()
        s = min(W / self.base.width(), H / self.base.height())
        w, h = self.base.width() * s, self.base.height() * s
        return s, QRectF((W - w) / 2, (H - h) / 2, w, h)

    def _to_img(self, p: QPointF) -> QPointF:
        s, r = self._geom()
        return QPointF((p.x() - r.x()) / s, (p.y() - r.y()) / s)

    def _push_undo(self):
        self.undo.append(self.layer.copy())
        if len(self.undo) > 40:
            self.undo.pop(0)
        self.redo.clear()

    def do_undo(self):
        if self.undo:
            self.redo.append(self.layer.copy())
            self.layer = self.undo.pop()
            self.update()
            self.changed.emit()

    def do_redo(self):
        if self.redo:
            self.undo.append(self.layer.copy())
            self.layer = self.redo.pop()
            self.update()
            self.changed.emit()

    def clear(self):
        self._push_undo()
        self.layer.fill(Qt.transparent)
        self.update()
        self.changed.emit()

    def result(self) -> QImage:
        out = self.base.copy()
        p = QPainter(out)
        p.drawImage(0, 0, self.layer)
        p.end()
        return out

    def _pen(self, pressure=1.0):
        w = max(1.0, self.width_px * (0.25 + 0.75 * pressure))
        pen = QPen(self.color, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        return pen

    def _draw_shape(self, p: QPainter, a: QPointF, b: QPointF):
        p.setPen(self._pen())
        p.setBrush(Qt.NoBrush)
        if self.tool == "line":
            p.drawLine(a, b)
        elif self.tool == "rect":
            p.drawRect(QRectF(a, b).normalized())
        elif self.tool == "ellipse":
            p.drawEllipse(QRectF(a, b).normalized())
        elif self.tool == "arrow":
            p.drawLine(a, b)
            v = b - a
            ln = (v.x() ** 2 + v.y() ** 2) ** 0.5
            if ln > 1:
                ux, uy = v.x() / ln, v.y() / ln
                hl = max(self.width_px * 4, ln * 0.12)
                left = QPointF(b.x() - ux * hl - uy * hl * 0.5, b.y() - uy * hl + ux * hl * 0.5)
                right = QPointF(b.x() - ux * hl + uy * hl * 0.5, b.y() - uy * hl - ux * hl * 0.5)
                p.setBrush(self.color)
                p.drawPolygon(QPolygonF([b, left, right]))

    def _stroke_to(self, pt: QPointF, pressure: float):
        p = QPainter(self.layer)
        p.setRenderHint(QPainter.Antialiasing)
        if self.tool == "eraser":
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.setPen(QPen(Qt.transparent, self.width_px * 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        else:
            p.setPen(self._pen(pressure))
        if self._last is not None:
            p.drawLine(self._last, pt)
        else:
            p.drawPoint(pt)
        p.end()
        self._last = pt
        self.update()

    # 鼠标 / 数位板
    def _begin(self, pos, pressure=1.0):
        self._push_undo()
        pt = self._to_img(pos)
        self._start = pt
        self._last = None
        if self.tool in ("brush", "eraser"):
            self._stroke_to(pt, pressure)

    def _move(self, pos, pressure=1.0):
        pt = self._to_img(pos)
        if self._start is None:
            return
        if self.tool in ("brush", "eraser"):
            self._stroke_to(pt, pressure)
        else:
            self._preview = pt
            self.update()

    def _end(self, pos):
        if self._start is None:
            return
        pt = self._to_img(pos)
        if self.tool not in ("brush", "eraser"):
            p = QPainter(self.layer)
            p.setRenderHint(QPainter.Antialiasing)
            self._draw_shape(p, self._start, pt)
            p.end()
        self._start = self._last = self._preview = None
        self.update()
        self.changed.emit()

    def tabletEvent(self, e):
        t = e.type()
        pr = max(0.05, e.pressure())
        if t == e.Type.TabletPress:
            self._begin(e.position(), pr)
        elif t == e.Type.TabletMove:
            self._move(e.position(), pr)
        elif t == e.Type.TabletRelease:
            self._end(e.position())
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._begin(e.position())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self._move(e.position())

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._end(e.position())

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor(theme.BG))
        s, r = self._geom()
        p.fillRect(r, self._checker)
        p.drawImage(r, self.base)
        p.drawImage(r, self.layer)
        if self._start is not None and self._preview is not None:
            p.save()
            p.translate(r.x(), r.y())
            p.scale(s, s)
            p.setRenderHint(QPainter.Antialiasing)
            self._draw_shape(p, self._start, self._preview)
            p.restore()
        p.setPen(QColor(theme.BORDER))
        p.drawRect(r)
        p.end()


class SketchDialog(QDialog):
    def __init__(self, base: QImage | None = None, size: QSize | None = None, title="草图", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(1100, 820)
        if base is None or base.isNull():
            size = size or QSize(1024, 1024)
            base = QImage(size, QImage.Format_ARGB32_Premultiplied)
            base.fill(QColor("white"))
        self.canvas = SketchCanvas(base, self)

        bar = QHBoxLayout()
        self.tool_group = QButtonGroup(self)
        for key, name, sc in TOOLS:
            b = QPushButton(f"{name} {sc}")
            b.setObjectName("Chip")
            b.setCheckable(True)
            b.setChecked(key == "brush")
            b.clicked.connect(lambda _=False, k=key: setattr(self.canvas, "tool", k))
            QShortcut(QKeySequence(sc), self, activated=b.click)
            self.tool_group.addButton(b)
            bar.addWidget(b)
        bar.addSpacing(10)
        self.swatch_btns = []
        for c in SWATCHES:
            sb = QToolButton()
            sb.setFixedSize(22, 22)
            sb.setStyleSheet(f"QToolButton{{background:{c}; border:2px solid #444; border-radius:11px;}}"
                             f"QToolButton:hover{{border-color:{theme.ACCENT};}}")
            sb.clicked.connect(lambda _=False, col=c: self._set_color(QColor(col)))
            bar.addWidget(sb)
        more = QPushButton("其它颜色")
        more.setObjectName("Chip")
        more.clicked.connect(self._pick)
        bar.addWidget(more)
        self.cur = QLabel()
        self.cur.setFixedSize(26, 26)
        bar.addWidget(self.cur)
        bar.addSpacing(10)
        bar.addWidget(QLabel("粗细"))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(1, 120)
        self.slider.setValue(self.canvas.width_px)
        self.slider.setFixedWidth(140)
        self.slider.valueChanged.connect(lambda v: setattr(self.canvas, "width_px", v))
        bar.addWidget(self.slider)
        bar.addStretch(1)
        for name, fn, sc in (("撤销", self.canvas.do_undo, "Ctrl+Z"), ("重做", self.canvas.do_redo, "Ctrl+Y"),
                             ("清空", self.canvas.clear, None)):
            b = QPushButton(name)
            b.setObjectName("Chip")
            b.clicked.connect(fn)
            if sc:
                QShortcut(QKeySequence(sc), self, activated=fn)
            bar.addWidget(b)

        bottom = QHBoxLayout()
        hint = QLabel("提示：在参考图上用红色圈出要改的地方，再在描述里写“把图中红圈处改成……，其它保持不变”。数位板有压感。")
        hint.setObjectName("Hint")
        bottom.addWidget(hint, 1)
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("完成，加入参考图")
        ok.setObjectName("Primary")
        ok.clicked.connect(self.accept)
        bottom.addWidget(cancel)
        bottom.addWidget(ok)

        lay = QVBoxLayout(self)
        lay.addLayout(bar)
        lay.addWidget(self.canvas, 1)
        lay.addLayout(bottom)
        self._set_color(self.canvas.color)

    def _set_color(self, c: QColor):
        self.canvas.color = c
        self.cur.setStyleSheet(f"background:{c.name()}; border:2px solid {theme.ACCENT}; border-radius:6px;")

    def _pick(self):
        c = QColorDialog.getColor(self.canvas.color, self, "画笔颜色")
        if c.isValid():
            self._set_color(c)

    def result_image(self) -> QImage:
        return self.canvas.result()
