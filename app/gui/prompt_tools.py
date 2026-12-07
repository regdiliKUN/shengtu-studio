"""描述辅助：用本机 Ollama 的模型扩写 / 翻译提示词、看参考图写描述。调用完立即卸载（keep_alive=0），不占着显存。"""
from __future__ import annotations

import base64
import io
import re
import threading

import requests
from PIL import Image
from PySide6.QtCore import QObject, Signal

SYS_EXPAND = (
    "你是专业的 AI 生图提示词助手。把用户的想法扩写成一段具体、可画出来的画面描述："
    "主体（外观、材质、服装、表情、动作）、构图与镜头、环境背景、光线、色彩、画风。"
    "用户提到的“图1”“图2”等参考图编号必须原样保留并说明各自的用途。"
    "保持用户的原意，不要加入用户没提到的人物或文字。用中文输出，只输出提示词本身，不要解释、不要分点、不要加引号。")
SYS_TRANSLATE = (
    "Translate the user's image-generation prompt into fluent, natural English for a text-to-image model. "
    "Keep references such as 图1/图2 as 'image 1'/'image 2'. Keep any text that must appear in the image inside quotes "
    "in its original language. Output only the translated prompt.")
SYS_CAPTION = (
    "你在为 AI 生图写提示词。仔细看这张图，用一段中文详细描述：主体（外观、服装、表情、姿势）、构图、"
    "背景环境、光线、色彩、画风或材质。图里有文字就原样写出来。只输出描述本身，不要分点，不要客套话。")


def _b64(path: str, max_side: int = 1280) -> str:
    im = Image.open(path)
    im.load()
    if im.mode not in ("RGB", "L"):
        bg = Image.new("RGB", im.size, (255, 255, 255))
        if "A" in im.getbands():
            bg.paste(im.convert("RGBA"), mask=im.convert("RGBA").getchannel("A"))
            im = bg
        else:
            im = im.convert("RGB")
    if max(im.size) > max_side:
        s = max_side / max(im.size)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


def list_models(url: str, timeout=1.5) -> list[str]:
    try:
        r = requests.get(url.rstrip("/") + "/api/tags", timeout=timeout)
        r.raise_for_status()
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:
        return []


class PromptHelper(QObject):
    done = Signal(str, str)     # kind, text
    failed = Signal(str, str)   # kind, message

    def __init__(self, cfg_getter, parent=None):
        super().__init__(parent)
        self.cfg = cfg_getter
        self.busy = False

    def run(self, kind: str, text: str = "", image: str | None = None):
        if self.busy:
            return
        cfg = self.cfg()
        url = cfg.get("ollama_url", "http://127.0.0.1:11434")
        if kind == "caption":
            model, system, user = cfg.get("ollama_vision_model"), SYS_CAPTION, "描述这张图。"
        elif kind == "translate":
            model, system, user = cfg.get("ollama_text_model"), SYS_TRANSLATE, text
        else:
            model, system, user = cfg.get("ollama_text_model"), SYS_EXPAND, text
        self.busy = True
        threading.Thread(target=self._work, args=(kind, url, model, system, user, image), daemon=True).start()

    def _work(self, kind, url, model, system, user, image):
        try:
            msg = {"role": "user", "content": user}
            if image:
                msg["images"] = [_b64(image)]
            body = {"model": model, "stream": False, "keep_alive": 0, "think": False,
                    "messages": [{"role": "system", "content": system}, msg],
                    "options": {"temperature": 0.5 if kind != "translate" else 0.2}}
            r = requests.post(url.rstrip("/") + "/api/chat", json=body, timeout=300)
            if r.status_code == 400 and "think" in r.text.lower():
                body.pop("think")
                r = requests.post(url.rstrip("/") + "/api/chat", json=body, timeout=300)
            if r.status_code != 200:
                raise RuntimeError(f"Ollama 返回 {r.status_code}：{r.text[:200]}")
            out = r.json().get("message", {}).get("content", "")
            out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip().strip("“”\"")
            if not out:
                raise RuntimeError("模型没有返回内容")
            self.busy = False
            self.done.emit(kind, out)
        except requests.ConnectionError:
            self.busy = False
            self.failed.emit(kind, "连不上本机 Ollama（127.0.0.1:11434）。请先打开 Ollama，或在设置里改地址。")
        except Exception as e:  # noqa: BLE001
            self.busy = False
            self.failed.emit(kind, str(e))
