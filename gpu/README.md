# H3 / Z-Image Modal worker

默认使用 **MiniMax H3 基础 FL2VA / Ref2VA，Comfy-Org pruned INT8 ConvRot，20 步**。文生、单张首帧图生和首尾帧使用官方 `MiniMaxH3ImageToVideo`；多图参考、动作迁移和视频编辑使用官方 `MiniMaxH3ReferenceToVideo`。输出带模型生成音频的 H.264 MP4。这里调用本地权重，不调用 MiniMax/海螺生成 API。

文生图使用通义开源 **Z-Image 基础版 BF16**，默认 30 步、CFG 4、`res_multistep` / `simple`、AuraFlow shift 3，负向描述默认为空。图片编辑接单图 img2img：LoadImage → ImageScale → VAEEncode → 原采样器，denoise 默认 0.55，不是多图指令编辑。两套生图模型可通过 `image_parameters` 修改步数、CFG、采样器与调度器；Z-Image 还接受负面提示词、shift，以及仅用于图片编辑的 denoise。H3-Image 默认 Euler/simple/6 步/CFG1，负向条件保持官方的零条件，没有温度或 img2img 重绘强度参数。参数范围及模型限制见 `docs/API.md`，没有自动重试生成。使用现有 ComfyUI 内置节点，提示词原样传入。两套生图模型接受服务端解析后的具体 width/height，自动、8 种比例、自定义尺寸规则见根目录 README；每条生成一张 PNG。真实生成、部署及显卡实测范围见 `docs/STATE.md`。[官方模型说明](https://huggingface.co/Tongyi-MAI/Z-Image) · [ComfyUI 官方工作流](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/image_z_image.json)

六种生成模式与可选原声参考已实现并上线。首尾帧、Ref2VA 两图＋视频＋配对声音各完成一条 768×512 真实 GPU 预览验收。2026-12-02追加L40S、H100各五种Ref2VA工作流的1344×768、243帧对照；声音相似度、每种参考模式的独立质量评估、新增竖屏/方形/1080p及15秒生成尚未验收。验收素材、成片观察及边界见 `docs/STATE.md`。

截至 2026-11-08，全项目 200 项离线测试通过（后端 61 项、GPU 模块 139 项），前端构建通过。已完成源码核对、Modal 1.6.3 部署、远端镜像构建、CPU 模型缓存，以及 L40S 上的真实文生、标准/高清单图生和上述两条新增模式预览。第三条标准档与 1344×768 高清图生通过动态验收；第二条几乎静止的结果保留为对比。相同高清输入的 A100 80GB / 8 核对照已完成，本次比原 L40S / 8 核更慢、估算更贵；4 核对照与最终部署状态见 `docs/STATE.md`。FastH3 尚未实测，不把单次测量当成固定速度或每月产量承诺。

## 已验证结果

2026-11-07，任务 `1772967ff3054a51ada8dc97972ba6b4`：

- H3 基础版，NVIDIA L40S，768×512、124 帧、24fps，视频时长约 5.167 秒。
- H.264 视频，AAC 32kHz 双声道音轨；已在真实网站完整播放并下载。
- `generation_seconds=97.433`，`total_seconds=131.267`。前者是 ComfyUI 工作流提交至成片的计时，包含实际发生的模型加载；后者是函数内总耗时，都不是精确账单时长。
- CPU 缓存四个模型文件，共 40.07 GB（37.32 GiB），固定 HF revision 为 `54472221d27c695fca9621b0c3ed52f06c4af707`。
- 首条完成后的只读检查确认 `VideoWorker.generate` 队列、运行输入和容器数均为零；应用容器列表为空，已实际缩容至零。后续调用会重新启动。

2026-11-08，第二条任务 `bb568b94c2a34a2d9435d0007a019c1e`：

- 标准档单图生视频，960×544、124 帧、24fps，时长约 5.167 秒，618,900 字节，H.264 视频与 AAC 音轨；站点成功取回成片。
- ComfyUI 服务启动 20.088 秒、工作流 136.045 秒、其它处理 0.779 秒、函数内总耗时 156.912 秒。服务启动不等于完整云容器冷启动，工作流包括模型加载。
- 按配置资源费率估算，已知计算费用为 $0.123804，另有空闲 60 秒预留 $0.047340；预留不是已发生的实际费用，最终消耗以 Modal 账单为准。
- 用户反馈与画面检查均显示成片几乎静止，不能把这条生成成功写成质量合格。工作流排查未发现锁帧错误，随后在第三条中沿用同图、同种子 `565535690`，改为明确向前推进的镜头描述。

2026-11-08，第三条任务 `e706322a32ef4388bee121244f3806f9`：

- 同图、同种子 `565535690`，960×544、124 帧、24fps，时长约 5.167 秒，2,080,156 字节，H.264 视频与 AAC 音轨；浏览器下载、登录保护和视频 Range 请求检查通过。
- ComfyUI 服务启动 11.495 秒、工作流 140.069 秒、其它处理 0.683 秒、函数内总耗时 152.247 秒。
- 已知计算费用估算 $0.120123，其中服务启动 $0.009070、工作流 $0.110514、其它处理 $0.000539；加上空闲 60 秒预留 $0.047340，合计估算 $0.167463。以上仍不是逐任务实际账单。
- 查看 0–5 秒的六张抽帧后，确认镜头明显向石桥推进：近处两侧门柱和灯笼移出，桥体逐渐变大，未出现首条同时亮灯的跳变。动态验收通过；清晰度仍受 768×512 原参考图和量化影响，不能保证细节完美。

2026-11-08，相同高清输入的 GPU 对照：沿用同一首图、提示词及种子，1344×768、124 帧、24fps，保留同一模型、20 步工作流及 64 GiB 主机内存。

| GPU / CPU 请求 | 工作流秒数 | 方法总秒数 | 按请求资源费率估算，含统一 5 秒空闲预留 |
|---|---:|---:|---:|
| L40S / 8 物理核 | 342.274 | 355.338 | $0.284307 |
| A100 80GB / 8 物理核 | 398.239 | 420.921 | $0.401123 |

这次 A100 对照的工作流及方法总耗时均增加，估算费用也更高；80 GB 显存容量不保证这套模型更快。表内为统一空闲预留口径后的比较，未改写 L40S 历史任务当时的 60 秒预留记录，也不是两条任务的官方实收。4 核实测结论由 `docs/STATE.md` 记录。

## 固定来源

- ComfyUI 0.44.0，commit `1332fabfcc507aa7c548cd5152071ed494c207e8`：
  <https://github.com/Comfy-Org/ComfyUI/tree/1332fabfcc507aa7c548cd5152071ed494c207e8>
- Comfy 官方 workflow_templates，commit `21d7cc4fb9afd983957f2d2d6b1d583860ccb40b`：
  <https://github.com/Comfy-Org/workflow_templates/tree/21d7cc4fb9afd983957f2d2d6b1d583860ccb40b>
- `templates/h3_base_api.json` 原样来自该 commit 的 `benchmarks/video_minimax_h3_t2v.json`，SHA256 `fd8ff2e893d010adb7e59ea0054477b08d6def2f82271d9dc310bda26d6545d7`。
- `templates/fasth3_api.json` 原样来自 `benchmarks/video_fastvideo_fasth3_t2v.json`，SHA256 `f865f526b53d5cc24753e54d53387a92158485cd586b794b547a2d9aeef3bd2b`。
- 固定 commit 未提供 R2V benchmark API 导出。`templates/h3_reference_source.json` 是 `templates/video_minimax_h3_r2v.json` 的原字节，SHA256 `0d8dd06afee5b348063817d6eed8b212720684eb3f09062601c826eb980cefeb`。
- `templates/export_reference.py` 按该官方平面模板的节点、widget 值和 links 可复现生成 `templates/h3_reference_api.json`，SHA256 `ba193f2d110e9c2bbb03dfbe3fbbcdaf5c246aa6542ff2197c6887aa5f7e2bd5`；不另造采样链路。运行 `python gpu/templates/export_reference.py` 可在本地重现并核对。
- API 文件是官方已经导出的子图展开结果；图生视频的 `first_frame` 接法另与同版本 `templates/video_minimax_h3_i2v.json` 及核心节点源码核对。
- 上游模板许可保存在 `templates/LICENSE.upstream`。模型许可请见对应模型仓库；不能把模板的 MIT 许可当成模型许可。

`workflow.py` 验证模板 hash 后，写入用户输入、预设和输出名。默认解析 FL2VA/Ref2VA 的非Turbo路径；仅显式选择Turbo时接入固定LoRA并改为4步，随后删除未使用节点。两套官方非Turbo模板均为20步、`res_multistep`、`simple`、`denoise=1`；R2V注释虽建议也可尝试其它scheduler，本项目保留其实际默认值。提示词原样传给模型，不添加本项目的额外内容过滤或自动改写。**这不构成对模型训练行为或所谓“无审查版”的保证。**

## 模型清单

默认仅从公开仓库 `Comfy-Org/MiniMax-H3` 下载这四个文件：

```text
diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors
text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
vae/minimax_h3_video_vae_int8_convrot.safetensors
vae/minimax_h3_audio_vae_fp32.safetensors
```

默认缓存仍为以上四项，不下载 BF16 全仓或 Turbo LoRA。此前实际下载四项合计 40,073,842,159 字节，即约 40.07 GB（37.32 GiB），权重位于 Modal Volume，没有占用网站服务器系统盘。

新增参考模式需显式调用 `prepare_models(include_reference=True)`，额外下载 `diffusion_models/minimax_h3_ref2va_pruned_int8_convrot.safetensors`。官方模板标注约 19.53 GB，实际字节数以 CPU 下载返回的 manifest 为准。它与 FL2VA 共用已有两套 VAE 和编码器；不会为每种参考模式重复下载模型。已有缓存继续固定在原 HF revision `54472221d27c695fca9621b0c3ed52f06c4af707`，不会因追加 Ref2VA 自动追随 main。

CPU 下载函数先把仓库 `main` 解析为具体 revision，整批文件固定到同一 revision；把 revision、预期大小、上游 LFS hash（若提供）写入 Volume 的 `model-manifest.json`。再次运行默认复用该 revision。`refresh=True` 才显式更新。完成前检查文件大小和 safetensors 头/数据区边界；没有谎称重新计算了整个大文件的 SHA256。

## L40S、A100 与量化模型

L40S 是 Ada，**没有 Blackwell 的原生 NVFP4 矩阵运算能力**。这不意味着该 NVFP4 文本编码器文件一定不能使用：

- 固定 ComfyUI 的 `comfy/model_management.py::supports_nvfp4_compute` 对 compute capability major `<10` 返回 false。
- `comfy/ops.py::get_disabled_quant_formats` 禁用原生 NVFP4；`_load_quantized_module` 把该层设为 full-precision matmul，`MixedPrecisionOps` 使用量化权重的反量化结果计算。
- `comfy-kitchen` 具有 NVFP4 反量化实现。ComfyUI 固定依赖 `comfy-kitchen==0.2.41`。

除上述源码依据外，**这套量化文件已在真实 L40S 与 A100 80GB 上生成视频，换用 A100 不需要先换模型**。A100 同样没有 Blackwell 的原生 NVFP4 矩阵运算能力。固定 Torch 2.14.0 / torchvision 0.29.0 的 CUDA 13.0 镜像已构建，实际 GPU 日志确认 Torch 2.14.0+cu130 与 ComfyUI 0.44.0 成功启动。L40S 高清运行期官方页面曾采样到 39.54 GiB 显存，不是连续峰值；新增容器主机内存遥测也不等于 GPU 显存或计费内存。不能据此推断更大参数的可行性。可选 FastH3 尚未实测。没有强制 lowvram，因为当前 ComfyUI 的 lowvram 可能把文本编码移到 CPU；使用默认动态显存管理，保留 2 GiB 显存余量。

## 部署与缓存

本机 PowerShell 7，在项目根目录执行。认证使用现有 Modal profile 或环境中的 `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET`，不要把凭据写进仓库。

```powershell
# Windows 终端固定 UTF-8，避免 Modal 输出触发 GBK 编码错误。
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
# 明确默认部署资源；最终验收与生效配置见 docs/STATE.md。
$env:MODAL_GPU_TYPE = 'L40S'
$env:MODAL_GPU_CPU_CORES = '4'
$env:MODAL_GPU_MEMORY_MIB = '65536'
# 定义远端应用/镜像；部署本身不会调用 generate。
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app

# 首次下载；这是 CPU 函数，不启动 GPU。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_models

# CPU 检查缓存状态。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::model_status

# CPU 追加 Ref2VA，保留现有固定 revision；不启动 GPU。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_models --include-reference
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::model_status --profile reference
```

公开模型默认不需要 HF token。如后续网络/访问确有需要，创建仅包含 `HF_TOKEN` 的 Modal Secret，并在部署命令的本地环境设置 `MODAL_HF_SECRET` 为该 Secret 名称；token 只传给 CPU 下载函数，GPU 镜像运行时强制 HF/Transformers 离线。

可配置的部署环境变量：

| 变量 | 默认值 |
|---|---|
| `MODAL_APP_NAME` | `modal-video-studio` |
| `MODAL_WEIGHTS_VOLUME` | `modal-video-studio-weights` |
| `MODAL_OUTPUT_VOLUME` | `modal-video-studio-outputs` |
| `MODAL_H3_PROFILE` | `base` |
| `MODAL_HF_SECRET` | 不启用 |
| `MODAL_SAGE_IMAGE_ID` | 空；加速工作流需填写已有 SageAttention 镜像 ID |

GPU class `VideoWorker.generate` 接收 `docs/API.md` 的单个 dict，并返回输出 Volume 相对路径和测量指标。输入图片通过 base64 传递，经解码、EXIF 转向和 RGB 标准化；最长边超过 2048 时等比缩小，不支持 URL/文件路径输入。

## Z-Image 模型缓存

在 Modal CPU 函数准备生图权重，Oracle 仅保存网站数据和结果。扩散模型与 VAE 来自公开 `Comfy-Org/z_image`，固定 revision `94d47a468ec820d29a5dc09d4642539d76d49542`。

- `split_files/diffusion_models/z_image_bf16.safetensors`
- `split_files/vae/ae.safetensors`

文本编码器使用社区 [BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1](https://huggingface.co/BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1) 的 BF16 `model.safetensors`，固定 revision `f3b6fc678771ca5a983c9dd4d5946f666c14c467`，保存为 `text_encoders/qwen_3_4b_z_image_abliterated_v1.safetensors`。它与原 Qwen3-4B 编码器的 398 个张量键、形状和精度一致，使用现有 `CLIPLoader`；Z-Image 扩散模型仍为基础版 BF16。

```powershell
# CPU 下载并校验 Z-Image 文件，保存在现有模型 Volume。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_image_models
```

生图使用 `mode="text-image"`、`workflow="z-image"`。该工作流接受 L40S 或 H100，不需要 SageAttention。它与 H3 共用现有 `VideoWorker` 和单执行器队列，切换模型时停止旧 ComfyUI 进程，再启动新进程。模型加载、排队及启动时间按真实任务记录。2026-12-09已完成一张L40S竖屏人像，工作流含权重加载36.588秒，worker方法60.120秒，H100及其余两档生图尚未实测。完整测量条件和费用口径见 `docs/STATE.md`。

生图链路原样传入提示词，不加载 Prompt Enhancer。社区编码器的减少拒绝表现由作者报告，不能当作本项目的生成效果实测或完全无审查保证。

## H3-Image 模型缓存与运行

扩散模型与 FP16 图片 VAE 使用公开 `Comfy-Org/MiniMax-H3-Image` 固定 revision `bacff39403ac8e4a4cb6e34d5a130455b3da3bf2`。条件编码器使用社区 [ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot](https://huggingface.co/ethanfel/Qwen3-VL-32B-Ultra-Heretic-H3-ComfyUI-INT8-ConvRot) 的 `qwen3vl_32b_h3_ultra_uncensored_heretic_int8_convrot.safetensors`，固定 revision `e8967f6a39ea5b4939a1aff81be3e8706490c0e8`。保留 H3 所需的 0–49 层与完整视觉编码器，所有模型权重键及形状与原编码器一致；新文件的 token embedding 使用 INT8。沿用现有 `CLIPLoader(type=minimax)`，不加载生成尾部或提示词增强器。三份文件合计 48.51 GB（约 45.2 GiB），文件大小不能直接视为推理峰值显存。

```powershell
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_image_models --workflow h3-image
```

`workflow="h3-image"` 仅支持 H100，文生图使用 `mode="text-image"`，图片参考与编辑使用 `mode="image-edit"`，最多 16 张参考图。默认 Euler / simple / 6 步 / CFG 1，可通过 `image_parameters` 调整；不加载提示词扩写模型，参考图按顺序对应 `<Picture 1>` 等标签。提供约 4 MP 和原生约 16 MP 的尺寸，具体见根目录 README。

原 H3 视频与 Z-Image 保留 ComfyUI `1332fabfcc507aa7c548cd5152071ed494c207e8`；H3-Image 使用独立目录中的 ComfyUI 0.45.0，固定 commit `989d93d0d968e704c589ce0146bb18c77f6b50cc`。同一 GPU 运行镜像包含两份源码，共用已有 Torch 与依赖；两版 requirements 仅工作流模板包版本不同，此处直接构建 API 图，无需新增模板包。仍使用同一个 `VideoWorker`，一次只启动一个 ComfyUI 进程，切模型时先停止原进程。

官方资料：[模型卡](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image)、[ComfyUI 教程](https://docs.comfy.org/tutorials/image/minimax/minimax-h3-image)、[许可](https://huggingface.co/MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE)。用户已确认有向朋友开放所需的书面授权。官方速度描述不代表本项目 H100 实测；当前验收范围以 `docs/STATE.md` 为准。

## 生图 LoRA

生图参数可勾选以下通用 LoRA 并调整强度，默认全部关闭。列表和强度作为 `image_parameters.loras` 保存、查看和沿用；使用已有 `LoraLoaderModelOnly`，只加载扩散模型补充权重，提示词原文保留。触发词需要用户自行写入画面描述。

| 模型 | LoRA | 触发词 | 勾选后的试用强度 |
| --- | --- | --- | --- |
| Z-Image | [写实增强](https://huggingface.co/suayptalha/Z-Image-Turbo-Realism-LoRA) | `Realism` | 0.6 |
| Z-Image | [手部优化](https://huggingface.co/o3oyilin/Z-Image-Hands-LoRA_V2) | 作者未提供 | 0.6 |
| Z-Image | [NSFW](https://huggingface.co/qqnyanddld/nsfw-z-image-lora) | 作者未提供 | 0.3 |
| H3-Image | [人像写实](https://huggingface.co/fal/MiniMax-H3-Realism-People-LoRA) | `r34l1sm` | 0.7 |
| H3-Image | [普通姿态迁移](https://huggingface.co/Z4z3/Minimax-H3-Image-Pose-Transfer-Lora) | 不需要 | 1.0 |
| H3-Image | [NSFW](https://huggingface.co/fdfsde/h3-image-lora-mirror) | 不需要 | 0.7 |

这些强度是本项目试用起点，不是本轮画质实测结论。Z 写实 LoRA 以 Turbo 训练；H3 人像写实以视频训练，其104个注意力投影键与形状均匹配图像底座，但生图效果尚未实测。Z 两份 LoRA 各240个投影通过固定 ComfyUI 的 Z-Image 映射核对；H3 姿态迁移200个投影匹配图像版。姿态迁移只支持图片编辑，至少两张图，图1放普通姿势参考，图2放目标人物。

两份解剖补全已生图实测。Z 的 NSFW Master 取 `qqnyanddld/nsfw-z-image-lora` 的 `lora-nsfw1.safetensors`（rank 128，NSFW 人体、私密细节与常见姿势一体），Turbo 训练权重在基础模型上 0.7 会使身体比例变形，0.3 比例正常、画质干净，为安全上限；与 Alex995647 镜像里的 `NSFW_master_ZIT_000017532.safetensors` 为同一文件（SHA256 相同）。H3 的私密解剖是 imb101 的 Female Anatomy v2（Civitai 3062815/3490230，208个投影，键结构与姿态迁移一致），经 `fdfsde/h3-image-lora-mirror` 直取，SHA256 与 Civitai 官方文件一致；0.7 出图锐利、比例正确，0.5 与 0.7 差异细微，两者皆可用；作者建议 16MP 最佳、8MP 为下限，本项目 H3 的 2K 预设约 4MP、4K 预设约 16.8MP，自定义 4K 约 8MP。

仓库、固定 revision、源文件名和字节数集中在 `gpu/image_workflow.py` 的 `IMAGE_LORAS`。现有 `prepare_image_models` CPU 函数按工作流准备底座与全部 LoRA，保存到已有模型 Volume 的 `models/loras/`，不拉取整个镜像库。生成只校验本任务选中的 LoRA，未选中时保持原工作流；参数限制见 `docs/API.md`。当前真实生成验收范围见 `docs/STATE.md`。

## 按任务选择显卡与加速工作流

网站当前提供L40S和H100。默认部署仍为L40S，H100任务由后端通过`VideoWorker.with_options(gpu="H100!", cpu=4, memory=65536)`选择，CPU/内存实际取网站配置。`MODAL_GPU_TYPE`仍只接受L40S或A100-80GB；不要把H100填入此部署变量。任务按网站单执行器依次提交。

`original`使用INT8/PyTorch/20步，GPU 侧仍是缺省工作流并继续服务历史任务，但网站不再把它列为新任务选项；`sage-int8`使用INT8/SageAttention/20步，支持全部六种模式，是新任务的默认选项。`sage-fp8`使用FP8/SageAttention/20步，`turbo-int8`和`turbo-fp8`使用对应精度、SageAttention及四步Turbo；后三种只支持reference/motion/edit。切换模型或工作流时重启同一worker内的ComfyUI进程。

启用 H3 加速选项需复用工作区中已有、与本项目固定ComfyUI/Torch版本匹配且已编译SageAttention的镜像。当前仓库通过镜像ID使用该环境，不包含SageAttention镜像的构建脚本。网站`.env`与Modal部署进程均须设置相同的`MODAL_SAGE_IMAGE_ID`，Modal CLI不会自动读取网站`.env`。未配置时 H3 视频没有可选工作流，GPU也会拒绝 H3 加速请求，Z-Image 独立提供。

```powershell
# 填写自己工作区已有的镜像 ID，然后重新部署定义。
$env:MODAL_SAGE_IMAGE_ID = '填写已有SageAttention镜像ID'
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app
# CPU函数准备Ref2VA、FP8和Turbo附加权重，不启动GPU。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_models --include-reference --include-accelerated
```

FP8文件为`diffusion_models/minimax_h3_ref2va_pruned_fp8_scaled.safetensors`，固定Comfy-Org revision `54472221d27c695fca9621b0c3ed52f06c4af707`。Turbo使用`minimax_h3_ref2v_turbo_4step_v1.0_768p_comfyui_bf16.safetensors`，固定lightx2v revision `30f485ed874aa44c8183348ad361c5eabad318da`，存于模型卷的`models/loras/`。只有显式的`--include-accelerated`才下载这两项；生成前按所选工作流检查所需文件，缺失时报错，不在GPU上自动下载。

## 生成模式与参考输入

六种视频模式共用 `job_id`、`prompt`、`width`、`height`、`num_frames`、`fps`、`seed`。`mode` 与媒体字段如下，旧请求未提供 `mode` 时，按是否存在 `image_base64` 推断为 `image` 或 `text`。生图字段另见上节和 `docs/API.md`。

| mode | 媒体字段 | 模型 |
|---|---|---|
| `text` | 无 | FL2VA |
| `image` | `image_base64`：首帧 | FL2VA |
| `keyframes` | `image_base64`：首帧；`end_image_base64`：尾帧，两者必需 | FL2VA |
| `reference` | `reference_images_base64`：1–4 张；可选 `reference_video_base64` | Ref2VA |
| `motion` | `reference_images_base64`：1–4 张；必需 `reference_video_base64` | Ref2VA |
| `edit` | `reference_images_base64`：1–4 张；必需 `reference_video_base64` | Ref2VA |

参考图片按列表顺序对应 `<Picture 1>` 至 `<Picture 4>`，参考视频对应 `<Video 1>`。提示词应说明每份素材用于人物外貌、动作、背景还是其它内容；GPU 不会代用户插入提示词。`motion` 与 `edit` 使用同一官方 Ref2VA 节点，效果由输入与用户指令共同决定，不保证精准换人、背景像素不变或完整还原每个动作。参考图采用 `ref_image_size="match"`，不用更昂贵的 `max`。

每张图片最多 10 MiB。视频需由后端规范成 MP4：单路 H.264、24fps、最长边不超过 960、2–约 5.2 秒、最多 125 帧、最多 20 MiB；最多可携带一路 AAC、32kHz、双声道音轨。GPU 再校验 base64、大小、MP4 文件头与 ffprobe 实际解码帧数/格式，读取媒体时仅允许本地 `file,pipe` 协议。时长 metadata 容许一帧误差，视频仍有 125 帧硬上限。

`reference_video_use_audio` 是可选布尔值，默认 `false`：视频即使带音轨，也仅使用画面。设为 `true` 时必须是带视频的 `reference`、`motion` 或 `edit` 模式，且 MP4 确实含上述规范音轨，否则明确报错。`GetVideoComponents` 的音频输出接入 `ref_video_audios.ref_video_audio_0`，与 `ref_videos.ref_video_0` 配对；提示词可用 `<Audio 1>` 指明声音参考。音轨会进入 Audio VAE 和生成模型，最终 MP4 使用模型生成的原生音频，**并非把原声直接复制进成片**。

官方 Ref2VA 节点会将参考视频向下裁至 `17k+5` 帧：例如 72 帧用 56 帧，125 帧用 124 帧；它会编码完整传入音轨，没有同步按视频帧网格裁音。这里保留官方行为。需要控制参考片段对应关系时，可在上传前将音画一起剪至 56/73/90/107/124 帧（约 2.33/3.04/3.75/4.46/5.17 秒）。输出时长可单独填写，参考视频上传上限仍保持约5.2秒。

正常 `MODAL_H3_PROFILE=base` 部署按任务模式选择 FL2VA 或 Ref2VA，无需另起 GPU 服务。跨 checkpoint 的相邻任务会在同一 GPU 容器内停止旧 Comfy 进程后启动新进程，释放上一套 Transformer；同模型热任务复用进程。切换会增加启动和加载时间，不能沿用已测 FL2VA 耗时估计 Ref2VA。

提供九档输出规格：横屏 preview 768×512、standard 960×544、hd 1344×768、fullhd 1920×1080；竖屏 portrait-preview 512×768、portrait-standard 544×960、portrait-hd 768×1344、portrait-fullhd 1080×1920；方形 square 768×768。均为24fps，时长可填写5–15秒整数，按`17k+5`向上对齐；默认5秒为124帧，10秒为243帧，15秒为362帧。GPU只接受这11个整数时长对应的帧数与九档输出分辨率。1080p先按32像素对齐生成1920×1088或1088×1920，编码前用固定ComfyUI版本内置的ImageCrop居中裁去多出的8像素；最终MP4按任务声明的1920×1080或1080×1920核验，其它档不经过裁剪。官方节点给出的训练时长区间约124–362帧，不使用低于该区间的107帧；新增尺寸和长片的GPU实测范围见docs/STATE.md。

## 可选 FastH3

FastH3 是显式的另一套部署配置，**不会因为前端选择预览画质而自动替换基础版**。

```powershell
# 先通过 CPU 下载附加的 FastVideo checkpoint。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_models --include-fast
# 明确选用时才重新部署，并同步后端展示的模型名称。
$env:MODAL_H3_PROFILE = 'fast'
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app
```

额外文件来自公开 `FastVideo/FastVideo-FastH3-Comfy`：
`diffusion_models/fastvideo_fasth3_8step_v2_pruned_int8_convrot.safetensors`。

固定官方 FastH3 模板说明其蒸馏范围是 t2va，本项目拒绝 FastH3 的图片输入。保留官方 V2 的 8 步、video/audio sigma shift 和 attention 节点，未声称它与基础版画质相同；这条可选路径也尚未 GPU 实测。

## GPU/CPU资源对照配置

GPU worker 的资源在部署时指定；默认部署示例采用 L40S、4 物理核 CPU 请求、65536 MiB 主机内存。4 核实测结论与最终生效配置见 `docs/STATE.md`。CPU 模型下载函数的资源独立，不受下面的 GPU worker 参数影响。

```powershell
$env:MODAL_GPU_TYPE = 'L40S'           # 只接受L40S或A100-80GB
$env:MODAL_GPU_CPU_CORES = '4'         # Modal物理核请求，允许0.125–32
$env:MODAL_GPU_MEMORY_MIB = '65536'     # 主机内存，允许16384–131072整数MiB
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app
```

A100 80GB / 8 核是已测备选：将 `MODAL_GPU_TYPE` 设为 `A100-80GB`、`MODAL_GPU_CPU_CORES` 设为 `8`，保留同一主机内存配置后重新部署。其本次高清耗时与费用高于原 L40S / 8 核，不作为默认配置。

变更资源不变更 checkpoint、精度、采样步数或 Comfy 参数。网站后端的 GPU 名称、CPU/内存请求及费率需同时匹配实际部署；历史用量保持原快照。对照测试使用相同素材/描述/种子，但必须给新任务 ID，已有任务 ID 仍返回原成片与原测量。

Modal 的 CPU 请求按物理核计算，是最低保证量；默认软限制为请求量加 16 物理核，CPU 与主机内存均按请求和实际使用中较高者收费。因此 4 核请求不是 4 核硬上限，降请求也不保证实际 CPU 费用减半。Modal 还会按 CPU 请求调整 `OMP_NUM_THREADS` 等库线程配置，是否影响速度需以同参数实测为准。官方规则见 [CPU、内存与计费配置](https://modal.com/docs/guide/resources)。

每个新执行的任务记录顶层`resource_usage`，保存在Modal结果记录中，并在日志输出`Container resource samples:`摘要。现有`metrics`计时合同不变。`cpu_seconds`为整个容器cgroup的累积CPU时间增量，`average_vcpus`是采样窗口的Linux逻辑CPU等效占用；它包含Comfy、ffmpeg等容器内进程，不能当作Modal物理核数或账单。`sampled_peak_vcpus`和`sampled_peak_memory_bytes`约每秒采一次，只是观察到的峰值，不是连续峰值。cgroup v2 的 `memory.current` 与 v1 的 `memory.usage_in_bytes` 都可包含文件缓存；v1 计数还是为效率维护的近似统计，详细拆分需读取 `memory.stat`。这些值不能直接等同于 GPU 显存、进程 RSS、Modal 页面 Used 或实际计费内存，也不能直接乘费率当作实收。

采样窗口从通过参数/重放检查后到保存结果前，覆盖输入处理、Comfy启动、推理和转封装，但不含平台容器启动、Volume提交和尾部清理。缺失计数器、无权限或CPU计数器重置时，不伪造为零占用；采样失败不阻止生成。实际费用仍以Modal官方平台计量为准。资源对照的完整记录及最终部署配置见 `docs/STATE.md`。

## 成本边界与失败行为

- 默认部署示例为 L40S ×1、4 物理核 CPU 请求、64 GiB RAM，按已核对费率 $1.95/GPU 小时、$0.0473/物理核小时、$0.008/GiB 小时计算，请求资源合计 $2.6512/小时。`min_containers=0`、`max_containers=1`、单输入并发，当前版本按用户要求设置 `scaledown_window=5`。已核对的 Modal SDK 允许 2–3600 秒；这个设置不保证恰好第 5 秒停止计费。最终部署确认见 `docs/STATE.md`。
- 较短的空闲窗口减少保温等待，但后续任务更容易遇到冷启动。按上述 L40S / 4 核 / 64 GiB 请求资源计算，5 秒空闲预留约 $0.003682；历史任务保留各自原资源费率、空闲预留和估算费用。预留不是实际空闲账单。
- GPU 启动、权重加载、推理、视频处理和缩容前空闲均可能计费；CPU 下载和存储也不是“全部免费”的承诺。
- 不自动重试生成。请求等待超时或 ComfyUI 异常会终止本容器 ComfyUI 子进程，以免调用端失败后仍隐藏生成。
- 已完成任务相同 ID/参数可取回原结果；指纹包含模式、全部图片、视频及声音参考开关，同 ID 改参数会拒绝。兼容旧 T2V/I2V 请求后来新增推断模式与默认关闭的声音开关。不是跨服务的永久 exactly-once 保证。
- 无论成功失败，临时首图、尾图、多参考图、参考视频和未完成的转封装文件都会清理；HTTP 超时会停止 Comfy 进程，不隐藏重试。
- `startup_seconds` 只测 ComfyUI 进程启动，不含权重加载。`generation_seconds` 从提交 Comfy graph 到得到实际 PNG 或 MP4，包含模型首次加载。`total_seconds` 从 worker method 开始到完成本地处理，另包括 ComfyUI 初始化。这些计时不包括 Modal 排队和镜像拉取，实际计费仍以官方账单为准。
- ComfyUI 只监听 `127.0.0.1:8188`，使用 `--offline`。浏览器/公网不能直接接触 ComfyUI。
- 结果写入独立输出 Volume 并 commit 后返回，站点后端取回 PNG 或 MP4。远端 Volume 文件清理由已有维护流程另行管理。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pytest tests/gpu -q
.\.venv\Scripts\python.exe -c "import gpu.modal_app; print('import ok')"
```

这些测试命令不下载权重、不调用 Modal GPU。新增模式的离线测试覆盖：六模式输入组合、固定官方模板可复现性、首尾帧和参考顺序、音轨配对、视频/音频边界、同版本 CPU 缓存、单容器切模型、重放与失败清理。真实媒体转码与两条新模式预览生成现已验收，详见docs/STATE.md；本地假Comfy/假media测试本身不等于模型生成通过。

此前 CPU 镜像构建、公开 FL2VA 模型下载、L40S 基础版文生与单图生成、第三条单图视频的镜头运动、MP4 格式与音轨、网页播放下载及缩容已验证。新增首尾帧与Ref2VA两图＋视频＋音轨参考已在768×512真实生成通过；参考高清、音轨相似度、FastH3、完整冷/热对比、真实故障恢复和逐任务精确账单成本尚未验证；一次动态验收也不代表所有提示词都能获得相同效果。

L40S4核同片已成功：工作流351.087秒、方法总372.639秒，含5秒预留估算$0.278110。生产最终采用L40S4核64GiB；单次测量相对历史8核省约2.18%，受启动波动影响，不作为普遍性能承诺。

## A100 显存驻留对照

`MODAL_H3_RUNTIME`默认`default`，保留原启动参数。仅在`MODAL_GPU_TYPE=A100-80GB`时可显式设为`a100-resident`，固定追加`--highvram`；不接受任意命令行参数。当前固定Comfy版本会由此关闭动态显存管理，优先完整加载并驻留扩散模型；文本编码器仍允许卸载至CPU，未启用`--gpu-only`。保留2GiB预留、现有INT8 ConvRot/NVFP4权重、采样20步和注意力实现。

```powershell
$env:MODAL_GPU_TYPE = 'A100-80GB'
$env:MODAL_GPU_CPU_CORES = '8'
$env:MODAL_GPU_MEMORY_MIB = '65536'
$env:MODAL_H3_RUNTIME = 'a100-resident'
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app
# 恢复L40S时同时将MODAL_H3_RUNTIME设回default。
```

`resource_usage.configured_runtime`及`comfy_runtime_flags`记录实际选择（后者只记录附加参数），不进入成本计量。重放旧任务仍返回原结果，不因运行时改变而重新生成；对照必须用新job_id。显存驻留不保证加速或没有OOM，具体结果见STATE。此次GPU模块139项离线测试通过。

解释限制：`Native ops / emulated ops`启动日志列出设备支持能力，并不是本次模型已执行的算子列表或性能剖析，不能据此断言A100慢在FP8。Comfy-Org模型说明推荐支持CUDA13.0时优先INT8 ConvRot；BF16权重更大不等于速度更快。

人物同输入对照现已完成：A100 default方法393.824秒、resident392.192秒，只有0.414%差异，不能宣称显著加速；两条输出MP4哈希完全相同。该选项作为显式实验配置保留，生产仍用L40S4核default。主机内存采样下降不等同于已降低账单，资源请求与收费边界见STATE。
