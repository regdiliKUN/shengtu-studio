"""生成 README 用的截图（真实运行，不碰真实鼠标；窗口放在屏幕外）。

python -X utf8 tests/make_readme_shots.py <模型文件夹名，如 Qwen-Image-2.1> <历史图片...>
输出到 docs/：screenshot_main.png、screenshot_3d.png，以及新生成的透明贴纸 sticker.png
"""
import json
import math
import shutil
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
DOCS = ROOT / "docs"
WORK = ROOT / "tests" / "out_readme"

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402


def torus_knot_obj(path: Path, p=2, q=3, n=900, m=28, tube=0.16):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = np.cos(q * t) + 2.0
    C = np.stack([r * np.cos(p * t), r * np.sin(p * t), -np.sin(q * t)], 1)
    dt = 2 * np.pi / n
    T = (np.roll(C, -1, 0) - np.roll(C, 1, 0)) / (2 * dt)
    T /= np.linalg.norm(T, axis=1, keepdims=True)
    Nn = (np.roll(T, -1, 0) - np.roll(T, 1, 0))
    Nn /= np.linalg.norm(Nn, axis=1, keepdims=True)
    B = np.cross(T, Nn)
    phi = np.linspace(0, 2 * np.pi, m, endpoint=False)
    V = (C[:, None, :] + tube * 3 * (np.cos(phi)[None, :, None] * Nn[:, None, :] +
                                     np.sin(phi)[None, :, None] * B[:, None, :])).reshape(-1, 3)
    faces = []
    for i in range(n):
        for j in range(m):
            a, b = i * m + j, ((i + 1) % n) * m + j
            c, d = ((i + 1) % n) * m + (j + 1) % m, i * m + (j + 1) % m
            faces += [(a, b, c), (a, c, d)]
    with open(path, "w", encoding="utf-8") as f:
        for v in V:
            f.write(f"v {v[0]:.5f} {v[1]:.5f} {v[2]:.5f}\n")
        for a, b, c in faces:
            f.write(f"f {a + 1} {b + 1} {c + 1}\n")


def wait(app, cond, timeout):
    t0 = time.time()
    while not cond() and time.time() - t0 < timeout:
        app.processEvents()
        time.sleep(0.05)
    return cond()


def main():
    model = sys.argv[1]
    history_imgs = sys.argv[2:]
    DOCS.mkdir(exist_ok=True)
    if WORK.exists():
        shutil.rmtree(WORK)
    out = WORK / "outputs"
    (out / "2026-12-07").mkdir(parents=True)
    # 历史：只放纯文字生成的图
    with open(out / "history.jsonl", "w", encoding="utf-8") as f:
        for i, src in enumerate(history_imgs):
            dst = out / "2026-12-07" / Path(src).name
            shutil.copy2(src, dst)
            from PIL import Image
            im = Image.open(dst)
            f.write(json.dumps({"path": str(dst), "model": model, "prompt": "", "seed": i, "width": im.width,
                                "height": im.height, "seconds": 0}, ensure_ascii=False) + "\n")

    app = QApplication(sys.argv[:1])
    from gui.theme import QSS
    app.setStyleSheet(QSS)
    from common import load_config
    import gui.main_window as mw
    mw.save_config = lambda cfg: None
    errors = []
    mw.MainWindow._show_error = lambda self, msg, detail="": errors.append(msg)
    QMessageBox.information = staticmethod(lambda *a, **k: errors.append("info"))
    cfg = load_config()
    cfg.update({"outputs_dir": str(out), "active_model": model, "preload": True, "params": {}})
    w = mw.MainWindow(cfg)
    w.setAttribute(Qt.WA_ShowWithoutActivating)
    w.move(-7000, -7000)
    w.resize(1600, 980)
    w.show()
    ok = wait(app, lambda: w.worker.state == "ready" or errors, 300)
    print("ready:", w.worker.state, w.state_label.text(), errors, flush=True)
    if w.worker.state != "ready":
        w.worker.stop()
        return 1
    w.prompt.setPlainText("一个可爱的卡通贴纸：一只抱着画笔的小狐狸，白色描边，干净的边缘")
    w.cmb_ratio.setCurrentIndex(w.cmb_ratio.findData("1:1"))
    w.cmb_base.setCurrentIndex(w.cmb_base.findData(1024))
    w.chk_alpha.setChecked(True)
    w.chk_rand.setChecked(False)
    w.spin_seed.setValue(5)
    w.spin_count.setValue(1)
    n0 = w.history.count()
    w.generate()
    wait(app, lambda: (not w.job and w.history.count() > n0) or errors, 600)
    print("generated:", w.current_entry and w.current_entry["path"], w.status.text(), errors, flush=True)
    for _ in range(20):
        app.processEvents()
        time.sleep(0.05)
    w.grab().save(str(DOCS / "screenshot_main.png"))
    if w.current_entry:
        shutil.copy2(w.current_entry["path"], DOCS / "sticker.png")
    w.worker.stop()
    w.close()

    # 3D 取景截图（程序生成的扭结环，不用任何个人模型）
    from gui.viewer3d import Capture3DDialog
    knot = WORK / "torus_knot.obj"
    torus_knot_obj(knot)
    dlg = Capture3DDialog(str(knot), aspect=1.0)
    dlg.setWindowFlags(Qt.Tool)
    dlg.setAttribute(Qt.WA_ShowWithoutActivating)
    dlg.move(-7000, -7000)
    dlg.resize(1180, 760)
    dlg.show()
    wait(app, lambda: dlg.view.mesh is not None, 60)
    dlg.view.yaw, dlg.view.pitch = 20.0, 25.0
    dlg.view.update()
    for _ in range(30):
        app.processEvents()
        time.sleep(0.03)
    dlg.grab().save(str(DOCS / "screenshot_3d.png"))
    dlg.close()
    print("errors:", errors or "无")
    return 0


if __name__ == "__main__":
    sys.exit(main())
