"""扫描模型文件夹：每个子文件夹 = 一个可替换的“内核”。

识别规则：
  * 有 model_index.json → diffusers 格式（绝大多数新模型发布时都提供），管线类名取 _class_name；
  * 可选 engine.json → 覆盖显示名、默认步数/引导、最多参考图数、显存模式等；
  * 正在下载 / 文件不全的会标出问题，不让选。
不 import torch，界面进程也能用。
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .presets import preset_for

WEIGHT_EXT = (".safetensors", ".bin", ".pt", ".pth", ".gguf")
LICENSE_HINTS = {
    "apache-2.0": ("Apache-2.0 可商用", True),
    "mit": ("MIT 可商用", True),
    "qwen-research": ("仅限非商用（Qwen Research License）", False),
    "flux-non-commercial-license": ("仅非商用（FLUX Non-Commercial）", False),
    "flux-1-dev-non-commercial-license": ("仅非商用（FLUX.1 dev）", False),
}


@dataclass
class ModelInfo:
    key: str
    path: Path
    pipeline: str = ""
    label: str = ""
    desc: str = ""
    size: int = 0
    license: str = ""
    commercial: bool | None = None
    repo: str = ""
    preset: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def to_json(self) -> dict:
        return {"key": self.key, "path": str(self.path), "pipeline": self.pipeline, "label": self.label,
                "size": self.size, "license": self.license, "commercial": self.commercial, "repo": self.repo,
                "problems": self.problems}


def _front_matter_license(readme: Path) -> tuple[str, str]:
    try:
        text = readme.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return "", ""
    m = re.match(r"---\s*\n(.*?)\n---", text, re.S)
    if not m:
        return "", ""
    fm = m.group(1)
    lic = re.search(r"^license:\s*(\S+)", fm, re.M)
    name = re.search(r"^license_name:\s*(\S+)", fm, re.M)
    return (lic.group(1).strip() if lic else ""), (name.group(1).strip() if name else "")


def _check_component(folder: Path, problems: list, comp: str) -> int:
    size = 0
    if not folder.is_dir():
        problems.append(f"缺少组件文件夹 {comp}/")
        return 0
    has_weight = False
    for p in folder.iterdir():
        if p.name.endswith(".part"):
            problems.append(f"{comp}/{p.name} 还在下载")
        if p.suffix in WEIGHT_EXT:
            has_weight = True
        if p.name.endswith(".index.json"):
            try:
                idx = json.loads(p.read_text(encoding="utf-8"))
                for shard in sorted(set(idx.get("weight_map", {}).values())):
                    if not (folder / shard).exists():
                        problems.append(f"{comp}/{shard} 缺失")
            except Exception:
                problems.append(f"{comp}/{p.name} 读不了")
        if p.is_file():
            size += p.stat().st_size
    return size if has_weight else -size  # 负数表示没有权重（tokenizer/scheduler 正常就没有）


def inspect_model(path: Path) -> ModelInfo | None:
    mi = path / "model_index.json"
    eng = path / "engine.json"
    if not mi.exists() and not eng.exists():
        return None
    info = ModelInfo(key=path.name, path=path)
    overrides = {}
    if eng.exists():
        try:
            overrides = json.loads(eng.read_text(encoding="utf-8"))
        except Exception:
            info.problems.append("engine.json 格式错误")
    index = {}
    if mi.exists():
        try:
            index = json.loads(mi.read_text(encoding="utf-8"))
        except Exception:
            info.problems.append("model_index.json 读不了")
    info.pipeline = overrides.get("pipeline") or index.get("_class_name", "")
    preset = preset_for(info.pipeline)
    # 蒸馏/非蒸馏区分（FLUX.2 klein base 版不是 4 步）
    if index.get("is_distilled") is False and preset.get("base_variant"):
        preset.update(preset["base_variant"])
    preset.update({k: v for k, v in overrides.items() if k not in ("pipeline",)})
    info.preset = preset
    info.label = overrides.get("label") or _nice_label(path.name, preset)
    info.desc = preset.get("desc", "")

    # 组件完整性
    total = 0
    weights_seen = False
    for comp, spec in index.items():
        if comp.startswith("_") or not isinstance(spec, list) or len(spec) < 2 or spec[0] is None:
            continue
        sz = _check_component(path / comp, info.problems, comp)
        if sz > 0:
            weights_seen = True
    if index and not weights_seen:
        info.problems.append("没有找到权重文件")
    for p in path.glob("*.part"):
        info.problems.append(f"{p.name} 还在下载")
    try:
        man = json.loads((path / ".shengtu_download.json").read_text(encoding="utf-8"))
        info.repo = man.get("repo", "")
    except Exception:
        info.repo = overrides.get("repo", "")
    total = _dir_size(path)
    info.size = total

    lic, lic_name = _front_matter_license(path / "README.md")
    key = (lic_name or lic).lower()
    if key in LICENSE_HINTS:
        info.license, info.commercial = LICENSE_HINTS[key]
    elif lic:
        info.license = lic_name or lic
    if preset.get("license") and not info.license:
        info.license = preset["license"]
        info.commercial = preset.get("commercial")
    if "license" in overrides:
        info.license = overrides["license"]
        info.commercial = overrides.get("commercial")
    return info


def _nice_label(folder: str, preset: dict) -> str:
    return folder


def _dir_size(path: Path) -> int:
    total = 0
    for dp, _dn, fn in os.walk(path):
        for f in fn:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total


def scan(models_dir: str | Path) -> list[ModelInfo]:
    d = Path(models_dir)
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if p.is_dir() and not p.name.startswith((".", "_")):
            try:
                info = inspect_model(p)
            except Exception as e:  # noqa: BLE001
                info = ModelInfo(key=p.name, path=p, problems=[f"读取失败：{e}"])
            if info:
                out.append(info)
    return out
