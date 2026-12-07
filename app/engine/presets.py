"""已知生图管线的默认参数和能力说明（按 diffusers 的管线类名索引）。

没见过的新管线也能跑：内核会读取管线 __call__ 的参数自动判断能不能接参考图、
有没有反向提示词等；这里的预设只是让已知模型开箱就用推荐参数。
模型文件夹里放 engine.json 可以覆盖这里的任何字段。
"""
from __future__ import annotations

import math

# 常用画幅
RATIOS = ["1:1", "4:3", "3:4", "3:2", "2:3", "16:9", "9:16", "21:9"]

PRESETS: dict[str, dict] = {
    "QwenImage21Pipeline": {
        "label": "Qwen-Image-2.1",
        "desc": "通义千问 2026-09 开源，文生图和改图一体：最多 10 张参考图、圈画/涂抹标注改局部、透明背景、中英文字排版好。",
        "steps": 40, "guidance": 1.0, "max_refs": 10, "rgba": True, "chinese": True,
        "base": 2048, "default_base": 1024, "min_base": 1024, "max_base": 2048,
        "sizes": {"1:1": (2048, 2048), "4:3": (2400, 1792), "3:4": (1792, 2400), "3:2": (2528, 1696),
                  "2:3": (1696, 2528), "16:9": (2752, 1536), "9:16": (1536, 2752)},
        "license": "仅限非商用（Qwen Research License）",
        "commercial": False,
        "repo": "Qwen/Qwen-Image-2.1",
    },
    "Flux2KleinPipeline": {
        "label": "FLUX.2 [klein]",
        "desc": "Black Forest Labs 2026-01 开源，蒸馏版 4 步出图、速度极快；文生图 + 多参考图改图。",
        "steps": 4, "guidance": 1.0, "max_refs": 4, "chinese": False,
        "base": 1024, "min_base": 512, "max_base": 2048,
        "base_variant": {"steps": 50, "guidance": 4.0},  # 非蒸馏 base 版
        "license": "4B 版 Apache-2.0 可商用；9B 版仅非商用",
        "repo": "black-forest-labs/FLUX.2-klein-4B",
    },
    "Flux2Pipeline": {
        "label": "FLUX.2 [dev]",
        "desc": "BFL 的 32B 大模型，多参考图（最多 10 张），画质强但很吃显存。",
        "steps": 50, "guidance": 4.0, "max_refs": 10, "base": 1024, "min_base": 512, "max_base": 2048,
        "license": "仅非商用（FLUX Non-Commercial）", "commercial": False,
    },
    "ZImagePipeline": {
        "label": "Z-Image",
        "desc": "通义 Z-Image，6B，中英文字好，Turbo 版 8~9 步出图。只能文生图。",
        "steps": 9, "guidance": 0.0, "max_refs": 0, "chinese": True,
        "base": 1024, "min_base": 512, "max_base": 2048,
        "license": "Apache-2.0 可商用", "commercial": True,
    },
    "QwenImagePipeline": {
        "label": "Qwen-Image", "desc": "通义千问第一代文生图（20B）。",
        "steps": 50, "guidance": 4.0, "max_refs": 0, "chinese": True, "base": 1328, "min_base": 1024, "max_base": 1664,
        "license": "Apache-2.0", "commercial": True,
    },
    "QwenImageEditPlusPipeline": {
        "label": "Qwen-Image-Edit", "desc": "通义千问改图（1~3 张参考图）。",
        "steps": 40, "guidance": 4.0, "max_refs": 3, "chinese": True, "base": 1024, "min_base": 512, "max_base": 1664,
        "license": "Apache-2.0", "commercial": True,
    },
    "FluxKontextPipeline": {
        "label": "FLUX.1 Kontext", "desc": "单张参考图改图。", "steps": 28, "guidance": 2.5, "max_refs": 1,
        "base": 1024, "min_base": 512, "max_base": 1536, "license": "仅非商用", "commercial": False,
    },
    "FluxPipeline": {
        "label": "FLUX.1", "desc": "FLUX.1 文生图。", "steps": 28, "guidance": 3.5, "max_refs": 0,
        "base": 1024, "min_base": 512, "max_base": 1536,
    },
    "StableDiffusionXLPipeline": {
        "label": "SDXL", "desc": "SDXL 文生图。", "steps": 30, "guidance": 6.0, "max_refs": 0,
        "base": 1024, "min_base": 768, "max_base": 1536,
    },
}

GENERIC = {"label": "", "desc": "未内置预设的模型：参数按通用默认值，能力由内核自动识别。",
           "steps": 30, "guidance": 4.0, "max_refs": None, "base": 1024, "min_base": 512, "max_base": 2048}

# 标准 diffusers 目录结构需要的文件（不下根目录的单文件权重、示例图、variants 等）
DIFFUSERS_INCLUDE = ["model_index.json", "scheduler/*", "text_encoder*/*", "tokenizer*/*", "transformer*/*",
                     "unet/*", "vae*/*", "processor/*", "image_processor/*", "feature_extractor/*",
                     "image_encoder/*", "README.md", "LICENSE*", "NOTICE*"]

# 模型管理里“推荐下载”的清单
CATALOG = [
    {"repo": "Qwen/Qwen-Image-2.1", "name": "Qwen-Image-2.1", "size_gb": 33.1, "gated": False,
     "note": "默认主力：文生图+最多10张参考图改图，透明背景，中文字。仅非商用。"},
    {"repo": "black-forest-labs/FLUX.2-klein-4B", "name": "FLUX.2-klein-4B", "size_gb": 16.0, "gated": False,
     "note": "快速：4 步出图，多参考图。Apache-2.0 可商用。"},
    {"repo": "Tongyi-MAI/Z-Image-Turbo", "name": "Z-Image-Turbo", "size_gb": 32.9, "gated": False,
     "note": "只能文生图，中文字好，9 步。Apache-2.0 可商用。"},
    {"repo": "black-forest-labs/FLUX.2-klein-9B", "name": "FLUX.2-klein-9B", "size_gb": 34.7, "gated": True,
     "note": "比 4B 画质好、仍然很快。需 HF 账号同意协议 + Token。仅非商用。"},
    {"repo": "black-forest-labs/flux-3-image-klein", "name": "FLUX.3-image-klein", "size_gb": 20.4, "gated": True,
     "note": "BFL 2026-10 新模型。需 HF 账号同意协议 + Token。"},
]


def preset_for(pipeline_class: str) -> dict:
    p = dict(GENERIC)
    p.update(PRESETS.get(pipeline_class, {}))
    if not p.get("label"):
        p["label"] = pipeline_class.replace("Pipeline", "") or "未知模型"
    return p


def _r16(v: float, mult: int = 16) -> int:
    return max(mult, int(round(v / mult)) * mult)


def size_for(preset: dict, ratio: str, base: int | None = None) -> tuple[int, int]:
    """按画幅和“基准边长”（≈ 正方形时的边长）算宽高，16 对齐。"""
    base = int(base or preset.get("base") or 1024)
    sizes = preset.get("sizes") or {}
    if base == preset.get("base") and ratio in sizes:
        return tuple(sizes[ratio])
    try:
        a, b = ratio.split(":")
        r = float(a) / float(b)
    except Exception:
        r = 1.0
    area = base * base
    w = math.sqrt(area * r)
    h = math.sqrt(area / r)
    return _r16(w), _r16(h)
