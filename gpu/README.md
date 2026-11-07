# H3 Modal worker

默认使用 **MiniMax H3 基础 FL2VA，Comfy-Org pruned INT8 ConvRot，20 步**。文生视频和单张首帧图生视频共用官方 `MiniMaxH3ImageToVideo` 核心节点，输出带模型生成音频的 H.264 MP4。这里调用本地权重，不调用 MiniMax/海螺生成 API。

截至 2026-11-08，已完成源码核对、32 项 GPU 模块离线测试、Modal 1.6.3 部署、远端镜像构建、CPU 模型缓存，以及 L40S 上的真实文生视频、标准档和高清档单图生视频。全项目 71 项离线测试通过（后端 39 项、GPU 模块 32 项），前端构建通过。第三条标准档与新增1344×768高清图生均通过动态验收；第二条几乎静止的结果保留为对比。高清本次工作流342.274秒、方法总耗时355.338秒，官方运行期显存采样39.54GiB，结束后缩容为零；FastH3 尚未实测。不把单次测量当成固定速度或每月产量承诺。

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

## 固定来源

- ComfyUI 0.44.0，commit `1332fabfcc507aa7c548cd5152071ed494c207e8`：
  <https://github.com/Comfy-Org/ComfyUI/tree/1332fabfcc507aa7c548cd5152071ed494c207e8>
- Comfy 官方 workflow_templates，commit `21d7cc4fb9afd983957f2d2d6b1d583860ccb40b`：
  <https://github.com/Comfy-Org/workflow_templates/tree/21d7cc4fb9afd983957f2d2d6b1d583860ccb40b>
- `templates/h3_base_api.json` 原样来自该 commit 的 `benchmarks/video_minimax_h3_t2v.json`，SHA256 `fd8ff2e893d010adb7e59ea0054477b08d6def2f82271d9dc310bda26d6545d7`。
- `templates/fasth3_api.json` 原样来自 `benchmarks/video_fastvideo_fasth3_t2v.json`，SHA256 `f865f526b53d5cc24753e54d53387a92158485cd586b794b547a2d9aeef3bd2b`。
- API 文件是官方已经导出的子图展开结果；图生视频的 `first_frame` 接法另与同版本 `templates/video_minimax_h3_i2v.json` 及核心节点源码核对。
- 上游模板许可保存在 `templates/LICENSE.upstream`。模型许可请见对应模型仓库；不能把模板的 MIT 许可当成模型许可。

`workflow.py` 验证原始模板 hash 后，仅写入用户输入、预设和输出名，并解析基础版的 `turbo=false` 路径、删除无用的 LoRA/开关节点。提示词原样传给模型，不添加本项目的额外内容过滤或自动改写。**这不构成对模型训练行为或所谓“无审查版”的保证。**

## 模型清单

默认仅从公开仓库 `Comfy-Org/MiniMax-H3` 下载这四个文件：

```text
diffusion_models/minimax_h3_fl2va_pruned_int8_convrot.safetensors
text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors
vae/minimax_h3_video_vae_int8_convrot.safetensors
vae/minimax_h3_audio_vae_fp32.safetensors
```

不下载 BF16 全仓、不下载 Ref2VA、不下载 Turbo LoRA。本次实际下载这四项合计 40,073,842,159 字节，即约 40.07 GB（37.32 GiB），权重位于 Modal Volume，没有占用网站服务器系统盘。

CPU 下载函数先把仓库 `main` 解析为具体 revision，整批文件固定到同一 revision；把 revision、预期大小、上游 LFS hash（若提供）写入 Volume 的 `model-manifest.json`。再次运行默认复用该 revision。`refresh=True` 才显式更新。完成前检查文件大小和 safetensors 头/数据区边界；没有谎称重新计算了整个大文件的 SHA256。

## L40S 与 NVFP4

L40S 是 Ada，**没有 Blackwell 的原生 NVFP4 矩阵运算能力**。这不意味着该 NVFP4 文本编码器文件一定不能使用：

- 固定 ComfyUI 的 `comfy/model_management.py::supports_nvfp4_compute` 对 compute capability major `<10` 返回 false。
- `comfy/ops.py::get_disabled_quant_formats` 禁用原生 NVFP4；`_load_quantized_module` 把该层设为 full-precision matmul，`MixedPrecisionOps` 使用量化权重的反量化结果计算。
- `comfy-kitchen` 具有 NVFP4 反量化实现。ComfyUI 固定依赖 `comfy-kitchen==0.2.41`。

除上述源码依据外，**本次已用这套量化文件在真实 L40S 上完成基础版文生视频与标准档单图生视频**。固定 Torch 2.14.0 / torchvision 0.29.0 的 CUDA 13.0 镜像已构建，实际 GPU 日志确认 Torch 2.14.0+cu130 与 ComfyUI 0.44.0 成功启动。第三条标准档单图视频的镜头推进效果已验证；可选 FastH3 尚未实测。尚未记录峰值显存/host RAM，不能据此推断更大参数的可行性。没有强制 lowvram，因为当前 ComfyUI 的 lowvram 可能把文本编码移到 CPU；使用默认动态显存管理，保留 2 GiB 显存余量。

## 部署与缓存

本机 PowerShell 7，在项目根目录执行。认证使用现有 Modal profile 或环境中的 `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET`，不要把凭据写进仓库。

```powershell
# Windows 终端固定 UTF-8，避免 Modal 输出触发 GBK 编码错误。
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
# 定义远端应用/镜像；部署本身不会调用 generate。
.\.venv\Scripts\python.exe -m modal deploy -m gpu.modal_app

# 首次下载；这是 CPU 函数，不启动 GPU。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::prepare_models

# CPU 检查缓存状态。
.\.venv\Scripts\python.exe -m modal run -m gpu.modal_app::model_status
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

GPU class `VideoWorker.generate` 接收 `docs/API.md` 的单个 dict，并返回输出 Volume 相对路径和测量指标。输入图片通过 base64 传递，经解码、EXIF 转向和 RGB 标准化；最长边超过 2048 时等比缩小，不支持 URL/文件路径输入。

三档均为 124 帧、24fps（约 5.17 秒）：preview 为 768×512，standard 为 960×544，hd 为 1344×768。宽高均按 32 像素对齐；高清档已完成一次L40S真实图生验收。H3 帧数网格为 `17k+5`，官方节点给出的训练时长区间约 124–362 帧，因此本项目不使用旧记录中的 97/121 帧，也不使用低于该区间的 107 帧。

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

## 成本边界与失败行为

- L40S ×1、8 CPU、64 GiB RAM；`min_containers=0`、`max_containers=1`、单输入并发，当前版本按用户要求设置 `scaledown_window=5`。已核对的 Modal SDK 允许 2–3600 秒；这个设置不保证恰好第 5 秒停止计费。
- 较短的空闲窗口减少保温等待，但后续任务更容易遇到冷启动。新任务按 5 秒计空闲预留，现有资源配置下约 $0.003945；历史任务仍保留当时的 60 秒预留和原估算费用。预留不是实际空闲账单，部署确认见 `docs/STATE.md`。
- GPU 启动、权重加载、推理、视频处理和缩容前空闲均可能计费；CPU 下载和存储也不是“全部免费”的承诺。
- 不自动重试生成。请求等待超时或 ComfyUI 异常会终止本容器 ComfyUI 子进程，以免调用端失败后仍隐藏生成。
- 已完成任务相同 ID/参数可取回原结果；同 ID 改参数会拒绝。不是跨服务的永久 exactly-once 保证。
- `startup_seconds` 只测 ComfyUI 进程启动，不含权重加载；`generation_seconds` 从提交 Comfy graph 到得到实际 MP4，包含模型首次加载；`total_seconds` 从 worker method 开始到完成本地处理，另包括 ComfyUI 初始化。**这些计时不包括 Modal 排队、镜像拉取，也不是账单时间/费用。**
- ComfyUI 只监听 `127.0.0.1:8188`，使用 `--offline`。浏览器/公网不能直接接触 ComfyUI。
- 结果写入独立输出 Volume 并 commit 后返回。站点后端取回 MP4；其删除操作是否同步删除远端 Volume 需另行管理，不应误以为本地删除自动清空远端。

## 验证

```powershell
python -m pytest tests/gpu -q
.\.venv\Scripts\python.exe -c "import gpu.modal_app; print('import ok')"
```

这些测试命令不下载权重、不调用 Modal GPU。CPU 镜像构建、公开模型下载、L40S 基础版文生与标准档单图生成流程、第三条单图视频的镜头运动、MP4 格式与音轨、网页播放下载及缩容已验证。FastH3、冷/热对比、真实故障恢复和逐任务精确账单成本不能标为已验证；一次动态验收也不代表所有提示词都能获得相同效果。
