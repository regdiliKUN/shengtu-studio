"""逐步看加载 Qwen-Image-2.1（混合模式）时内核进程的提交内存（private）/工作集变化，找出谁占着内存。"""
import gc
import sys
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
P = psutil.Process()
M = sys.argv[2] if len(sys.argv) > 2 else "models/Qwen-Image-2.1"  # 用法：diag_memory.py pipeline <模型文件夹>


def mark(tag):
    gc.collect()
    mi = P.memory_info()
    print(f"{tag:34s} private {mi.private / 2**30:6.1f} GB   rss {mi.rss / 2**30:6.1f} GB", flush=True)


mark("start")
import torch  # noqa: E402
import diffusers  # noqa: E402
import transformers  # noqa: E402
mark("imports")
torch.cuda.init()
torch.zeros(1, device="cuda")
mark("cuda init")
bf16 = torch.bfloat16
tr = diffusers.QwenImage21Transformer2DModel.from_pretrained(M, subfolder="transformer", dtype=bf16, device_map="cuda")
mark("transformer -> cuda (device_map)")
vae = diffusers.AutoencoderKLQwenImage21.from_pretrained(M, subfolder="vae", dtype=bf16, device_map="cuda")
mark("vae -> cuda")
mode = sys.argv[1] if len(sys.argv) > 1 else "pipeline"
if mode == "pipeline":
    pipe = diffusers.QwenImage21Pipeline.from_pretrained(M, dtype=bf16, transformer=tr, vae=vae)
    te = pipe.text_encoder
else:
    te = transformers.Qwen3VLForConditionalGeneration.from_pretrained(M, subfolder="text_encoder", dtype=bf16)
mark(f"text_encoder on cpu ({mode})")
print("  te param pinned?", next(te.parameters()).is_pinned(), " storage type:",
      type(next(te.parameters()).untyped_storage()).__name__, flush=True)
t = time.time()
with torch.no_grad():
    for mod in te.modules():
        for k, p in list(mod._parameters.items()):
            if p is not None and p.device.type == "cpu" and not p.is_pinned():
                p.data = p.data.pin_memory()
        for k, b in list(mod._buffers.items()):
            if b is not None and b.device.type == "cpu" and not b.is_pinned():
                mod._buffers[k] = b.pin_memory()
mark(f"pinned in place ({time.time() - t:.1f}s)")
gc.collect()
mark("after gc")
time.sleep(2)
mark("after 2s")
