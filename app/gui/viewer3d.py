"""3D 模型取景：读 OBJ/STL/PLY/GLB/GLTF/OFF/3MF，转着看，截一张粘土图 / 法线图 / 深度图 / 线稿当参考图。

操作：左键或右键拖动 = 旋转；中键 / Alt+拖动 = 平移；滚轮或 Ctrl+右键拖动 = 缩放；双击 = 复位。
"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import time

import numpy as np
from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QSurfaceFormat
from PySide6.QtOpenGL import QOpenGLFramebufferObject, QOpenGLFramebufferObjectFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget)

from . import theme

MODES = [("clay", "粘土（白模）"), ("normal", "法线图"), ("depth", "深度图"), ("lineart", "线稿")]
MODE_ID = {"clay": 0, "normal": 1, "depth": 2, "lineart": 1}

VS = """
#version 330 core
layout(location=0) in vec3 aPos;
layout(location=1) in vec3 aNrm;
uniform mat4 uMVP;
uniform mat4 uMV;
uniform mat3 uNM;
out vec3 vPos;
out vec3 vNrm;
void main(){
    vec4 pv = uMV * vec4(aPos, 1.0);
    vPos = pv.xyz;
    vNrm = uNM * aNrm;
    gl_Position = uMVP * vec4(aPos, 1.0);
}
"""

FS = """
#version 330 core
in vec3 vPos;
in vec3 vNrm;
uniform int uMode;
uniform int uFlat;
uniform vec3 uColor;
uniform float uNear;
uniform float uFar;
out vec4 frag;
void main(){
    vec3 n = (uFlat == 1) ? normalize(cross(dFdx(vPos), dFdy(vPos))) : normalize(vNrm);
    vec3 v = normalize(-vPos);
    if (dot(n, v) < 0.0) n = -n;
    if (uMode == 1) { frag = vec4(n * 0.5 + 0.5, 1.0); return; }
    if (uMode == 2) {
        float d = clamp((-vPos.z - uNear) / max(uFar - uNear, 1e-6), 0.0, 1.0);
        frag = vec4(vec3(1.0 - d), 1.0); return;
    }
    vec3 L1 = normalize(vec3(-0.45, 0.65, 0.62));
    vec3 L2 = normalize(vec3(0.75, 0.15, 0.35));
    float d1 = max(dot(n, L1), 0.0);
    float d2 = max(dot(n, L2), 0.0);
    float hemi = 0.5 + 0.5 * n.y;
    float rim = pow(1.0 - max(dot(n, v), 0.0), 3.0);
    vec3 h = normalize(L1 + v);
    float spec = pow(max(dot(n, h), 0.0), 48.0);
    vec3 c = uColor * (0.30 * hemi + 0.60 * d1 + 0.20 * d2) + vec3(0.16) * rim + vec3(0.10) * spec;
    frag = vec4(pow(c, vec3(0.95)), 1.0);
}
"""


# ---------------------------------------------------------------------- 网格读取
class Mesh:
    def __init__(self, pos, nrm, idx, path, stats):
        self.pos, self.nrm, self.idx, self.path, self.stats = pos, nrm, idx, path, stats
        lo, hi = pos.min(0), pos.max(0)
        self.center = (lo + hi) / 2
        self.radius = float(np.linalg.norm(pos - self.center, axis=1).max()) or 1.0
        self.extent = hi - lo


def vertex_normals(pos: np.ndarray, faces: np.ndarray) -> np.ndarray:
    """面积加权的顶点法线（bincount 实现，几百万面也只要一两秒）。"""
    v0, v1, v2 = pos[faces[:, 0]], pos[faces[:, 1]], pos[faces[:, 2]]
    fn = np.cross(v1 - v0, v2 - v0).astype(np.float64)
    n = len(pos)
    vn = np.zeros((n, 3), np.float64)
    for k in range(3):
        idx = faces[:, k]
        for c in range(3):
            vn[:, c] += np.bincount(idx, weights=fn[:, c], minlength=n)
    ln = np.linalg.norm(vn, axis=1, keepdims=True)
    ln[ln == 0] = 1
    return (vn / ln).astype(np.float32)


def load_mesh(path: str) -> Mesh:
    import trimesh
    m = trimesh.load(path, force="mesh", process=False, skip_materials=True)
    if isinstance(m, trimesh.Scene):
        m = m.dump(concatenate=True)
    if m is None or len(m.faces) == 0:
        raise ValueError("文件里没有三角面")
    m.merge_vertices()  # STL 是一堆独立三角形：合并重合顶点才有平滑法线
    pos = np.ascontiguousarray(m.vertices, dtype=np.float32)
    faces = np.ascontiguousarray(m.faces, dtype=np.int64)
    nrm = vertex_normals(pos, faces)
    idx = np.ascontiguousarray(faces.astype(np.uint32).reshape(-1))
    stats = {"faces": int(len(faces)), "verts": int(len(pos))}
    return Mesh(pos, nrm, idx, path, stats)


# ---------------------------------------------------------------------- 矩阵
def perspective(fovy_deg, aspect, near, far):
    f = 1.0 / math.tan(math.radians(fovy_deg) / 2)
    m = np.zeros((4, 4), np.float32)
    m[0, 0] = f / aspect
    m[1, 1] = f
    m[2, 2] = (far + near) / (near - far)
    m[2, 3] = 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def ortho(half_h, aspect, near, far):
    m = np.eye(4, dtype=np.float32)
    m[0, 0] = 1 / (half_h * aspect)
    m[1, 1] = 1 / half_h
    m[2, 2] = -2 / (far - near)
    m[2, 3] = -(far + near) / (far - near)
    return m


def rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0, 0], [0, c, -s, 0], [0, s, c, 0], [0, 0, 0, 1]], np.float32)


def rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s, 0], [0, 1, 0, 0], [-s, 0, c, 0], [0, 0, 0, 1]], np.float32)


def translate(x, y, z):
    m = np.eye(4, dtype=np.float32)
    m[:3, 3] = (x, y, z)
    return m


# ---------------------------------------------------------------------- GL 视口
class MeshView(QOpenGLWidget):
    loaded = Signal(object)
    failed = Signal(str)
    uploaded = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        fmt = QSurfaceFormat()
        fmt.setVersion(3, 3)
        fmt.setProfile(QSurfaceFormat.CoreProfile)
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        self.setFormat(fmt)
        self.mesh: Mesh | None = None
        self._pending: Mesh | None = None
        self.prog = None
        self.vao = None
        self.count = 0
        self.gl_ok = False
        self.gl_error = ""
        # 相机 / 风格
        self.yaw, self.pitch, self.dist_k = 0.0, 0.0, 1.0
        self.pan = np.zeros(2, np.float32)
        self.up = "y"
        self.orthographic = False
        self.mode = "clay"
        self.flat = False
        self.color = QColor(214, 206, 196)
        self.bg = "white"
        self.frame_aspect = 1.0
        self._last = None
        self._loading = False
        self.up_auto = True  # 没有指定朝向时按模型形状自动判断
        self.setMinimumSize(480, 420)
        self.setFocusPolicy(Qt.StrongFocus)
        self.loaded.connect(self._on_loaded)

    # 状态保存/恢复（重新取景用）
    def state(self) -> dict:
        return {"yaw": self.yaw, "pitch": self.pitch, "dist_k": self.dist_k, "pan": self.pan.tolist(),
                "up": self.up, "ortho": self.orthographic, "mode": self.mode, "flat": self.flat,
                "color": self.color.name(), "bg": self.bg}

    def set_state(self, st: dict):
        self.yaw = float(st.get("yaw", 0))
        self.pitch = float(st.get("pitch", 0))
        self.dist_k = float(st.get("dist_k", 1))
        self.pan = np.array(st.get("pan", [0, 0]), np.float32)
        self.up = st.get("up", "y")
        self.up_auto = False
        self.orthographic = bool(st.get("ortho", False))
        self.mode = st.get("mode", "clay")
        self.flat = bool(st.get("flat", False))
        self.color = QColor(st.get("color", "#d6cec4"))
        self.bg = st.get("bg", "white")
        self.update()

    def load_async(self, path: str):
        self._loading = True
        self.update()

        def run():
            try:
                m = load_mesh(path)
                self.loaded.emit(m)
            except Exception as e:  # noqa: BLE001
                self.failed.emit(f"{type(e).__name__}: {e}")

        threading.Thread(target=run, daemon=True).start()

    def _on_loaded(self, mesh: Mesh):
        self._pending = mesh
        self._loading = False
        if self.up_auto:
            # 手办/胸像一般最高的方向是“上”：Z 明显最长就当 Z 朝上（Meshy、切片软件导出的 STL 常见）
            ex = mesh.extent
            self.up = "z" if ex[2] > 1.15 * max(ex[0], ex[1]) else "y"
        if self.gl_ok:
            # 直接上传，不等重绘（窗口被挡住/最小化时 paintGL 可能迟迟不调用）
            self.makeCurrent()
            try:
                self._upload(mesh)
                self._pending = None
            finally:
                self.doneCurrent()
            self.uploaded.emit()
        self.update()

    # ---------------- GL
    def initializeGL(self):
        try:
            from OpenGL import GL as gl
            self.gl = gl
            vs = gl.glCreateShader(gl.GL_VERTEX_SHADER)
            gl.glShaderSource(vs, VS)
            gl.glCompileShader(vs)
            if not gl.glGetShaderiv(vs, gl.GL_COMPILE_STATUS):
                raise RuntimeError(gl.glGetShaderInfoLog(vs))
            fs = gl.glCreateShader(gl.GL_FRAGMENT_SHADER)
            gl.glShaderSource(fs, FS)
            gl.glCompileShader(fs)
            if not gl.glGetShaderiv(fs, gl.GL_COMPILE_STATUS):
                raise RuntimeError(gl.glGetShaderInfoLog(fs))
            p = gl.glCreateProgram()
            gl.glAttachShader(p, vs)
            gl.glAttachShader(p, fs)
            gl.glLinkProgram(p)
            if not gl.glGetProgramiv(p, gl.GL_LINK_STATUS):
                raise RuntimeError(gl.glGetProgramInfoLog(p))
            self.prog = p
            self.loc = {n: gl.glGetUniformLocation(p, n) for n in
                        ("uMVP", "uMV", "uNM", "uMode", "uFlat", "uColor", "uNear", "uFar")}
            self.vao = gl.glGenVertexArrays(1)
            self.vbo = gl.glGenBuffers(3)
            self.gl_ok = True
        except Exception as e:  # noqa: BLE001
            self.gl_ok = False
            self.gl_error = str(e)

    def _upload(self, mesh: Mesh):
        gl = self.gl
        gl.glBindVertexArray(self.vao)
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self.vbo[0])
        gl.glBufferData(gl.GL_ARRAY_BUFFER, mesh.pos.nbytes, mesh.pos, gl.GL_STATIC_DRAW)
        gl.glEnableVertexAttribArray(0)
        gl.glVertexAttribPointer(0, 3, gl.GL_FLOAT, gl.GL_FALSE, 12, ctypes.c_void_p(0))
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self.vbo[1])
        gl.glBufferData(gl.GL_ARRAY_BUFFER, mesh.nrm.nbytes, mesh.nrm, gl.GL_STATIC_DRAW)
        gl.glEnableVertexAttribArray(1)
        gl.glVertexAttribPointer(1, 3, gl.GL_FLOAT, gl.GL_FALSE, 12, ctypes.c_void_p(0))
        gl.glBindBuffer(gl.GL_ELEMENT_ARRAY_BUFFER, self.vbo[2])
        gl.glBufferData(gl.GL_ELEMENT_ARRAY_BUFFER, mesh.idx.nbytes, mesh.idx, gl.GL_STATIC_DRAW)
        gl.glBindVertexArray(0)
        self.count = int(mesh.idx.size)
        self.mesh = mesh

    def _matrices(self, aspect):
        m = self.mesh
        model = translate(*(-m.center))
        if self.up == "z":
            model = rot_x(-math.pi / 2) @ model
        r = m.radius
        fov = 30.0
        dist = r / math.sin(math.radians(fov / 2)) * 1.02 * self.dist_k
        view = translate(self.pan[0] * r, self.pan[1] * r, -dist) @ rot_x(math.radians(self.pitch)) @ rot_y(math.radians(self.yaw))
        near = max(dist - r * 1.6, dist * 0.01)
        far = dist + r * 1.6
        if self.orthographic:
            proj = ortho(r * 1.02 * self.dist_k, aspect, near, far)
        else:
            proj = perspective(fov, aspect, near, far)
        mv = view @ model
        nm = np.linalg.inv(mv[:3, :3]).T.astype(np.float32)
        return proj @ mv, mv, nm, dist - r, dist + r

    def _draw(self, w, h, mode_override=None, bg_override=None):
        gl = self.gl
        bg = bg_override or self.bg
        mode = mode_override or self.mode
        if mode in ("normal", "lineart"):
            cc = (0.5, 0.5, 1.0, 0.0) if bg == "transparent" else (0.5, 0.5, 1.0, 1.0)
        elif mode == "depth":
            cc = (0, 0, 0, 0) if bg == "transparent" else (0, 0, 0, 1)
        else:
            cc = {"white": (1, 1, 1, 1), "gray": (0.55, 0.55, 0.57, 1), "black": (0, 0, 0, 1),
                  "transparent": (0, 0, 0, 0)}.get(bg, (1, 1, 1, 1))
        gl.glViewport(0, 0, w, h)
        gl.glClearColor(*cc)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
        if not self.mesh:
            return
        gl.glEnable(gl.GL_DEPTH_TEST)
        gl.glDisable(gl.GL_CULL_FACE)
        gl.glDisable(gl.GL_BLEND)
        mvp, mv, nm, near, far = self._matrices(w / max(h, 1))
        gl.glUseProgram(self.prog)
        gl.glUniformMatrix4fv(self.loc["uMVP"], 1, gl.GL_TRUE, mvp)
        gl.glUniformMatrix4fv(self.loc["uMV"], 1, gl.GL_TRUE, mv)
        gl.glUniformMatrix3fv(self.loc["uNM"], 1, gl.GL_TRUE, nm)
        gl.glUniform1i(self.loc["uMode"], MODE_ID[mode])
        gl.glUniform1i(self.loc["uFlat"], 1 if self.flat else 0)
        c = self.color
        gl.glUniform3f(self.loc["uColor"], c.redF(), c.greenF(), c.blueF())
        gl.glUniform1f(self.loc["uNear"], near)
        gl.glUniform1f(self.loc["uFar"], far)
        gl.glBindVertexArray(self.vao)
        gl.glDrawElements(gl.GL_TRIANGLES, self.count, gl.GL_UNSIGNED_INT, None)
        gl.glBindVertexArray(0)
        gl.glUseProgram(0)

    def paintGL(self):
        p = QPainter(self)
        p.beginNativePainting()
        if self.gl_ok:
            if self._pending is not None:
                self._upload(self._pending)
                self._pending = None
                QTimer.singleShot(0, self.uploaded.emit)
            dpr = self.devicePixelRatioF()
            self._draw(int(self.width() * dpr), int(self.height() * dpr))
        p.endNativePainting()
        # 取景框：框外压暗
        W, H = self.width(), self.height()
        fa = self.frame_aspect
        if W / H > fa:
            fw, fh = H * fa, H
        else:
            fw, fh = W, W / fa
        fx, fy = (W - fw) / 2, (H - fh) / 2
        shade = QColor(10, 10, 16, 140)
        p.fillRect(QRectF(0, 0, W, fy), shade)
        p.fillRect(QRectF(0, fy + fh, W, H - fy - fh), shade)
        p.fillRect(QRectF(0, fy, fx, fh), shade)
        p.fillRect(QRectF(fx + fw, fy, W - fx - fw, fh), shade)
        p.setPen(QColor(theme.ACCENT))
        p.drawRect(QRectF(fx, fy, fw, fh))
        p.setFont(QFont("Microsoft YaHei UI", 10))
        if not self.gl_ok:
            p.setPen(QColor(theme.BAD))
            p.drawText(self.rect(), Qt.AlignCenter, "OpenGL 初始化失败：\n" + self.gl_error[:300])
        elif self._loading:
            p.setPen(QColor(theme.TEXT))
            p.drawText(self.rect(), Qt.AlignCenter, "正在读取模型…（几百万面的大模型要几秒到十几秒）")
        elif not self.mesh:
            p.setPen(QColor(theme.TEXT3))
            p.drawText(self.rect(), Qt.AlignCenter, "没有模型")
        p.end()

    # ---------------- 截图
    def capture(self, long_side: int, mode: str | None = None, bg: str | None = None) -> QImage:
        fa = self.frame_aspect
        if fa >= 1:
            w, h = long_side, max(16, int(round(long_side / fa)))
        else:
            w, h = max(16, int(round(long_side * fa))), long_side
        self.makeCurrent()
        fmt = QOpenGLFramebufferObjectFormat()
        fmt.setAttachment(QOpenGLFramebufferObject.CombinedDepthStencil)
        fmt.setSamples(8)
        fbo = QOpenGLFramebufferObject(w, h, fmt)
        fbo.bind()
        # 取景框内的画面 = 以框比例渲染
        self._draw(w, h, mode, bg)
        self.gl.glFinish()
        img = fbo.toImage()
        fbo.release()
        del fbo
        self.doneCurrent()
        return img

    # ---------------- 交互
    def mousePressEvent(self, e):
        self._last = (e.position(), e.buttons(), e.modifiers())

    def mouseMoveEvent(self, e):
        if not self._last:
            return
        pos0, _b, _m = self._last
        d = e.position() - pos0
        self._last = (e.position(), e.buttons(), e.modifiers())
        btn, mods = e.buttons(), e.modifiers()
        if (btn & Qt.MiddleButton) or (mods & Qt.AltModifier):
            s = 2.0 / max(self.height(), 1) * self.dist_k
            self.pan += np.array([d.x() * s, -d.y() * s], np.float32)
        elif (btn & Qt.RightButton) and (mods & Qt.ControlModifier):
            self.dist_k = float(np.clip(self.dist_k * (1 - d.y() * 0.005), 0.08, 8))
        else:
            self.yaw += d.x() * 0.4
            self.pitch = float(np.clip(self.pitch + d.y() * 0.4, -89.9, 89.9))
        self.update()

    def mouseReleaseEvent(self, _e):
        self._last = None

    def wheelEvent(self, e):
        self.dist_k = float(np.clip(self.dist_k * (0.9 if e.angleDelta().y() > 0 else 1 / 0.9), 0.08, 8))
        self.update()

    def mouseDoubleClickEvent(self, _e):
        self.dist_k, self.pan = 1.0, np.zeros(2, np.float32)
        self.update()


def lineart_from(normal_img: Image.Image, depth_img: Image.Image, scale: int = 1) -> Image.Image:
    """用法线 + 深度的突变找轮廓线和结构线，白底黑线。"""
    n = np.asarray(normal_img.convert("RGBA"), np.float32)
    alpha = n[..., 3] > 0
    nv = n[..., :3] / 255.0 * 2 - 1
    d = np.asarray(depth_img.convert("L"), np.float32) / 255.0
    edge = np.zeros(d.shape, bool)
    for dy, dx in ((0, 1), (1, 0), (1, 1), (1, -1)):
        d2 = np.roll(np.roll(d, dy, 0), dx, 1)
        n2 = np.roll(np.roll(nv, dy, 0), dx, 1)
        a2 = np.roll(np.roll(alpha, dy, 0), dx, 1)
        edge |= alpha != a2
        both = alpha & a2
        edge |= both & (np.abs(d - d2) > 0.035)
        edge |= both & ((nv * n2).sum(-1) < 0.80)
    if scale > 1:
        k = scale
        pad = np.pad(edge, k)
        acc = np.zeros_like(edge)
        for yy in range(-k + 1, k):
            for xx in range(-k + 1, k):
                if yy * yy + xx * xx < k * k:
                    acc |= pad[k + yy: k + yy + edge.shape[0], k + xx: k + xx + edge.shape[1]]
        edge = acc
    out = np.where(edge, 0, 255).astype(np.uint8)
    im = Image.fromarray(out, "L").convert("RGB")
    if scale > 1:
        im = im.resize((im.width // scale, im.height // scale), Image.LANCZOS)
    return im


# ---------------------------------------------------------------------- 对话框
class Capture3DDialog(QDialog):
    """返回 self.results = [(PIL.Image, kind_label), ...] 和 self.view_state。"""

    def __init__(self, path: str, aspect: float = 1.0, state: dict | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("3D 模型取景")
        self.resize(1180, 760)
        self.path = path
        self.results: list = []
        self.view_state = {}
        self.view = MeshView(self)
        self.view.frame_aspect = aspect
        if state:
            self.view.set_state(state)
        self.view.failed.connect(self._failed)
        self.view.uploaded.connect(self.mesh_ready)

        side = QWidget()
        side.setFixedWidth(300)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(12, 4, 4, 4)
        self.info = QLabel(os.path.basename(path))
        self.info.setWordWrap(True)
        self.info.setObjectName("Info")
        sl.addWidget(self.info)

        sl.addWidget(self._section("视角"))
        grid = QGridLayout()
        views = [("正面", 0, 0), ("背面", 180, 0), ("左侧", -90, 0), ("右侧", 90, 0), ("顶部", 0, 89.9), ("¾ 侧", 35, 12)]
        for i, (name, yaw, pitch) in enumerate(views):
            b = QPushButton(name)
            b.setObjectName("Chip")
            b.clicked.connect(lambda _=False, y=yaw, p=pitch: self._set_view(y, p))
            grid.addWidget(b, i // 3, i % 3)
        sl.addLayout(grid)
        row = QHBoxLayout()
        self.chk_ortho = QCheckBox("正交（无透视）")
        self.chk_ortho.setChecked(self.view.orthographic)
        self.chk_ortho.toggled.connect(lambda v: self._set("orthographic", v))
        row.addWidget(self.chk_ortho)
        self.cmb_up = QComboBox()
        self.cmb_up.addItems(["Y 轴朝上", "Z 轴朝上"])
        self.cmb_up.setCurrentIndex(1 if self.view.up == "z" else 0)
        self.cmb_up.setToolTip("模型躺倒了就切换（ZBrush 导出一般 Y 朝上，切片软件/打印模型常是 Z 朝上）")
        self.cmb_up.currentIndexChanged.connect(lambda i: self._set("up", "z" if i else "y"))
        row.addWidget(self.cmb_up)
        sl.addLayout(row)

        sl.addWidget(self._section("渲染风格"))
        self.mode_group = QButtonGroup(self)
        for key, name in MODES:
            rb = QRadioButton(name)
            rb.setChecked(key == self.view.mode)
            rb.toggled.connect(lambda on, k=key: on and self._set("mode", k))
            self.mode_group.addButton(rb)
            sl.addWidget(rb)
        hint = QLabel("粘土图让模型“照着造型上色/出图”；法线、深度、线稿更强调形体结构，"
                      "适合写“按图1的结构/姿势生成…”。")
        hint.setWordWrap(True)
        hint.setObjectName("Hint")
        sl.addWidget(hint)

        sl.addWidget(self._section("背景与材质"))
        row = QHBoxLayout()
        self.cmb_bg = QComboBox()
        for k, n in (("white", "白底"), ("gray", "灰底"), ("black", "黑底"), ("transparent", "透明")):
            self.cmb_bg.addItem(n, k)
        self.cmb_bg.setCurrentIndex(max(0, self.cmb_bg.findData(self.view.bg)))
        self.cmb_bg.currentIndexChanged.connect(lambda _i: self._set("bg", self.cmb_bg.currentData()))
        row.addWidget(self.cmb_bg)
        self.btn_color = QPushButton("粘土颜色")
        self.btn_color.clicked.connect(self._pick_color)
        row.addWidget(self.btn_color)
        sl.addLayout(row)
        self.chk_flat = QCheckBox("硬边着色（看清棱角）")
        self.chk_flat.setChecked(self.view.flat)
        self.chk_flat.toggled.connect(lambda v: self._set("flat", v))
        sl.addWidget(self.chk_flat)

        sl.addWidget(self._section("输出"))
        row = QHBoxLayout()
        row.addWidget(QLabel("长边像素"))
        self.spin_size = QSpinBox()
        self.spin_size.setRange(512, 4096)
        self.spin_size.setSingleStep(256)
        self.spin_size.setValue(1536)
        row.addWidget(self.spin_size)
        sl.addLayout(row)
        self.chk_depth = QCheckBox("同时再加一张深度图")
        self.chk_depth.setToolTip("一次加两张参考：主图 + 深度图，提示词里可以写“按图2的深度结构”")
        sl.addWidget(self.chk_depth)
        sl.addStretch(1)
        tip = QLabel("左键/右键拖动旋转 · 中键或 Alt+拖动平移\n滚轮缩放 · 双击复位 · 紫框内是截取范围")
        tip.setObjectName("Hint")
        sl.addWidget(tip)
        row = QHBoxLayout()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        self.btn_ok = QPushButton("加入参考图")
        self.btn_ok.setObjectName("Primary")
        self.btn_ok.clicked.connect(self._accept)
        row.addWidget(cancel)
        row.addWidget(self.btn_ok, 1)
        sl.addLayout(row)

        lay = QHBoxLayout(self)
        lay.addWidget(self.view, 1)
        lay.addWidget(side)
        self.view.load_async(path)

    def _section(self, text):
        lab = QLabel(text)
        lab.setObjectName("Section")
        return lab

    def mesh_ready(self):
        m = self.view.mesh
        if m is None:
            return
        self.cmb_up.blockSignals(True)
        self.cmb_up.setCurrentIndex(1 if self.view.up == "z" else 0)
        self.cmb_up.blockSignals(False)
        ex = m.extent
        self.info.setText(f"{os.path.basename(self.path)}\n{m.stats['faces']:,} 个三角面 · "
                          f"尺寸 {ex[0]:.1f} × {ex[1]:.1f} × {ex[2]:.1f}")

    def _failed(self, msg):
        QMessageBox.warning(self, "读取失败", f"这个 3D 文件读不了：\n{msg}")
        self.reject()

    def _set(self, attr, value):
        setattr(self.view, attr, value)
        self.view.update()

    def _set_view(self, yaw, pitch):
        self.view.yaw, self.view.pitch = float(yaw), float(pitch)
        self.view.update()

    def _pick_color(self):
        c = QColorDialog.getColor(self.view.color, self, "粘土颜色")
        if c.isValid():
            self._set("color", c)

    def _accept(self):
        if not self.view.mesh:
            return
        from .widgets import qimage_to_pil
        size = self.spin_size.value()
        mode = self.view.mode
        results = []
        if mode == "lineart":
            k = 2
            nimg = qimage_to_pil(self.view.capture(size * k, "normal", "transparent"))
            dimg = qimage_to_pil(self.view.capture(size * k, "depth", "transparent"))
            results.append((lineart_from(nimg, dimg, k), "线稿"))
        else:
            img = qimage_to_pil(self.view.capture(size, mode))
            results.append((img, {"clay": "粘土", "normal": "法线", "depth": "深度"}[mode]))
        if self.chk_depth.isChecked() and mode != "depth":
            results.append((qimage_to_pil(self.view.capture(size, "depth")), "深度"))
        self.results = results
        self.view_state = self.view.state()
        self.accept()
