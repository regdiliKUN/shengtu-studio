"""生图内核：通用 diffusers 适配器（只在内核进程里 import）。

任何 diffusers 格式的模型文件夹都能加载：管线类名来自 model_index.json，
能力（能不能接参考图、有没有反向提示词、引导参数叫什么）从管线 __call__ 的参数自动识别。
显存策略按“空闲显存 vs 各组件大小”自动选：
  gpu      全部放显卡（最快）
  hybrid   主模型 + VAE 常驻显卡，文本编码器分组流式卸载（大模型首选）
  hybrid+fp8  同上，但主模型用 fp8 存储（显存再省一半）
  offload  组件轮流上显卡
  lowvram  全部分组流式卸载（最省显存，最慢）
"""
from __future__ import annotations

import gc
import inspect
import json
import math
import time
from pathlib import Path

import torch
from PIL import Image, PngImagePlugin

GB = 1024 ** 3


class EngineError(Exception):
    pass


def module_bytes(m: torch.nn.Module) -> int:
    n = 0
    for p in m.parameters():
        n += p.numel() * p.element_size()
    for b in m.buffers():
        n += b.numel() * b.element_size()
    return n


VRAM_CAP = None  # PyTorch 能用的显存上限（字节）


def set_vram_cap(margin_gb: float = 0.8) -> int:
    """给 PyTorch 设显存上限。Windows 驱动默认显存不够时偷偷借系统内存（极慢且吃内存），
    设了上限后超出会正常报“显存不足”，内核才能退到省显存的做法。"""
    global VRAM_CAP
    free, total = torch.cuda.mem_get_info()
    cap = max(4 * GB, free - margin_gb * GB)
    frac = min(0.98, cap / total)
    torch.cuda.set_per_process_memory_fraction(frac)
    VRAM_CAP = int(frac * total)
    return VRAM_CAP


def vram_available() -> int:
    free, _total = torch.cuda.mem_get_info()
    reserved, alloc = torch.cuda.memory_reserved(), torch.cuda.memory_allocated()
    new_seg = free if VRAM_CAP is None else min(free, VRAM_CAP - reserved)
    return max(0, new_seg) + max(0, reserved - alloc)


def gpu_info() -> dict:
    if not torch.cuda.is_available():
        return {"cuda": False}
    free, total = torch.cuda.mem_get_info()
    return {"cuda": True, "gpu": torch.cuda.get_device_name(0), "vram_free": free, "vram_total": total,
            "vram_cap": VRAM_CAP or 0,
            "vram_alloc": torch.cuda.memory_allocated(), "vram_peak": torch.cuda.max_memory_allocated()}


class DiffusersEngine:
    def __init__(self, model_dir: str | Path, preset: dict, opts: dict, log):
        self.model_dir = Path(model_dir)
        self.preset = dict(preset or {})
        self.opts = dict(opts or {})
        self.log = log
        self.pipe = None
        self.mode = ""
        self.fp8 = False
        self.sig = {}
        self.caps = {}
        self.cls_name = ""

    # ------------------------------------------------------------------ 加载
    def load(self) -> dict:
        import diffusers

        idx_path = self.model_dir / "model_index.json"
        if not idx_path.exists():
            raise EngineError(f"{self.model_dir} 里没有 model_index.json，不是 diffusers 格式的模型")
        index = json.loads(idx_path.read_text(encoding="utf-8"))
        self.cls_name = index.get("_class_name", "")
        cls = getattr(diffusers, self.cls_name, None)
        if cls is None:
            raise EngineError(
                f"当前 diffusers {diffusers.__version__} 还不认识 {self.cls_name}。"
                f"在「模型管理 → 升级内核库」里把 diffusers 升到新版本后再试。")
        if not torch.cuda.is_available():
            raise EngineError("没有检测到 NVIDIA 显卡 / CUDA，无法生图")
        t0 = time.time()
        self.log(f"加载 {self.cls_name}：{self.model_dir}")
        sizes = self._disk_sizes(index)
        if not sizes:
            raise EngineError("模型文件夹里没有找到权重文件")
        mode, use_fp8, den, vaes = self._plan(sizes)
        cuda = torch.device("cuda")
        bf16 = torch.bfloat16
        # 先把要常驻显卡的组件直接从盘读进显卡：不在内存里留整份副本（Qwen-Image-2.1 以前加载峰值 47 GB 内存）
        preload = {}
        if mode in ("gpu", "hybrid"):
            resident = list(sizes) if mode == "gpu" else [den] + vaes
            for name in resident:
                ccls = self._component_cls(index.get(name))
                if ccls is None:
                    continue
                try:
                    if use_fp8 and name == den:
                        m = ccls.from_pretrained(str(self.model_dir), subfolder=name, dtype=bf16, local_files_only=True)
                        m.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=bf16)
                        m.to(cuda)
                    else:
                        m = ccls.from_pretrained(str(self.model_dir), subfolder=name, dtype=bf16,
                                                 device_map="cuda", local_files_only=True)
                    preload[name] = m
                except Exception as e:  # noqa: BLE001
                    self.log(f"{name} 直接读进显卡失败，改用普通加载：{type(e).__name__}: {e}")
                    preload.pop(name, None)
        self.pipe = cls.from_pretrained(str(self.model_dir), dtype=bf16, local_files_only=True, **preload)
        t_load = time.time() - t0
        try:
            self.pipe.set_progress_bar_config(disable=True)
        except Exception:
            pass
        self._place(mode, use_fp8, den, vaes, preload)
        gc.collect()
        self.sig = inspect.signature(self.pipe.__call__).parameters
        self.caps = self._caps()
        info = gpu_info()
        self.log(f"就绪：模式 {self.mode}{' +fp8' if self.fp8 else ''}，读盘 {t_load:.1f}s，总计 {time.time() - t0:.1f}s，"
                 f"显存已用 {info.get('vram_alloc', 0) / GB:.1f} GB")
        return {"caps": self.caps, "mode": self.mode, "fp8": self.fp8, "seconds": time.time() - t0, **info}

    def _disk_sizes(self, index: dict) -> dict:
        """各组件权重在盘上的大小（bf16 权重 ≈ 占用的显存），加载前就能规划显存。"""
        sizes = {}
        for name, spec in index.items():
            if name.startswith("_") or not isinstance(spec, list) or len(spec) < 2 or spec[0] is None:
                continue
            d = self.model_dir / name
            if not d.is_dir():
                continue
            b = sum(f.stat().st_size for f in d.iterdir()
                    if f.is_file() and f.suffix in (".safetensors", ".bin", ".pt", ".pth"))
            if b > 0:
                sizes[name] = b
        return sizes

    @staticmethod
    def _component_cls(spec):
        if not isinstance(spec, list) or len(spec) < 2:
            return None
        import diffusers
        import transformers
        mod = {"diffusers": diffusers, "transformers": transformers}.get(spec[0])
        return getattr(mod, spec[1], None) if mod else None

    def _denoiser(self, sizes: dict) -> str:
        for n in ("transformer", "unet", "prior", "decoder"):
            if n in sizes:
                return n
        return max(sizes, key=sizes.get)

    def _plan(self, sizes: dict):
        mode = self.opts.get("memory_mode") or "auto"
        fp8_opt = self.opts.get("fp8") or "auto"
        den = self._denoiser(sizes)
        vaes = [n for n in sizes if n.startswith("vae")]
        free, _total = torch.cuda.mem_get_info()
        head = float(self.preset.get("headroom_gb", 4.0)) * GB
        stream_buf = 1.2 * GB
        den_b = sizes[den]
        vae_b = sum(sizes[n] for n in vaes)
        all_b = sum(sizes.values())
        big = max(sizes.values())
        use_fp8 = fp8_opt == "on"
        if mode == "auto":
            if all_b + head <= free:
                mode = "gpu"
            elif den_b + vae_b + head + stream_buf <= free:
                mode = "hybrid"
            elif fp8_opt != "off" and den_b / 2 + vae_b + head + stream_buf <= free:
                mode, use_fp8 = "hybrid", True
            elif big + head <= free:
                mode = "offload"
            else:
                mode = "lowvram"
        if mode not in ("gpu", "hybrid", "offload", "lowvram"):
            raise EngineError(f"未知显存模式 {mode}")
        self.log("组件大小：" + "，".join(f"{n} {b / GB:.1f}GB" for n, b in sizes.items()) +
                 f"；空闲显存 {free / GB:.1f} GB → {mode}{' +fp8' if use_fp8 else ''}")
        return mode, use_fp8, den, vaes

    def _place(self, mode, use_fp8, den, vaes, preload):
        cuda = torch.device("cuda")
        from diffusers.hooks import apply_group_offloading
        if use_fp8 and den not in preload:
            try:
                getattr(self.pipe, den).enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn,
                                                                 compute_dtype=torch.bfloat16)
            except Exception as e:  # noqa: BLE001
                self.log(f"fp8 存储不可用，改回 bf16：{e}")
                use_fp8 = False
        if mode == "gpu":
            self.pipe.to(cuda)
        elif mode == "hybrid":
            for n in [den] + vaes:
                m = getattr(self.pipe, n, None)
                if isinstance(m, torch.nn.Module):
                    m.to(cuda)
            for name, comp in self.pipe.components.items():
                if isinstance(comp, torch.nn.Module) and name not in [den] + vaes:
                    # 文本编码器留在内存里按层流式上显卡。先“原地”锁页：只有一份（不翻倍），
                    # 搬运走异步流；若让 diffusers 临时锁页，PyTorch 会把锁页副本缓存住，内存又多一倍。
                    t_pin = time.time()
                    self._pin_in_place(comp)
                    apply_group_offloading(comp, onload_device=cuda, offload_device=torch.device("cpu"),
                                           offload_type="leaf_level", use_stream=True, low_cpu_mem_usage=False)
                    self.log(f"{name} 锁页内存 {module_bytes(comp) / GB:.1f} GB（{time.time() - t_pin:.1f}s）")
        elif mode == "offload":
            self.pipe.enable_model_cpu_offload()
        elif mode == "lowvram":
            self.pipe.enable_group_offload(onload_device=cuda, offload_device=torch.device("cpu"),
                                           offload_type="leaf_level", use_stream=True, low_cpu_mem_usage=True)
        for n in vaes:
            v = getattr(self.pipe, n, None)
            if v is not None:
                self._wrap_vae_decode(v)
        self.mode, self.fp8 = mode, use_fp8
        self._den = den

    @staticmethod
    def _pin_in_place(module: torch.nn.Module):
        with torch.no_grad():
            for mod in module.modules():
                for k, p in list(mod._parameters.items()):
                    if p is not None and p.device.type == "cpu" and not p.is_pinned():
                        p.data = p.data.pin_memory()
                for k, b in list(mod._buffers.items()):
                    if b is not None and b.device.type == "cpu" and not b.is_pinned():
                        mod._buffers[k] = b.pin_memory()
        gc.collect()

    def _wrap_vae_decode(self, vae):
        """VAE 解码按剩余显存选：放得下就整张解码（没有接缝）；不然用尽量大的块、宽重叠（接缝最淡）；
        真爆显存再退一档。Qwen-Image-2.1 的 VAE 实测：整张约 6.4 GB/百万像素，1024 块 6.6 GB，768 块 3.7 GB。"""
        orig = vae.decode
        log = self.log
        cfg = getattr(vae, "config", None)
        scale = int(getattr(cfg, "scale_factor_spatial", 0) or 8)
        per_mp = 6.4 if type(vae).__name__ == "AutoencoderKLQwenImage21" else 3.0
        tiles = [(1024, 768, 6.8), (768, 576, 4.0), (512, 384, 1.8)]
        can_tile = hasattr(vae, "enable_tiling")

        def set_tiles(t):
            if t is None:
                if hasattr(vae, "use_tiling"):
                    vae.use_tiling = False
                return
            try:
                vae.enable_tiling(tile_sample_min_height=t[0], tile_sample_min_width=t[0],
                                  tile_sample_stride_height=t[1], tile_sample_stride_width=t[1])
            except TypeError:
                vae.enable_tiling()

        def decode(z, *args, **kwargs):
            try:
                h, w = int(z.shape[-2]) * scale, int(z.shape[-1]) * scale
            except Exception:
                h = w = 1024
            mp = h * w / 1e6
            avail = vram_available() / GB
            plan = []
            if per_mp * mp + 0.8 <= avail or not can_tile:
                plan.append(None)
            if can_tile:
                for t in tiles:
                    if t[2] + 0.5 <= avail or t is tiles[-1]:
                        plan.append(t)
            log(f"VAE 解码 {w}×{h}：{'整张' if plan[0] is None else f'{plan[0][0]} 分块'}（可用显存 {avail:.1f} GB）")
            for i, t in enumerate(plan):
                set_tiles(t)
                try:
                    return orig(z, *args, **kwargs)
                except torch.cuda.OutOfMemoryError:
                    gc.collect()
                    torch.cuda.empty_cache()
                    if i == len(plan) - 1:
                        raise
                    log(f"VAE 解码显存不够，改用 {plan[i + 1][0] if plan[i + 1] else '整张'} 分块")

        vae.decode = decode

    def _caps(self) -> dict:
        sig, pr = self.sig, self.preset
        distilled = bool(getattr(getattr(self.pipe, "config", None), "is_distilled", False))
        gparam = "true_cfg_scale" if "true_cfg_scale" in sig else ("guidance_scale" if "guidance_scale" in sig else None)
        refs = "image" in sig
        max_refs = pr.get("max_refs")
        if not refs:
            max_refs = 0
        elif max_refs is None:
            max_refs = 4
        steps = pr.get("steps") or 30
        guidance = pr.get("guidance")
        if guidance is None and gparam:
            d = sig[gparam].default
            guidance = d if isinstance(d, (int, float)) else 4.0
        sample_sigmas = getattr(getattr(self.pipe, "config", None), "sample_sigmas", None)
        return {
            "pipeline": self.cls_name,
            "refs": refs,
            "max_refs": max_refs,
            "negative": "negative_prompt" in sig,
            "negative_needs_cfg": gparam == "true_cfg_scale",
            "guidance_param": gparam,
            "guidance": guidance,
            "guidance_fixed": distilled,
            "steps": steps,
            "steps_fixed": bool(sample_sigmas),
            "rgba": bool(pr.get("rgba")),
            "distilled": distilled,
            "mode": self.mode,
            "fp8": self.fp8,
        }

    # ------------------------------------------------------------------ 生成
    def _load_ref(self, path: str) -> Image.Image:
        im = Image.open(path)
        im.load()
        if im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info):
            im = im.convert("RGBA")
            if im.getchannel("A").getextrema()[0] >= 250:
                return im.convert("RGB")  # 其实不透明：按普通图处理
            if not self.caps.get("rgba"):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.getchannel("A"))
                im = bg
        else:
            im = im.convert("RGB")
        return im

    def _ref_resolution(self, n: int, req: int | None) -> int:
        if req:
            return int(req)
        if n <= 2:
            return 1024
        if n <= 4:
            return 896
        if n <= 6:
            return 768
        return 640

    def _kv_cache_ok(self, n_refs: int, ref_res: int, width: int, height: int) -> bool:
        """Qwen-Image-2.1 的 KV 缓存按条件 token 数线性占显存；放不下就关掉（慢一些但不爆显存）。"""
        tr = getattr(self.pipe, "transformer", None)
        if tr is None:
            return True
        cfg = tr.config
        hidden = int(getattr(cfg, "num_attention_heads", 32)) * int(getattr(cfg, "attention_head_dim", 128))
        layers = int(getattr(cfg, "num_layers", 32))
        cond_tokens = 512 + n_refs * (ref_res * ref_res) // 256
        kv = cond_tokens * layers * 2 * hidden * 2
        free = vram_available()
        act = (width * height // 256 + cond_tokens) * hidden * 2 * 10  # 粗估激活
        ok = kv + act + 1.5 * GB < free
        self.log(f"KV 缓存估计 {kv / GB:.1f} GB，激活 {act / GB:.1f} GB，空闲 {free / GB:.1f} GB → {'开' if ok else '关'}")
        return ok

    def generate(self, job: dict, on_progress, is_cancelled) -> list[dict]:
        if self.pipe is None:
            raise EngineError("内核还没加载")
        p = job.get("params", {})
        sig = self.sig
        kw: dict = {}
        prompt = (p.get("prompt") or "").strip()
        kw["prompt"] = prompt if prompt else " "
        refs = [self._load_ref(r) for r in job.get("refs", [])]
        if refs:
            if not self.caps.get("refs"):
                raise EngineError("当前内核只能文生图，不支持参考图。请换一个支持改图的模型（例如 Qwen-Image-2.1）。")
            mx = self.caps.get("max_refs") or 0
            if mx and len(refs) > mx:
                raise EngineError(f"当前内核最多支持 {mx} 张参考图，现在有 {len(refs)} 张。")
            kw["image"] = refs if len(refs) > 1 else refs[0]
        width, height = int(p.get("width") or 1024), int(p.get("height") or 1024)
        if "width" in sig and "height" in sig:
            kw["width"], kw["height"] = width, height
        steps = int(p.get("steps") or self.caps.get("steps") or 30)
        if "num_inference_steps" in sig:
            kw["num_inference_steps"] = steps
        gparam = self.caps.get("guidance_param")
        g = p.get("guidance")
        if gparam and g is not None and not self.caps.get("guidance_fixed"):
            kw[gparam] = float(g)
        elif gparam and self.caps.get("guidance_fixed"):
            kw[gparam] = 1.0
        neg = (p.get("negative") or "").strip()
        if neg and "negative_prompt" in sig:
            kw["negative_prompt"] = neg
        if "output_resolution" in sig:
            kw["output_resolution"] = self._ref_resolution(len(refs), p.get("ref_resolution"))
        if "use_kv_cache" in sig:
            kw["use_kv_cache"] = self._kv_cache_ok(len(refs), kw.get("output_resolution", 1024), width, height)
        count = max(1, int(p.get("count") or 1))
        want_alpha = bool(p.get("alpha")) or any(r.mode == "RGBA" for r in refs)
        seed0 = int(p.get("seed") if p.get("seed") not in (None, "", -1) else int(time.time() * 1000) % 2_147_483_647)
        state = {"img": 0}

        def cb(pipe, step, t, cbk):
            total = getattr(pipe, "_num_timesteps", None) or steps
            on_progress(state["img"], count, step + 1, total)
            if is_cancelled():
                pipe._interrupt = True
            return cbk

        if "callback_on_step_end" in sig:
            kw["callback_on_step_end"] = cb
            kw["callback_on_step_end_tensor_inputs"] = ["latents"]

        results = []
        out_dir = Path(job["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        torch.cuda.reset_peak_memory_stats()
        for i in range(count):
            if is_cancelled():
                break
            state["img"] = i
            seed = (seed0 + i) % 2_147_483_647
            kw["generator"] = torch.Generator("cpu").manual_seed(seed)
            on_progress(i, count, 0, steps)
            t0 = time.time()
            try:
                with torch.inference_mode():
                    out = self.pipe(**kw)
            except torch.cuda.OutOfMemoryError as e:
                self._recover()
                raise EngineError("显存不够了。可以：降低分辨率 / 减少参考图 / 在「设置」里把显存模式换成更省的档位。"
                                  f"\n({str(e).splitlines()[0][:200]})")
            if is_cancelled():
                break
            img = out.images[0]
            if img.mode == "RGBA" and not want_alpha:
                # 没要透明背景：模型偶尔在边角给出一点半透明，直接去掉透明通道；
                # 但如果大片透明（提示词里自己写了透明背景），就保留
                a = img.getchannel("A")
                transparent = sum(a.histogram()[:10]) / (img.width * img.height)
                if transparent < 0.02:
                    img = img.convert("RGB")
            dt = time.time() - t0
            name = f"{job.get('basename', time.strftime('%H%M%S'))}_{seed}.png"
            path = out_dir / name
            meta = {
                "app": "生图工坊", "model": self.model_dir.name, "pipeline": self.cls_name,
                "prompt": prompt, "negative": neg, "seed": seed, "steps": steps,
                "guidance": kw.get(gparam) if gparam else None, "width": img.width, "height": img.height,
                "refs": job.get("ref_names", []), "seconds": round(dt, 2), "mode": self.mode, "fp8": self.fp8,
            }
            info = PngImagePlugin.PngInfo()
            info.add_itxt("shengtu", json.dumps(meta, ensure_ascii=False))
            info.add_itxt("Software", "生图工坊")
            img.save(path, pnginfo=info)
            results.append({"path": str(path), "seed": seed, "seconds": dt, "width": img.width, "height": img.height,
                            "rgba": img.mode == "RGBA", "meta": meta,
                            "vram_peak": torch.cuda.max_memory_allocated()})
            yield_cb = job.get("_on_image")
            if yield_cb:
                yield_cb(results[-1])
        try:
            torch.cuda.empty_cache()     # 生成完把 PyTorch 缓存的显存还给系统（状态栏显示的才是真实占用）
            torch._C._host_emptyCache()
        except Exception:
            pass
        return results

    def _recover(self):
        gc.collect()
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass
        try:
            torch._C._host_emptyCache()  # 还掉 PyTorch 缓存的锁页内存
        except Exception:
            pass

    def unload(self):
        if self.pipe is not None:
            try:
                self.pipe.remove_all_hooks()
            except Exception:
                pass
            self.pipe = None
        self._recover()
