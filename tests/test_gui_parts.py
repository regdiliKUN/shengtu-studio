"""界面部件测试（不模拟真实鼠标）：3D 取景渲染四种风格、草图画板、参考素材缩略图、主窗口加素材。

python -X utf8 tests/test_gui_parts.py <stl/obj 路径> <输出目录>
3D 部分需要真实 OpenGL：窗口放在屏幕外、不抢焦点、不进任务栏。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from PySide6.QtCore import QPointF, QSize, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

fails = []


def check(cond, msg):
    print(("  OK  " if cond else "  FAIL ") + msg, flush=True)
    if not cond:
        fails.append(msg)


def wait(app, cond, timeout=90):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.02)
    return cond()


def main():
    model, out = sys.argv[1], Path(sys.argv[2])
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    from gui.theme import QSS
    app.setStyleSheet(QSS)
    from gui.viewer3d import Capture3DDialog, lineart_from
    from gui.widgets import qimage_to_pil

    print("== 3D 取景")
    dlg = Capture3DDialog(model, aspect=3 / 4)
    dlg.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint)
    dlg.setAttribute(Qt.WA_ShowWithoutActivating)
    dlg.move(-5000, -5000)
    dlg.show()
    t0 = time.time()
    ok = wait(app, lambda: dlg.view.mesh is not None, 120)
    check(ok, f"模型读入并上传显卡（{time.time() - t0:.1f}s）")
    check(dlg.view.gl_ok, "OpenGL 着色器编译成功 " + dlg.view.gl_error[:200])
    if ok:
        m = dlg.view.mesh
        print(f"  {m.stats}  extent={m.extent}")
        check("三角面" in dlg.info.text(), "信息栏显示面数")
        dlg.view.yaw, dlg.view.pitch = 30.0, 8.0
        for mode in ("clay", "normal", "depth"):
            img = dlg.view.capture(1024, mode)
            pil = qimage_to_pil(img)
            pil.save(out / f"3d_{mode}.png")
            ext = pil.convert("L").getextrema()
            check(img.width() == 768 and img.height() == 1024 and ext[0] != ext[1],
                  f"{mode} 截图 {img.width()}x{img.height()} 亮度范围 {ext}")
        n = qimage_to_pil(dlg.view.capture(2048, "normal", "transparent"))
        d = qimage_to_pil(dlg.view.capture(2048, "depth", "transparent"))
        la = lineart_from(n, d, 2)
        la.save(out / "3d_lineart.png")
        check(la.size == (768, 1024), f"线稿尺寸 {la.size}")
        dlg.view.bg = "transparent"
        t = qimage_to_pil(dlg.view.capture(1024, "clay"))
        check(t.mode == "RGBA", f"透明背景截图带透明通道（{t.mode}）")
        # 走一遍“加入参考图”
        dlg.view.mode = "clay"
        dlg.view.bg = "white"
        dlg.chk_depth.setChecked(True)
        dlg._accept()
        check(len(dlg.results) == 2 and dlg.view_state.get("yaw") == 30.0, f"加入参考图返回 {len(dlg.results)} 张 + 视角状态")
        dlg.view.grabFramebuffer().save(str(out / "3d_viewport.png"))
    dlg.close()

    print("== 草图画板")
    from gui.sketch import SketchDialog
    base = QImage(str(out / "3d_clay.png")) if (out / "3d_clay.png").exists() else None
    sd = SketchDialog(base, QSize(768, 1024), "标注测试")
    sd.resize(900, 900)
    c = sd.canvas
    c.resize(800, 800)
    s, r = c._geom()
    to_w = lambda x, y: QPointF(r.x() + x * s, r.y() + y * s)  # 图像坐标 → 控件坐标
    c.tool = "ellipse"
    c.color = QColor("#ff3b30")
    c._begin(to_w(250, 200)); c._move(to_w(520, 420)); c._end(to_w(520, 420))
    c.tool = "brush"
    c._begin(to_w(100, 900), 0.4)
    for i in range(1, 40):
        c._move(to_w(100 + i * 12, 900 - (i % 7) * 10), 0.3 + i / 60)
    c._end(to_w(580, 880))
    c.tool = "arrow"
    c._begin(to_w(650, 120)); c._move(to_w(480, 260)); c._end(to_w(480, 260))
    res = c.result()
    res.save(str(out / "sketch_annotate.png"))
    px = res.pixelColor(250, 310)
    check(len(c.undo) == 3, f"撤销栈 {len(c.undo)} 步")
    c.do_undo()
    check(len(c.undo) == 2 and len(c.redo) == 1, "撤销一步")
    c.do_redo()
    check(len(c.undo) == 3, "重做一步")
    red = qimage_to_pil(res).convert("RGB")
    import numpy as np
    a = np.asarray(red)
    reds = int(((a[..., 0] > 200) & (a[..., 1] < 90) & (a[..., 2] < 90)).sum())
    check(reds > 2000, f"画上了红色标注（{reds} 个红像素）")

    print("== 主窗口：加参考素材")
    from common import load_config
    from gui.main_window import MainWindow
    import gui.main_window as _mw
    _mw.save_config = lambda cfg: None  # 测试不写正式 config.json
    MainWindow._startup = lambda self: None
    cfg = load_config()
    cfg["outputs_dir"] = str(out / "outputs")
    w = MainWindow(cfg)
    w.resize(1500, 900)
    w.add_ref_path(str(out / "3d_clay.png"))
    w.add_ref_path(str(out / "sketch_annotate.png"), kind="annotate")
    w.refs.add_ref(type(w.refs.items()[0])(w.refs.items()[0].path, "3d", model))
    check(len(w.refs.items()) == 3, "三个参考素材")
    w.cmb_ratio.setCurrentIndex(w.cmb_ratio.findData("ref"))
    w._update_size()
    check(w._size[0] < w._size[1], f"“跟随图1”比例得到竖图 {w._size}")
    w.refs.remove_rows([1])
    check(len(w.refs.items()) == 2, "移除一个")
    w.prompt.setPlainText("把图1的白模做成上色手办")
    w.grab().save(str(out / "main_with_refs.png"))
    w.close()
    print("\n失败：" + ("；".join(fails) if fails else "无"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
