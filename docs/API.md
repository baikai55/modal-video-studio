# 前后端与 GPU 契约 v1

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

## 任务
- `POST /api/jobs` JSON `{prompt:string,preset_id:"preview"|"standard"|"hd",seed:number|null,input_id:string|null}` → Job，HTTP 201。prompt 1–2000 字符，seed 0–2147483647，最多排队 5 个。
- `GET /api/jobs?limit=30` → `{jobs:Job[]}`（最新在前）。
- `GET /api/jobs/{id}` → Job。
- `POST /api/jobs/{id}/cancel` → Job。排队任务可取消，运行任务明确返回不支持即时取消，避免承诺停止计费。
- `DELETE /api/jobs/{id}` → `{deleted:true}`，仅完成/失败/取消任务可删。
- `GET /api/jobs/{id}/video` → 登录保护的视频（支持 Range）。
- `GET /api/jobs/{id}/download` → 登录保护的附件 MP4。

Job 字段：`id,status,prompt,preset_id,seed,input_id,created_at,started_at,completed_at,width,height,num_frames,fps,error,video_url,download_url,metrics`。
status: queued / starting / running / succeeded / failed / cancelled。
metrics 为 null 或 `{generation_seconds?:number,total_seconds?:number,output_bytes?:number,startup_seconds?:number,other_seconds?:number,is_cold_start?:boolean,container_id?:string}`，不得伪装成本实测。generation_seconds 包含模型加载；startup_seconds 仅为本次 ComfyUI 进程启动。
输入种类由 input_id 推断，video_url/download_url 未成功时为 null。

## Modal worker（由后端适配）

App 默认名 `modal-video-studio`；Volume 默认名 `modal-video-studio-outputs`。
Class `VideoWorker`，method `generate`：接收单个 dict，字段 `job_id,prompt,width,height,num_frames,fps,seed,image_base64?`。
完成返回 `{output_path:string,metrics:{generation_seconds:number,total_seconds:number,output_bytes:number}}`；output_path 为输出 Volume 内的相对 `.mp4` 路径。
认证使用 `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`。当前 H3 公开权重无需 HF 凭据；如使用受限权重则通过 Modal Secret 提供。初次模型缓存用不占 GPU 的独立函数完成。
后端保存 `function_call.object_id`，使用 `modal.FunctionCall.from_id(...).get(timeout=0)` 查询，`modal.Volume.from_name(...).read_file(output_path)` 拉取文件。
GPU：L40S，`min_containers=0`、`max_containers=1`，空闲窗口合理压低；失败不自动重试。

## 余额与用量

`GET /api/usage` 为持久化项目用量估算；`GET /api/usage/billing` 为 Modal 公开 SDK 已入账账单。两个接口均需登录，完整字段、缓存和计量边界见 `USAGE_API.md`。
