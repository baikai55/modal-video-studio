# 前后端与 GPU 契约 v2

所有 API 以 `/api` 开头。除 health/session/login/logout 外均需 HttpOnly 会话 Cookie。错误 JSON：`{"detail":"中文可读信息"}`。日期为 ISO8601 UTC。前端每 3 秒刷新未完成任务。

## 认证
- `GET /api/health` → `{status:"ok"}`（不得泄露配置）。
- `GET /api/auth/session` → 未登录为 `{authenticated:false}`，已登录为 `{authenticated:true,role:"admin"|"guest",name:string}`。
- `POST /api/auth/login` JSON `{password:string}` 或 `{key:string}`，二者必须且只能提供一个 → `{authenticated:true,role:"admin"|"guest",name:string}`，设置 Cookie。管理员沿用原密码；朋友使用分享 Key。
- `POST /api/auth/logout` → `{authenticated:false}`。

## 分享 Key（仅管理员）

- `GET /api/share-keys` → `{keys:ShareKey[]}`，按创建时间倒序。
- `POST /api/share-keys` JSON `{name:string,key:string}` → ShareKey，HTTP 201。
- `PATCH /api/share-keys/{id}` JSON `{name?:string,key?:string,enabled?:boolean}` → ShareKey，至少修改一项。
- `DELETE /api/share-keys/{id}` → `{deleted:true}`。不存在时返回404；立即撤销已有会话，保留作品、素材和用量台账，作品与素材归管理员管理。重新创建相同 Key 使用新的归属ID，不能访问原身份的作品。
- ShareKey：`{id,name,enabled,created_at}`，不返回 Key 明文或摘要。备注去除首尾空白后不能为空，最多80字符；Key为4–128字符，不能包含空白，不能与其它 Key 重复。前端“随机生成”使用浏览器随机数生成16位十六进制 Key。
- Key使用摘要保存。修改 Key 或禁用会立即使该 Key 的既有会话失效；重新启用后仍需重新登录。修改备注/Key保留同一归属ID和历史作品。
- 管理员可管理全部作品与素材；朋友只访问、复用和管理所属 Key 的内容。跨 Key 的任务、素材、播放、下载、取消和删除请求返回404。任务归属由服务端会话确定，客户端不能指定。
- 旧任务和旧素材迁移后归管理员。全站仍共用现有单 GPU 队列及原有存储上限；禁用 Key 不取消已经提交的任务。

## 工作台
- `GET /api/status` → `{provider:"modal"|"fake", configured:boolean, model:string, gpu:string, max_concurrent:1, active_jobs:number, queued_jobs:number, output_bytes:number, message:string}`。configured 只表示后端所需配置存在，不代表 GPU 实测成功。任务数量为共享队列统计，output_bytes为当前身份可见作品的总大小。
- `GET /api/presets` → `{presets:[{id:string,label:string,width:number,height:number,num_frames:number,fps:24,description:string}],image_presets:Preset[],h3_image_presets:Preset[],image_size_options:Record<string,ImageSizeOptions>,model:string,workflows:[{id,label,modes:string[]}],gpus:string[],default_gpu:string}`。presets 提供下表九档视频规格。预设num_frames为默认5秒对应的124帧，任务时长可填写5–15秒整数，实际帧数按17k+5向上对齐，例如10秒为243帧（约10.13秒）、15秒为362帧（约15.08秒）。两套图片规格每项字段与视频规格相同，num_frames/fps 均为1。

`image_presets` 与 `h3_image_presets` 各保留 11 档旧图片预设，num_frames/fps=1。新增 `image_size_options`，键为 z-image / h3-image，每项返回 `{alignment,min_pixels,max_pixels,max_side,max_ratio,default_size,levels:string[],ratios:string[],sizes:Record<level,Record<ratio,{width,height}>>}`。网页图片尺寸使用自动、按比例、自定义，视频仍使用下面九档预设。

`image_parameter_options` 同样以 z-image / h3-image 为键，各项返回 `{defaults:Record<"text-image"|"image-edit",ImageParameters>,samplers:string[],schedulers:string[],limits:Record<parameter,{min,max,step}>}`。默认值、可选项和范围由共享图片模块提供，网页按模型与模式显示实际可用参数。

尺寸限制：Z-Image 按 16 网格、总像素 262,144–4,194,304；H3-Image 按 32 网格、总像素 262,144–16,809,984。最长边 8192，最大宽高比 3:1。比例表参考 GPT Image Playground 的 8 种比例，Z 支持 1K/2K，H3 支持 1K/2K/4K；H3 实际宽高按最近的 32 倍数规整，半格向上。完整规则见 README。

| preset_id | 输出尺寸 |
| --- | --- |
| preview | 768×512 |
| standard | 960×544 |
| hd | 1344×768 |
| fullhd | 1920×1080 |
| portrait-preview | 512×768 |
| portrait-standard | 544×960 |
| portrait-hd | 768×1344 |
| portrait-fullhd | 1080×1920 |
| square | 768×768 |

1080p 档先按 H3 的 32 像素网格生成 1920×1088 或 1088×1920，编码前用已有 ImageCrop 节点居中裁去多出的 8 像素。任务保存与成片尺寸均为上表中的标准 1080p，音轨、帧数和帧率沿用原工作流。

网页按横屏、竖屏、方形三个 Tab 展示规格，分别为四档、四档和一档；规格卡片为两列，方形单卡占满一行。所选规格决定当前 Tab，沿用作品参数时同步恢复方向。

H3 工作流中，`original`为INT8/PyTorch/20步，不再出现在 `/api/presets` 的视频选项里，但仍被接受、作为 GPU 缺省并继续服务全部历史任务；`sage-int8`为INT8/SageAttention/20步，支持全部六种视频生成方式，是新任务的默认选项。`sage-fp8`为FP8/SageAttention/20步，`turbo-int8`与`turbo-fp8`为对应精度的SageAttention/四步Turbo，后三种仅支持reference/motion/edit。H3 加速选项需要已配置`MODAL_SAGE_IMAGE_ID`，只接受L40S或H100。生图工作流 `z-image` 使用 Z-Image 基础 BF16，默认30步，支持 text-image/image-edit，编辑为单图重绘、默认denoise=0.55，接受 L40S 或 H100；`h3-image` 使用 INT8 ConvRot，默认Euler/simple/6步/CFG1，支持 text-image/image-edit，仅接受 H100。生图采样参数可按下文修改。网页按生图/视频类型显示各自工作流，视频列表按当前生成方式和显卡禁用不适用项。已有选择不适用时保留该选择并明确提示重新选择。

网页选项名称后追加用户确认的质量/速度备注：Sage INT8 与 Sage FP8 为“质量较高 · 速度中等”，两种四步 Turbo 为“质量较低 · 速度快”。不适用时把“需参考模式”并入同一括号。备注仅用于前端选择，不改变 API 标签、工作流 ID 或保存的任务参数；质量和速度为现有样片的相对描述，FP8 与 INT8 的具体快慢随显卡变化。沿用 `original` 历史作品时，前端自动换用当前默认工作流并在提示中说明。

## 上传
- `POST /api/uploads` multipart `file` → `{id:string,url:string,width:number,height:number}`。只接收 PNG/JPEG/WebP，最大 10MiB，解码校验。
- `GET /api/uploads/{id}` → 登录保护的图片响应。
- `GET /api/uploads/unused` 返回当前身份拥有、没有任何任务引用的素材 `{uploads:[{id,kind,width,height,bytes,created_at}]}`。清理窗口另行隐藏本页草稿使用的素材。
- `DELETE /api/uploads/{id}` 手动删除本人闲置素材。同一事务内检查归属和所有任务的引用。素材已被引用返回 409，其他身份或不存在返回 404。全站上传素材共用 3 GiB，作品另有 3 GiB，两项均按落盘字节数计算。

### 新增视频素材与类型

- `POST /api/uploads/video` multipart `file`：MP4/MOV/WebM，最多50MiB、约2–5.2秒；探针验证实际编码及尺寸，超长视频不静默裁剪。时间/帧数边界允许一帧元数据误差，规范文件硬限125帧。
- 服务端规范为H.264/yuv420p、24fps、可选AAC/32kHz/双声道音轨、最长边≤960、文件≤20MiB。原声可通过reference_video_use_audio开启参考，生成音轨仍由模型和提示词决定，不保证原话逐字保留。
- Upload响应保留`id,url,width,height`，新增`kind:"image"|"video",duration:number|null,fps:number|null,num_frames:number|null,has_audio:boolean`。图片接口仍为`POST /api/uploads`、10MiB上限。
- `GET /api/uploads/{id}`根据素材类型返回图片或MP4，均需登录，视频支持Range。返回错误不泄露探针原始日志、用户路径或凭据。

## 任务
- 视频任务通过 `POST /api/jobs` JSON `{prompt:string,preset_id:string,duration_seconds?:integer,seed:number|null,input_id:string|null}` 创建，返回 Job，HTTP 201。视频 preset_id 必须是上表九个视频 ID 之一。duration_seconds默认5，必须为5–15之间的JSON整数，拒绝小数、字符串、布尔值及越界值。根据填写值计算并保存实际num_frames，历史任务保持原帧数，沿用参数按已保存帧数恢复原整数时长。图片与视频任务的 prompt 均为 1–5000 字符，任务 JSON 请求体最多 128 KiB；seed 0–2147483647，最多排队 5 个。

新增可选字段包括 `mode:"text"|"image"|"keyframes"|"reference"|"motion"|"edit"|"text-image"|"image-edit"`、`end_input_id:string|null`、`reference_image_ids:string[]`（Z 图片编辑恰好 1 张，H3 图片编辑 1–16 张，视频最多 4 张）、`reference_video_id:string|null`、`reference_video_use_audio:boolean`（默认false）。

文生图提交 `{prompt,preset_id:string,seed,mode:"text-image",workflow:"z-image"|"h3-image",gpu}`。preset_id 可为旧固定 ID、`image-auto` 或 `image-custom`。`image-custom` 必须另传 `width` / `height` JSON 整数，按模型校验；其它 preset 不接受实际宽高。文生图不传视频时长或素材字段，拒绝带入素材及非默认视频时长。任务保存在同一队列中，num_frames/fps 为1，输出类型由 mode 确定。

生图请求可另传 `image_parameters` 对象。两套模型均支持 `steps`（1–100 的 JSON 整数）、`cfg`（0–100）、`sampler_name` 与 `scheduler`（来自规格接口的固定版本 ComfyUI 选项）。Z-Image 还支持 `shift`（0–100）、`negative_prompt`（最多 2000 字符文本），且仅 image-edit 接受 `denoise`（0–1）。拒绝字符串数字、布尔值、非有限值、未知字段及模型/模式不支持的参数，返回 422；视频请求不能带入该对象。省略对象或其中字段时采用对应模型与模式的明确默认值：Z 为 30/CFG4/res_multistep/simple/shift3/空负面提示词，编辑 denoise=0.55；H3 为 6/CFG1/euler/simple。H3 负向条件仍为零条件，去噪强度固定1，不接受负面提示词、shift或denoise；两套流程均没有temperature参数。

`image_parameters.loras` 可提交 `[{id:string,strength:number}]`，省略或空列表表示不启用 LoRA。每项必须且仅包含这两个字段，强度为 0–2 的有限 JSON 数字；拒绝未知 ID、重复选择、字符串数字、布尔值、模型或模式不匹配。目录由 `/api/presets` 的 `image_parameter_options[workflow].loras` 提供，包含名称、说明、触发词、试用强度、支持模式和最少参考图数；强度范围在 `lora_strength_limits`。Z 可选 `z-realism`（写实增强）、`z-hands`（手部优化）与 `z-nsfw-master`（NSFW）；H3 可选 `h3-people-realism`（人像写实）、`h3-anatomy`（NSFW）与仅 image-edit 的 `h3-pose-transfer`（普通姿态迁移，至少两张图，图1姿势、图2目标人物）。触发词由用户自行写入画面描述，不自动改写提示词。

```json
{"image_parameters":{"loras":[{"id":"z-realism","strength":0.6},{"id":"z-hands","strength":0.6}]}}
```

LoRA 列表和强度保存在既有 `jobs.image_parameters` JSON 中，详情与沿用读取同一份值，不新增数据库字段。旧任务的参数对象缺少 `loras` 时不会追加该字段，保持原 worker 参数指纹。

`POST /api/jobs` 请求体上限为 64 KiB，包含分块请求，容纳同时达到字符上限的正负提示词及 JSON Unicode 转义；各字段的校验范围保持上述限制。

创建时将完整生图参数作为 JSON 保存到新增的 `jobs.image_parameters` 可空 TEXT 字段，详情与沿用参数使用同一份值。旧记录保持该字段 NULL，图片响应根据当时固定工作流返回准确默认值；旧队列传参仍省略该字段，保留已完成任务的参数指纹。

`image-auto` 文生图返回模型推荐方形；编辑时服务端在校验图 1 的归属、类型与文件后读取保存宽高，Z-Image 沿用宽高并在超出最大总像素时等比缩小，按 16 网格向下规整；H3-Image 把短边限制到 1024–2048 并按 32 网格规整。解析后的实际 width/height 保存到现有 jobs 字段，GPU 不接收自动或比例标识。无效比例或像素范围返回 422，不自动重试。

图片编辑使用 `mode:"image-edit"`，其它字段与文生图相同。Z-Image 需要 1 张图，使用 LoadImage → ImageScale（bicubic、居中裁剪）→ VAEEncode → 原采样器的 img2img 流程；H3-Image 需要 1–16 张图，保留官方 conditioning 编辑接线。两者禁止首尾帧、视频、声音或非默认视频时长。H3-Image 不要求 SageAttention 镜像，且拒绝 L40S。

每条任务还可指定`gpu:string`与`workflow:string`。省略时使用部署的默认显卡及`original`；显卡必须在`/api/presets`返回的gpus中，工作流须符合上面的模式/显卡限制，不支持的组合返回422。任务保存提交时选定的显卡与工作流，沿用参数会恢复这两个选择。

| mode | 素材约束 | 模型 |
|---|---|---|
| text | 无素材 | FL2VA |
| image | input_id为首图 | FL2VA |
| keyframes | input_id首图＋end_input_id尾图 | FL2VA |
| reference | 1–4张reference_image_ids，可选1段reference_video_id | Ref2VA |
| motion / edit | 1–4张reference_image_ids＋1段reference_video_id | Ref2VA |
| text-image | 无素材，workflow 为 z-image 或 h3-image | Z-Image / H3-Image |
| image-edit | Z-Image 恰好 1 张图，L40S/H100；H3-Image 1–16 张图，H100 | Z-Image / H3-Image |

旧请求省略mode时按input_id推断image或text；不匹配的输入、类型错误、不存在或重复的素材ID拒绝提交。视频参考图顺序对应`<Picture 1>`至`<Picture 4>`，图片编辑对应`<Picture 1>`至`<Picture 16>`，视频对应`<Video 1>`；提示词保持用户原文，不隐式改写。开启声音参考需有带音轨的视频，仅适用于reference/motion/edit；音轨标签为`<Audio 1>`。Job返回`reference_video_has_audio`供沿用参数时选择声音，返回mode及全部素材字段（参考图为数组），旧记录迁移不改变用量历史。
- `GET /api/jobs?limit=30&before=...` 返回 `{jobs:Job[],next_cursor:string|null}`。第一页省略 before，下一页传入上次返回的游标。按创建时间和任务 ID 倒序，每次最多 100 条。朋友仅看到所属 Key 的记录。
- `GET /api/jobs/{id}` → Job。
- `POST /api/jobs/{id}/recover` 对有远端调用编号的失败任务返回 202 和 Job，状态为 `recovering`。单执行器按原任务 ID 从 Modal 输出卷读取记录和对应 PNG 或 MP4。历史任务同样适用。状态不符返回 409，跨身份返回 404。Job 的 `can_recover` 表示可以尝试取回，卷内是否有结果文件以实际读取为准。
- `POST /api/jobs/{id}/cancel` → Job。排队任务可取消，运行任务明确返回不支持即时取消，避免承诺停止计费。
- `DELETE /api/jobs/{id}` → `{deleted:true}`，仅完成/失败/取消任务可删。
- `GET /api/jobs/{id}/video` → 登录保护的视频（支持 Range）。
- `GET /api/jobs/{id}/image` → 登录保护的 PNG 图片。
- `GET /api/jobs/{id}/download` → 登录保护的附件 PNG 或 MP4，文件类型与原任务一致。
- `POST /api/jobs/{id}/use-as-input` → Upload，HTTP 201。仅允许访问已成功的图片作品，复制并规范为当前登录者拥有的独立图片素材，计入上传配额。前端按所选用途进入对应表单，用户填写描述再提交。后续删除原图片作品不会删除这份素材。

图片与视频的内联媒体响应使用 `Cache-Control: private, no-cache, must-revalidate`，仅允许浏览器私有缓存。复用前仍检查登录、作品权限、状态和文件存在性，再按 ETag 或 Last-Modified 验证，未变化返回无文件正文的 304。视频未缓存的范围仍由 Range 请求读取。其它 API 和附件下载继续使用 no-store。

该复制接口适用于两套模型的文生图和图片编辑作品。前端按用户点击的“作视频参考”“作首帧”或“编辑图片”，分别将返回的素材放入 reference 的 reference_image_ids、image 的 input_id、或 image-edit 的 reference_image_ids。均清空描述等待手动提交；图片编辑默认沿用原图片工作流，使用自动尺寸，可切换 Z-Image / H3-Image。H3-Image 使用 H100，Z-Image 可使用 L40S / H100。

详情图片可打开大图浮层，复用已登录的 image URL；电脑滚轮与手机双指缩放（适应窗口的 1–8 倍）、放大后拖动，Esc 或关闭按钮返回详情，不新增图片接口。

Job 字段：`id,owner_name,status,prompt,preset_id,seed,input_id,created_at,started_at,completed_at,width,height,num_frames,fps,error,video_url,download_url,metrics,gpu,workflow,workflow_label,is_benchmark`。owner_name为所属 Key 的当前备注，管理员作品为“管理员”。workflow_label为工作流的显示名称；is_benchmark标识已导入的实测对照，不能由任务创建请求指定。旧任务显卡从原用量台账补齐，工作流为original，原计价快照保留。
status: queued / starting / running / recovering / succeeded / failed / cancelled。
metrics 为 null 或 `{generation_seconds?:number,total_seconds?:number,output_bytes?:number,startup_seconds?:number,other_seconds?:number,is_cold_start?:boolean,container_id?:string}`，不得伪装成本实测。generation_seconds 包含模型加载；startup_seconds 仅为本次 ComfyUI 进程启动。
Job 新增 `output_type:"image"|"video"`、`image_url:string|null` 和 `image_parameters:ImageParameters|null`。图片任务返回完整采样参数，视频为null。成功的图片任务提供 image_url，video_url 为 null。成功的视频任务提供 video_url，image_url 为 null。两类成功任务均提供 download_url，未成功时三个 URL 均为 null。model 按工作流与模式返回 Z-Image、MiniMax H3-Image 或原有 H3 视频模型名称。输入种类由 mode 及素材字段决定，旧记录按原有规则推断。

## Modal worker（由后端适配）

App 默认名 `modal-video-studio`；Volume 默认名 `modal-video-studio-outputs`。
Class `VideoWorker`，method `generate`：接收单个 dict，字段 `job_id,prompt,width,height,num_frames,fps,seed,image_base64?`。
v2补充`mode`、`end_image_base64?`、`reference_images_base64?:string[]`、`reference_video_base64?:string`、`reference_video_use_audio?:boolean`，匹配上述六种模式。另支持显式`gpu`与`workflow`；后端按每条任务选择L40S或H100，沿用现有单执行器队列。旧无mode请求继续兼容。同一Worker按任务选择FL2VA或Ref2VA，Ref2VA使用`ref_image_size="match"`；默认官方20步基础分支，只有显式选择Turbo才使用固定四步LoRA。GPU再次验证上传素材与本地规范视频，拒绝文件路径和URL输入。
生图调用同一个 `VideoWorker.generate`，字段为 `job_id,prompt,width,height,seed,mode:"text-image",workflow:"z-image"|"h3-image",gpu?`。参数再次校验，生成 PNG；H3-Image 必须显式提供 gpu="H100"。切换图片与视频模型时，在同一容器停止旧 ComfyUI 进程并启动所需模型。

图片调用新增可选 `image_parameters`，沿用与网站相同的模型/模式校验和默认值。参数直接进入既有 KSampler、Z 的 ModelSamplingAuraFlow 与负面文本编码节点；H3 保留官方参考图 conditioning。选中的 LoRA 通过内置 `LoraLoaderModelOnly` 顺序加载，只作用于扩散模型，Z 的采样偏移接线保留。GPU 仅校验本任务选中的 LoRA 文件，不在生成时下载权重。任务指纹包含显式提交的完整参数，不同参数不能复用同一任务 ID。

H3-Image 使用同一方法，`mode="text-image"|"image-edit"`、`workflow="h3-image"`、`gpu="H100"`，图片编辑增加 `reference_images_base64:string[]`（1–16 张，顺序保持）。同一运行镜像保留原 ComfyUI，并包含 H3-Image 专用的固定 0.45.0 源码目录，按任务只启动一个进程。输出、恢复取回、访问权限及用量计价沿用图片合同，model 返回 MiniMax H3-Image。
完成返回 `{output_path:string,metrics:{generation_seconds:number,total_seconds:number,output_bytes:number},resource_usage?:object}`，output_path 为输出 Volume 内的 `{job_id}.png` 或 `{job_id}.mp4`。
认证使用 `MODAL_TOKEN_ID`/`MODAL_TOKEN_SECRET`。当前 H3 公开权重无需 HF 凭据；如使用受限权重则通过 Modal Secret 提供。初次模型缓存用不占 GPU 的独立函数完成。
后端保存 `function_call.object_id`，使用 `modal.FunctionCall.from_id(...).get(timeout=0)` 查询，`modal.Volume.from_name(...).read_file(output_path)` 拉取文件。
GPU：默认L40S、4物理核CPU、64GiB系统内存；H100任务通过`with_options(gpu="H100!")`选择，CPU/内存取网站配置。默认部署变量`MODAL_GPU_TYPE`仍只接受L40S或A100-80GB，须与网站默认显卡一致。`resource_usage`为诊断采样，保存在Modal结果/日志中，网站不将其当作计费量；CPU为Linux逻辑CPU等效，内存含缓存，均非官方账单。默认类配置`min_containers=0`、`max_containers=1`、`scaledown_window=5`；网站单执行器依次派发，失败不自动重试。

## 余额与用量

`GET /api/usage` 为持久化项目用量估算；`GET /api/usage/billing` 为 Modal 公开 SDK 已入账账单。两个接口仅允许管理员，朋友请求返回403。完整字段、缓存和计量边界见 `USAGE_API.md`。

GPU运行时诊断可含resource_usage.configured_runtime（default/a100-resident）与comfy_runtime_flags（固定附加参数列表）；当前网站不将它们加入Job或计费指标。a100-resident只允许A100-80GB部署，对照使用新job_id。
