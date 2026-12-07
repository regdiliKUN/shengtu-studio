"""生图工坊 入口（界面进程）。

  pythonw main.py [文件 ...]          打开主窗口；带图片/3D 文件路径就直接加进参考素材
  python  main.py --selftest out.png  不启动内核，渲染一次主窗口截图后退出（打包自检用）
"""
from __future__ import annotations

import ctypes
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import APP_ID, APP_NAME, ASSETS, LOG_DIR, load_config  # noqa: E402


def _setup_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log = open(LOG_DIR / "gui.log", "a", encoding="utf-8", buffering=1)
    log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')} 启动 pid={os.getpid()} =====\n")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log

    def hook(et, ev, tb):
        msg = "".join(traceback.format_exception(et, ev, tb))
        log.write(msg)
        try:
            from PySide6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance():
                QMessageBox.warning(None, f"{APP_NAME} 出错了", f"{et.__name__}: {ev}\n\n详细信息已写入 logs\\gui.log")
        except Exception:
            pass

    sys.excepthook = hook
    return log


def main() -> int:
    args = sys.argv[1:]
    selftest = None
    if "--selftest" in args:
        i = args.index("--selftest")
        selftest = args[i + 1] if i + 1 < len(args) else str(LOG_DIR / "selftest.png")
        args = args[:i] + args[i + 2:]
    files = [os.path.abspath(a) for a in args if not a.startswith("--")]
    _setup_logging()
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass

    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("regdiliKUN")
    app.setWindowIcon(QIcon(str(ASSETS / "icon.ico")))

    server = None
    if not selftest:
        # 单实例：已经开着就把文件交给它，并把它的窗口提到前面
        sock = QLocalSocket()
        sock.connectToServer(APP_ID)
        if sock.waitForConnected(400):
            sock.write(json.dumps(files).encode("utf-8"))
            sock.flush()
            sock.waitForBytesWritten(1000)
            sock.disconnectFromServer()
            return 0
        QLocalServer.removeServer(APP_ID)
        server = QLocalServer()
        server.listen(APP_ID)

    from gui.theme import QSS
    app.setStyleSheet(QSS)
    from gui.main_window import MainWindow

    cfg = load_config()
    if selftest:
        MainWindow._startup = lambda self: None  # 自检不启动内核
    win = MainWindow(cfg)
    win.show()

    if server is not None:
        def on_conn():
            c = server.nextPendingConnection()
            if not c:
                return
            c.waitForReadyRead(1000)
            try:
                more = json.loads(bytes(c.readAll()).decode("utf-8") or "[]")
            except Exception:
                more = []
            win.showNormal()
            win.raise_()
            win.activateWindow()
            if more:
                win.open_files(more)

        server.newConnection.connect(on_conn)
    if files:
        QTimer.singleShot(600, lambda: win.open_files(files))
    if selftest:
        def snap():
            win.grab().save(selftest)
            app.quit()
        QTimer.singleShot(1500, snap)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
