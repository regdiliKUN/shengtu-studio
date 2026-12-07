"""离屏渲染模型管理 / 设置对话框截图，检查模型扫描结果。"""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
from PySide6.QtWidgets import QApplication
app = QApplication(sys.argv[:1])
from gui.theme import QSS
app.setStyleSheet(QSS)
from common import load_config
from engine.registry import scan
from gui.model_manager import ModelManager
from gui.settings_dialog import SettingsDialog
out = Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
cfg = load_config()
for m in scan(cfg["models_dir"]):
    print(m.key, "|", m.pipeline, "|", round(m.size / 2**30, 1), "GB |", m.license, "| commercial", m.commercial, "| problems", m.problems, "| repo", m.repo)
dlg = ModelManager(cfg, "Qwen-Image-2.1", {"torch": "2.15.0", "diffusers": "0.43.0", "transformers": "5.26.0", "gpu": "RTX 4090"})
from PySide6.QtCore import Qt
for w_ in ():
    pass
dlg.setWindowFlags(Qt.Tool); dlg.setAttribute(Qt.WA_ShowWithoutActivating); dlg.move(-5000, -5000)
dlg.resize(1100, 700); dlg.show(); app.processEvents()
dlg.grab().save(str(out / "model_manager.png"))
tabs = dlg.findChild(__import__("PySide6.QtWidgets", fromlist=["QTabWidget"]).QTabWidget)
tabs.setCurrentIndex(1); app.processEvents(); dlg.grab().save(str(out / "model_manager_dl.png"))
s = SettingsDialog(cfg); s.setWindowFlags(Qt.Tool); s.setAttribute(Qt.WA_ShowWithoutActivating); s.move(-5000, -5000); s.resize(760, 600); s.show(); app.processEvents()
s.grab().save(str(out / "settings.png"))
print("values ok:", sorted(s.values().keys()) == sorted(["models_dir","outputs_dir","memory_mode","fp8","preload","idle_unload_minutes","download_source","hf_token","ollama_url","ollama_text_model","ollama_vision_model"]))
