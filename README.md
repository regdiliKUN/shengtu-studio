**简体中文** | [English](README.en.md) | [日本語](README.ja.md)

<p align="center"><img src="app/assets/icon_256.png" width="128" alt="生图工坊"></p>

<h1 align="center">生图工坊 · ShengTu Studio</h1>

<p align="center">Windows 本地生图软件：文字、单张/多张参考图、3D 模型、草图、圈画标注……只要能描述画面，放进去就能出图。<br>
生图模型是<b>可替换的内核</b>：有更新更强的模型，下载进模型库就能换。</p>

<p align="center"><img src="docs/screenshot_main.png" alt="主界面"></p>

## 能做什么

- **各种“描述”都能当输入**
  - 文字描述，中文英文都行，附常用模板（白模上色、三视图、多图组合、换背景、按标注修改……）
  - 单张或多张参考图：按钮添加、直接拖进窗口、Ctrl+V 粘贴截图；描述里用“图1”“图2”指代，拖动缩略图可调整顺序
  - **3D 模型取景**：OBJ / STL / PLY / GLB / GLTF / OFF / 3MF，转到想要的角度，截一张粘土图（白模）、法线图、深度图或线稿当参考；自动判断 Y / Z 轴朝上
  - 草图：白纸上随手画，支持数位板压感
  - 标注：双击参考图，在上面圈出要改的地方，再写“把红圈处改成……”
- **可替换的内核**
  - 内核 = 模型库里的一个 diffusers 格式文件夹（有 `model_index.json` 的都行），顶部下拉框随时切换
  - 能不能接参考图、有没有反向提示词、引导参数叫什么，都从管线自动识别；已知模型自带推荐参数
  - 模型管理里填仓库名就能下载：HuggingFace / hf-mirror / 魔搭三个源，断点续传，SHA256 校验
  - 新模型太新、diffusers 还不认识时，一键升级内核库，出问题一键回滚
- **显存自动管理**：放得下就全放显卡；放不下就主模型常驻显卡、文本编码器从内存流式传输；VAE 按剩余显存选择整张或大块解码，没有接缝
- 生成历史、一键还原整套设置（描述 + 参考图 + 尺寸 + 种子）、透明背景 PNG
- 可选：用本机 Ollama 扩写润色、翻译成英文、看图写描述
- 原生 exe 启动器 + 桌面 / 开始菜单快捷方式，任务栏分组正确

<p align="center"><img src="docs/screenshot_3d.png" width="760" alt="3D 模型取景"></p>

## 示例（纯文字生成）

<p align="center"><img src="docs/gallery.png" width="680" alt="示例"></p>

## 已实测的内核

| 模型 | 下载大小 | 参考图 | 速度（RTX 4090） | 许可 |
|---|---|---|---|---|
| [Qwen/Qwen-Image-2.1](https://huggingface.co/Qwen/Qwen-Image-2.1) | 33 GB | 最多 10 张；支持标注改图、透明背景、中文字 | 1024² 约 23 秒；2048² 约 3.5 分钟 | Qwen Research License（**仅非商用**） |
| [black-forest-labs/FLUX.2-klein-4B](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B) | 16 GB | 最多 4 张 | 1024² 约 1.5 秒 | Apache-2.0 |

模型管理里的推荐列表还有 Z-Image-Turbo、FLUX.2-klein-9B、FLUX.3 image klein（后两个需要 HuggingFace 账号同意协议并在设置里填 Token）。其它 diffusers 格式的模型也可以直接放进模型库试。

## 安装

需要：Windows 10 / 11 64 位；NVIDIA 显卡（FLUX.2-klein-4B 约 16 GB 显存；Qwen-Image-2.1 建议 24 GB 显存 + 32 GB 以上内存）；较新的 NVIDIA 驱动（支持 CUDA 13.x）。**不需要预先装 Python。**

1. 下载本仓库（`git clone` 或 Download ZIP），放到任意位置
2. 在程序目录打开 PowerShell，安装运行环境（嵌入版 Python 3.12 + PyTorch CUDA 等，约 4 GB）：
   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\setup_runtime.ps1
   ```
3. 生成图标、编译启动器、创建桌面和开始菜单快捷方式：
   ```powershell
   runtime\python.exe -X utf8 tools\build.py
   ```
4. 打开桌面上的「生图工坊」→ 模型管理 → 下载模型（建议先下 FLUX.2-klein-4B 试手）
5. 想固定到任务栏：右键桌面图标 → 固定到任务栏（Windows 10 新版本不允许程序自己固定）

运行环境和模型都很大，想放到固态盘：第 2 步加 `-DataRoot D:\ShengTuData`，第 3 步改成
`D:\ShengTuData\runtime\python.exe -X utf8 tools\build.py --data-root D:\ShengTuData`，程序目录里会建 `runtime`、`models` 两个目录链接指过去。

## 用法要点

- 有参考素材时，描述里用“图1”“图2”指代——编号就是缩略图左上角的紫色标签
- 3D 取景：粘土图适合“照着造型上色 / 出成品图”；法线、深度、线稿更强调形体结构。左键或右键拖动旋转，中键或 Alt+拖动平移，滚轮缩放
- 局部修改：双击参考图画红圈，描述写“把图中红圈处改成……，其它保持不变”
- 先用 1024 试构图，满意后取消“每次随机”固定种子，再换高清晰度出大图
- 生成的图在 `outputs\日期\`，PNG 里内嵌了全部参数；历史缩略图右键“载入这张的设置”可一键还原
- 顶部“释放显存”会关掉内核进程，显存和内存全部归还；空闲 15 分钟也会自动释放（设置里可改）

## 结构

```
app/
  main.py                    界面入口（PySide6，单实例）
  worker.py                  生图内核进程（torch + diffusers），与界面用 stdin/stdout JSON 行通信
  engine/registry.py         扫描模型库：识别管线、检查文件完整性、读许可
  engine/presets.py          已知管线的推荐参数、推荐下载清单
  engine/diffusers_engine.py 加载、显存规划、生成、VAE 解码策略
  downloader.py              HF / hf-mirror / 魔搭下载器（断点续传 + SHA256）
  gui/                       主窗口、3D 取景、草图标注、模型管理、设置
tools/
  setup_runtime.ps1          安装便携运行环境
  build.py                   图标 + exe 启动器 + 快捷方式
  launcher/Launcher.cs       C# 启动器源码（快捷方式带 AppUserModelID）
tests/                       内核端到端、界面、3D 取景等测试脚本
```

内核进程和界面分开：换模型、释放显存就是重启内核进程，显存和内存彻底归还。模型文件夹里放一个 `engine.json` 可以覆盖显示名、默认步数、最多参考图数、许可说明等。

## Windows 上踩过的坑（给开发者）

- 子进程里有线程同步读 stdin 管道时，另一个线程 `import torch` 会卡死（GetFileType 阻塞）→ 内核改用私有句柄读命令，标准输入指向 NUL
- 装了 `kernels` 包时 transformers 推理会尝试联网拉“hub 算子”，离线环境下会卡很久 → 内核设 `USE_HUB_KERNELS=0`
- NVIDIA 驱动默认在显存不够时偷偷借系统内存（不报 OOM，极慢且吃内存）→ 用 `torch.cuda.set_per_process_memory_fraction` 设上限，OOM 才会抛出、回退策略才生效
- Qwen-Image-2.1 的 VAE 默认 256 像素分块解码会留竖向接缝 → 按可用显存选整张 / 1024 / 768 / 512 分块（重叠更大）
- diffusers 分组卸载会给 CPU 权重额外复制一份锁页内存，PyTorch 还会缓存它 → 先原地锁页再交给分组卸载，内存不翻倍
- WDDM 下显存分配会等量计入进程“提交内存”，任务管理器里看着吓人，看工作集才是真实占用
- Windows 10 新版本已禁止程序自己固定到任务栏

## 许可

代码以 [GNU AGPL-3.0 License](LICENSE) 开源。模型不包含在本仓库，各自遵循自己的许可（例如 Qwen-Image-2.1 为 Qwen Research License，仅限非商用；FLUX.2-klein-4B 为 Apache-2.0）。使用生成内容请遵守所用模型的许可和当地法律。

---

**English** — ShengTu Studio is a local Windows image-generation app with a swappable model "kernel". Inputs: text, one or many reference images, 3D models (OBJ / STL / GLB … captured as clay, normal, depth or line-art views), sketches with pen pressure, and red-circle annotations. Any diffusers-format model folder works as a kernel; its capabilities are detected from the pipeline signature. It ships with a model manager (HuggingFace / hf-mirror / ModelScope downloads with resume and SHA256 checks), automatic VRAM planning, seam-free VAE decoding, history with one-click settings restore, and a native exe launcher. Tested with Qwen-Image-2.1 and FLUX.2-klein-4B on an RTX 4090. Code is AGPL-3.0; models keep their own licenses.
