"""主窗口端到端：不碰真实鼠标，直接调用界面方法，走 界面 → 内核进程 → 出图 → 历史 的完整流程。

python -X utf8 tests/test_gui_generate.py <模型文件夹名> <输出目录> [参考图...]
窗口放在屏幕外、不抢焦点。
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402


def main():
    model, out = sys.argv[1], Path(sys.argv[2])
    refs = sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv[:1])
    from gui.theme import QSS
    app.setStyleSheet(QSS)
    from common import load_config
    from gui.main_window import MainWindow
    import gui.main_window as _mw
    _mw.save_config = lambda cfg: None  # 测试不写正式 config.json

    errors = []
    MainWindow._show_error = lambda self, msg, detail="": errors.append(msg)
    QMessageBox.information = staticmethod(lambda *a, **k: errors.append(str(a[2]) if len(a) > 2 else "info"))
    cfg = load_config()
    cfg["outputs_dir"] = str(out / "outputs")
    cfg["active_model"] = model
    cfg["preload"] = True
    w = MainWindow(cfg)
    w.setAttribute(Qt.WA_ShowWithoutActivating)
    w.move(-6000, -6000)
    w.resize(1500, 900)
    w.show()
    t0 = time.time()
    while w.worker.state != "ready" and time.time() - t0 < 300 and not errors:
        app.processEvents()
        time.sleep(0.05)
    print(f"内核状态 {w.worker.state}（{time.time() - t0:.1f}s）: {w.state_label.text()}", flush=True)
    if w.worker.state != "ready":
        print("加载失败", errors, list(w.worker.logs)[-10:])
        w.worker.stop()
        return 1
    for r in refs:
        w.add_ref_path(r)
    w.prompt.setPlainText("把图1的白模做成上色的成品手办照片，保持造型不变，PVC 质感，棚拍光，浅灰背景" if refs else
                          "一个放在木桌上的玻璃瓶，里面装着发光的萤火虫，夜晚，温暖的光")
    w.cmb_ratio.setCurrentIndex(w.cmb_ratio.findData("3:4"))
    w.spin_count.setValue(2)
    n_hist = w.history.count()
    t0 = time.time()
    w.generate()
    progress_seen = set()
    while (w.job or w.history.count() < n_hist + 2) and time.time() - t0 < 900 and not errors:
        app.processEvents()
        if w.prog_label.text():
            progress_seen.add(w.prog_label.text().split(" · ")[0])
        time.sleep(0.05)
    dt = time.time() - t0
    print(f"生成结束 {dt:.1f}s，历史 {n_hist} → {w.history.count()}，进度提示 {sorted(progress_seen)[:4]}")
    print("当前显示：", w.current_entry and w.current_entry["path"], "| 叠加信息：", w.view.overlay)
    print("状态栏：", w.status.text(), "| 显存：", w.vram_label.text())
    w.grab().save(str(out / "gui_after_generate.png"))
    ok = not errors and w.history.count() >= n_hist + 2 and w.current_entry is not None
    # 停止功能：再生成一次然后马上停
    w.spin_count.setValue(3)
    w.generate()
    t1 = time.time()
    while time.time() - t1 < 2.5:
        app.processEvents()
        time.sleep(0.05)
    w.generate_or_stop()
    while w.job and time.time() - t1 < 300:
        app.processEvents()
        time.sleep(0.05)
    print(f"停止测试：{time.time() - t1:.1f}s 后结束，状态栏：{w.status.text()}")
    w.close()
    print("错误：", errors or "无")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
