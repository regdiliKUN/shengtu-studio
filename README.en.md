[简体中文](README.md) | **English** | [日本語](README.ja.md)

<p align="center"><img src="app/assets/icon_256.png" width="128" alt="ShengTu Studio"></p>

<h1 align="center">ShengTu Studio</h1>

<p align="center">A local image-generation app for Windows: text, one or several reference images, 3D models, sketches, circled annotations… anything that describes the picture can go in.<br>
The image model is a <b>swappable kernel</b>: when a newer, stronger model comes out, download it into the model library and switch.</p>

<p align="center"><img src="docs/screenshot_main.png" alt="Main window"></p>

> **Note:** the interface is currently in **Chinese**. Prompts can be written in Chinese or English.

## What it does

- **Any kind of "description" works as input**
  - Text, in Chinese or English, with common templates (colour a clay model, three-view sheet, combine several images, change background, edit by annotation…)
  - One or more reference images: add with a button, drag into the window, or paste a screenshot with Ctrl+V; refer to them as "image 1", "image 2" in the prompt, and drag thumbnails to reorder
  - **3D model framing**: OBJ / STL / PLY / GLB / GLTF / OFF / 3MF; turn to the angle you want and capture a clay render, normal map, depth map or line art as reference; Y-up / Z-up is detected automatically
  - Sketch: draw freely on a blank canvas, with tablet pressure support
  - Annotation: double-click a reference image, circle what you want changed, then write "change the red-circled area to…"
- **Swappable kernel**
  - Kernel = a diffusers-format folder in the model library (anything with a `model_index.json`); switch any time from the drop-down at the top
  - Whether it accepts reference images, has a negative prompt, and what its guidance parameter is called are all detected from the pipeline; known models come with recommended parameters
  - Download in the model manager by entering the repository name: three sources (HuggingFace / hf-mirror / ModelScope), resumable, with SHA256 checks
  - When a new model is too new for diffusers to recognise, upgrade the kernel libraries in one click, and roll back in one click if something breaks
- **Automatic VRAM management**: if it fits, everything goes on the GPU; if not, the main model stays on the GPU and the text encoder streams from system memory; the VAE decodes whole or in large tiles depending on free VRAM, with no seams
- Generation history, one-click restore of a whole set of settings (prompt + reference images + size + seed), transparent-background PNG
- Optional: use a local Ollama to expand and polish prompts, translate to English, or write a description from an image
- Native exe launcher + desktop / Start menu shortcuts, with correct taskbar grouping

<p align="center"><img src="docs/screenshot_3d.png" width="760" alt="3D model framing"></p>

## Examples (text only)

<p align="center"><img src="docs/gallery.png" width="680" alt="Examples"></p>

## Tested kernels

| Model | Download size | Reference images | Speed (RTX 4090) | License |
|---|---|---|---|---|
| [Qwen/Qwen-Image-2.1](https://huggingface.co/Qwen/Qwen-Image-2.1) | 33 GB | Up to 10; supports annotation edits, transparent background, Chinese text | 1024² about 23 s; 2048² about 3.5 min | Qwen Research License (**non-commercial only**) |
| [black-forest-labs/FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | 16 GB | Up to 4 | 1024² about 1.5 s | Apache-2.0 |

The model manager's recommended list also includes Z-Image-Turbo, FLUX.2-klein-9B and FLUX.3 image klein (the last two require agreeing to the terms with a HuggingFace account and entering a token in Settings). Other diffusers-format models can also be dropped into the model library to try.

## Installation

Requires: Windows 10 / 11 64-bit; an NVIDIA GPU (FLUX.2-klein-4B needs about 16 GB VRAM; Qwen-Image-2.1 recommends 24 GB VRAM + 32 GB or more RAM); a recent NVIDIA driver (supporting CUDA 13.x). **No pre-installed Python needed.**

1. Download this repository (`git clone` or Download ZIP) and put it anywhere
2. Open PowerShell in the program folder and install the runtime (embedded Python 3.12 + PyTorch CUDA etc., about 4 GB):
   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\setup_runtime.ps1
   ```
3. Generate icons, build the launcher, and create desktop and Start menu shortcuts:
   ```powershell
   runtime\python.exe -X utf8 tools\build.py
   ```
4. Open "生图工坊" (ShengTu Studio) on the desktop → Model manager → download a model (FLUX.2-klein-4B is a good first try)
5. To pin to the taskbar: right-click the desktop icon → Pin to taskbar (newer Windows 10 versions don't allow programs to pin themselves)

The runtime and models are large. To put them on an SSD: add `-DataRoot D:\ShengTuData` in step 2, and change step 3 to
`D:\ShengTuData\runtime\python.exe -X utf8 tools\build.py --data-root D:\ShengTuData`; the program folder gets `runtime` and `models` directory links pointing there.

## Usage tips

- With reference material, refer to "image 1", "image 2" in the prompt — the number is the purple label at the top left of each thumbnail
- 3D framing: clay renders suit "colour it following the shape / make a finished image"; normal, depth and line art emphasise form and structure. Left or right drag to rotate, middle button or Alt+drag to pan, wheel to zoom
- Local edits: double-click a reference image to draw a red circle, and write "change the red-circled area to…, keep everything else the same"
- Try the composition at 1024 first; when you're happy, untick "random every time" to fix the seed, then switch to high resolution for the large image
- Generated images are in `outputs\<date>\`, with all parameters embedded in the PNG; right-click a history thumbnail and "load this one's settings" to restore everything in one click
- "Release VRAM" at the top closes the kernel process and gives back all VRAM and memory; it also releases automatically after 15 minutes idle (configurable in Settings)

## Structure

```
app/
  main.py                    UI entry point (PySide6, single instance)
  worker.py                  image kernel process (torch + diffusers), talks to the UI via JSON lines on stdin/stdout
  engine/registry.py         scans the model library: detects pipelines, checks file integrity, reads licenses
  engine/presets.py          recommended parameters for known pipelines, recommended download list
  engine/diffusers_engine.py loading, VRAM planning, generation, VAE decoding strategy
  downloader.py              HF / hf-mirror / ModelScope downloader (resume + SHA256)
  gui/                       main window, 3D framing, sketch/annotation, model manager, settings
tools/
  setup_runtime.ps1          installs the portable runtime
  build.py                   icons + exe launcher + shortcuts
  launcher/Launcher.cs       C# launcher source (shortcuts carry an AppUserModelID)
tests/                       end-to-end kernel, UI, 3D framing and other test scripts
```

The kernel process is separate from the UI: switching models or releasing VRAM just restarts the kernel process, fully returning VRAM and memory. An `engine.json` in a model folder can override the display name, default steps, maximum number of reference images, license notes, etc.

## Windows pitfalls (for developers)

- When a thread in a child process synchronously reads the stdin pipe, `import torch` in another thread hangs (GetFileType blocks) → the kernel reads commands from a private handle and points standard input to NUL
- With the `kernels` package installed, transformers inference tries to fetch "hub kernels" online, hanging for a long time offline → the kernel sets `USE_HUB_KERNELS=0`
- By default the NVIDIA driver silently borrows system memory when VRAM runs out (no OOM, very slow and memory-hungry) → set a cap with `torch.cuda.set_per_process_memory_fraction` so OOM is actually raised and fallback strategies take effect
- Qwen-Image-2.1's VAE decodes in 256-pixel tiles by default, leaving vertical seams → choose whole / 1024 / 768 / 512 tiles (with larger overlap) based on free VRAM
- diffusers group offloading makes an extra pinned-memory copy of CPU weights, which PyTorch also caches → pin in place first, then hand over to group offloading, so memory doesn't double
- Under WDDM, VRAM allocations count equally toward the process's "commit size", which looks alarming in Task Manager; the working set is the real usage
- Newer Windows 10 versions no longer allow programs to pin themselves to the taskbar

## License

The code is open source under the [GNU AGPL-3.0 License](LICENSE). Models are not included in this repository and follow their own licenses (e.g. Qwen-Image-2.1 is under the Qwen Research License, non-commercial only; FLUX.2-klein-4B is Apache-2.0). When using generated content, follow the license of the model used and local laws.
