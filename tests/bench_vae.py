"""Qwen-Image-2.1 VAE 解码显存/耗时基准：不分块 vs 不同分块大小（只加载 VAE）。"""
import time, sys, torch
from diffusers import AutoencoderKLQwenImage21
torch.cuda.set_per_process_memory_fraction(0.85)
# 用法：python bench_vae.py <Qwen-Image-2.1 模型文件夹>
vae = AutoencoderKLQwenImage21.from_pretrained(sys.argv[1], subfolder="vae", dtype=torch.bfloat16).to("cuda")
base = torch.cuda.memory_allocated()
print(f"VAE weights {base/2**30:.2f} GB", flush=True)
def run(W, H, tile):
    torch.cuda.empty_cache(); torch.cuda.reset_peak_memory_stats()
    z = torch.randn(1, 64, 1, H // 16, W // 16, device="cuda", dtype=torch.bfloat16)
    if tile:
        vae.enable_tiling(tile_sample_min_height=tile[0], tile_sample_min_width=tile[0], tile_sample_stride_height=tile[1], tile_sample_stride_width=tile[1])
    else:
        vae.use_tiling = False
    t = time.time()
    try:
        with torch.inference_mode():
            out = vae.decode(z, return_dict=False)[0]
        torch.cuda.synchronize()
        res = f"peak {(torch.cuda.max_memory_allocated()-base)/2**30:5.2f} GB  {time.time()-t:5.2f}s  out {tuple(out.shape)}"
    except torch.cuda.OutOfMemoryError:
        res = "OOM"
    print(f"{W}x{H} tile={tile}: {res}", flush=True)
for W, H in ((1024, 1024), (1184, 1584), (2048, 2048)):
    for tile in (None, (512, 384), (768, 576), (1024, 768)):
        run(W, H, tile)
