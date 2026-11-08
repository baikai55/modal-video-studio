# 前后端与 GPU 契约 v2

所有 API 以 `/api` 开头。除 health/login 外均需 HttpOnly 会话 Cookie。错误 JSON：`{"detail":"中文可读信息"}`。日期为 ISO8601 UTC。前端每 3 秒刷新未完成任务。

## 认证
- `GET /api/health` → `{status:"ok"}`（不得泄露配置）。
- `GET /api/auth/session` → `{authenticated:boolean}`。
- `POST /api/auth/login` JSON `{password:string}` → `{authenticated:true}`，设置 Cookie。
- `POST /api/auth/logout` → `{authenticated:false}`。

## 工作台
- `GET /api/status` → `{provider:"modal"|"fake", configured:boolean, model:string, gpu:string, max_concurrent:1, active_jobs:number, queued_jobs:number, output_bytes:number, message:string}`。configured 只表示后端所需配置存在，不代表 GPU 实测成功。
- `GET /api/presets` → `{presets:[{id:"preview"|"standard"|"hd",label:string,width:number,height:number,num_frames:number,fps:24,description:string}],model:string}`。H3 采用 17k+5 帧数网格，三档均为124帧（约5.2秒），preview=768x512、standard=960x544、hd=1344x768。

## 上传
- `POST /api/uploads` multipart `file` → `{id:string,url:string,width:number,height:number}`。只接收 PNG/JPEG/WebP，最大 10MiB，解码校验。
- `GET /api/uploads/{id}` → 登录保护的图片响应。

### 新增视频素材与类型

- `POST /api/uploads/video` multipart `file`：MP4/MOV/WebM，最多50MiB、约2–5.2秒；探针验证实际编码及尺寸，超长视频不静默裁剪。时间/帧数边界允许一帧元数据误差，规范文件硬限125帧。
- 服务端规范为H.264/yuv420p、24fps、可选AAC/32kHz/双声道音轨、最长边≤960、文件≤20MiB。原声可通过reference_video_use_audio开启参考，生成音轨仍由模型和提示词决定，不保证原话逐字保留。
- Upload响应保留`id,url,width,height`，新增`kind:"image"|"video",duration:number|null,fps:number|null,num_frames:number|null,has_audio:boolean`。图片接口仍为`POST /api/uploads`、10MiB上限。
- `GET /api/uploads/{id}`根据素材类型返回图片或MP4，均需登录，视频支持Range。返回错误不泄露探针原始日志、用户路径或凭据。

## 任务
- `POST /api/jobs` JSON `{prompt:string,preset_id:"preview"|"standard"|"hd",seed:number|null,input_id:string|null}` → Job，HTTP 201。prompt 1–2000 字符，seed 0–2147483647，最多排队 5 个。

新增可选字段：`mode:"text"|"image"|"keyframes"|"reference"|"motion"|"edit"`、`end_input_id:string|null`、`reference_image_ids:string[]`（最多4张）、`reference_video_id:string|null`、`reference_video_use_audio:boolean`（默认false）。

| mode | 素材约束 | 模型 |
|---|---|---|
| text | 无素材 | FL2VA |
| image | input_id为首图 | FL2VA |
| keyframes | input_id首图＋end_input_id尾图 | FL2VA |
| reference | 1–4张reference_image_ids，可选1段reference_video_id | Ref2VA |
| motion / edit | 1–4张reference_image_ids＋1段reference_video_id | Ref2VA |

旧请求省略mode时按input_id推断image或text；不匹配的输入、类型错误、不存在或重复的素材ID拒绝提交。参考图顺序对应`<Picture 1>`至`<Picture 4>`，视频对应`<Video 1>`；提示词保持用户原文，不隐式改写。开启声音参考需有带音轨的视频，仅适用于reference/motion/edit；音轨标签为`<Audio 1>`。Job返回`reference_video_has_audio`供沿用参数时选择声音，返回mode及全部素材字段（参考图为数组），旧记录迁移不改变用量历史。
- `GET /api/jobs?limit=30` → `{jobs:Job[]}`（最新在前）。
- `GET /api/jobs/{id}` → Job。
- `POST /api/jobs/{id}/cancel` → Job。排队任务可取消，运行任务明确返回不支持即时取消，避免承诺停止计费。
- `DELETE /api/jobs/{id}` → `{deleted:true}`，仅完成/失败/取消任务可删。
- `GET /api/jobs/{id}/video` → 登录保护的视频（支持 Range）。
- `GET /api/jobs/{id}/download` → 登录保护的附件 MP4。

Job 字段：`id,status,prompt,preset_id,seed,input_id,created_at,started_at,completed_at,width,height,num_frames,fps,error,video_url,download_url,metrics`。
status: queued / starting / running / succeeded / failed / cancelled。
metrics 为 null 或 `{generation_seconds?:number,total_seconds?:number,output_bytes?:number,startup_seconds?:number,other_seconds?:number,is_cold_start?:boolean,container_id?:string}`，不得伪装成本实测。generation_seconds 包含模型加载；startup_seconds 仅为本次 ComfyUI 进程启动。
输入种类由mode及素材字段决定；只有旧记录回退到input_id推断。video_url/download_url 未成功时为 null。

## Modal worker（由后端适配）

App 默认名 `modal-video-studio`；Volume 默认名 `modal-video-studio-outputs`。
Class `VideoWorker`，method `generate`：接收单个 dict，字段 `job_id,prompt,width,height,num_frames,fps,seed,image_base64?`。
v2补充`mode`、`end_image_base64?`、`reference_images_base64?:string[]`、`reference_video_base64?:string`、`reference_video_use_audio?:boolean`，匹配上述六种模式。旧无mode请求继续兼容。同一Worker按任务选择FL2VA或Ref2VA，Ref2VA使用`ref_image_size="match"`；固定官方20步基础分支，不因预览档静默改为Turbo。GPU再次验证上传素材与本地规范视频，拒绝文件路径和URL输入。
完成返回 `{output_path:string,metrics:{generation_seconds:number,total_seconds:number,output_bytes:number},resource_usage?:object}`；output_path 为输出 Volume 内的相对 `.mp4` 路径。
认证使用 `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`。当前 H3 公开权重无需 HF 凭据；如使用受限权重则通过 Modal Secret 提供。初次模型缓存用不占 GPU 的独立函数完成。
后端保存 `function_call.object_id`，使用 `modal.FunctionCall.from_id(...).get(timeout=0)` 查询，`modal.Volume.from_name(...).read_file(output_path)` 拉取文件。
GPU：默认L40S、4物理核CPU、64GiB系统内存；部署可显式选择A100-80GB与CPU请求。`resource_usage`为诊断采样，保存在Modal结果/日志中，网站不将其当作计费量；CPU为Linux逻辑CPU等效，内存含缓存，均非官方账单。`min_containers=0`、`max_containers=1`，空闲窗口合理压低；失败不自动重试。

## 余额与用量

`GET /api/usage` 为持久化项目用量估算；`GET /api/usage/billing` 为 Modal 公开 SDK 已入账账单。两个接口均需登录，完整字段、缓存和计量边界见 `USAGE_API.md`。

GPU运行时诊断可含resource_usage.configured_runtime（default/a100-resident）与comfy_runtime_flags（固定附加参数列表）；当前网站不将它们加入Job或计费指标。a100-resident只允许A100-80GB部署，对照使用新job_id。
