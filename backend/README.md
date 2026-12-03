# 后端

从项目根目录运行：

```powershell
uv venv .venv --python 3.12
uv pip install --python .venv/Scripts/python.exe -r backend/requirements-dev.txt
$env:ADMIN_PASSWORD = '请使用至少12位的随机密码'
$env:MVS_COOKIE_SECURE = 'false' # 仅本地 HTTP 调试；HTTPS 生产设 true
.venv/Scripts/python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8328 --workers 1
```

生产使用单个 Uvicorn worker。前端构建文件默认 `frontend/dist`，容器可设置 `MVS_STATIC_DIR=/app/static`。没有 Modal 凭据时页面与历史管理可用，但不能提交生成。

## 配置

| 变量 | 默认/用途 |
|---|---|
| `ADMIN_PASSWORD` | 必填，至少12位；或者使用下面的哈希变量 |
| `ADMIN_PASSWORD_HASH` | 可选，`python -m backend.security` 交互生成的 PBKDF2 哈希；优先于明文变量 |
| `MVS_DATA_DIR` | `data`，持久化 SQLite、上传、视频、执行器锁 |
| `MVS_STATIC_DIR` | `frontend/dist` |
| `MVS_PROVIDER` | `modal`；`fake` 是显式离线测试模式，永远不产生真实视频 |
| `MVS_MODEL` | `MiniMax H3`，界面显示的模型名 |
| `MVS_GPU` | `L40S`，默认任务显卡，须与 Modal 默认部署一致；请求可另选 L40S / H100 |
| `MODAL_SAGE_IMAGE_ID` | 默认空，仅提供原版；填写与 Modal 部署相同的现有 SageAttention 镜像 ID 后提供加速选项 |
| `MVS_GPU_USD_PER_SECOND` | 默认显卡费率；未设置时为历史值 `1.95/3600`，`.env.example` 显式设置 L40S 为 `0.000553` |
| `MVS_L40S_USD_PER_SECOND` / `MVS_H100_USD_PER_SECOND` | 非默认显卡的费率，分别默认 `0.000553` / `0.001192` 美元每秒 |
| `MVS_PUBLIC_URL` | 可选，如 `https://video.example.com`；同源验证允许此网站 |
| `MVS_COOKIE_SECURE` | `true`；本地 HTTP 开发才设 `false` |
| `MVS_MAX_QUEUE` | `5`，排队任务上限（另允许一个正在运行的任务） |
| `MVS_MAX_UPLOAD_STORAGE_BYTES` | `1073741824`，全站规范化后的图片和参考视频共用 1 GiB |
| `MVS_MAX_STORAGE_BYTES` | `1073741824`，全站已保存成片共用 1 GiB |
| `MVS_MIN_FREE_DISK_BYTES` | `536870912`，保留磁盘余量，派发前再预留单文件500 MiB空间 |
| `MVS_JOB_TIMEOUT_SECONDS` | `3600`；超过该值另加300秒等待缓冲后提示人工检查，覆盖45分钟GPU上限及返回余量 |
| `MVS_WORKER_ENABLED` | `true`；测试可关闭后台执行器 |
| `MODAL_APP_NAME` | `modal-video-studio` |
| `MODAL_CLASS_NAME` | `VideoWorker` |
| `MODAL_OUTPUT_VOLUME` | `modal-video-studio-outputs` |
| `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` | 只保存在服务器环境变量，用于 Modal SDK |

不读取浏览器凭据，也不把 API token 发给前端。认证会话为随机令牌，数据库只保存摘要。管理员改密码后旧会话自动失效。

管理员可通过 `/api/share-keys` 创建和管理自定义分享 Key；朋友通过原登录接口提交 `{key:string}`。Key仅存摘要，改Key或禁用立即使既有会话失效，重新启用后需要重新登录。会话、任务与素材通过 share_key_id 关联，NULL明确表示管理员；旧数据库使用现有增量迁移方式补字段，保留文件、历史任务和用量台账。朋友仅访问和管理所属 Key 的内容，管理员可管理全部，账单和Key管理接口仅管理员可用；所有人共用原队列与存储上限。接口见 `docs/API.md`。

分享 Key 为 4–128 字符且不含空白，前端可随机生成 16 位 Key。管理员删除 Key 时，在同一事务中撤销会话、将任务与素材归属改为管理员，再删除凭证；文件与用量台账保留。重新创建相同 Key 使用新的归属 ID。

每条任务保存 `gpu` 和 `workflow`。后端校验显卡、生成模式与工作流组合，在同一事务中写入任务和计价快照；旧任务从历史台账补齐显卡，原计价不变。非默认显卡通过 Modal `with_options` 指定，H100使用`H100!`；网站仍由一个执行器依次派发。完整规格和模式限制见 `docs/API.md`。

## 状态和恢复

- `queued` 尚未派发，可以取消。
- `starting` 正在向 Modal 派发任务。
- `recovering` 用户在作品详情请求取回既有成片。执行器只读取原任务的结果记录及视频，可在重启后继续。
- `running` Modal 已接受任务，包括等待、容器冷启动、模型加载、生成、取回结果。此状态不代表模型已经开始采样。
- 已存储 `call_id` 的任务在服务重启后恢复轮询，绝不重新生成。
- 如果服务在派发过程中崩溃，尚未保存 `call_id`，重启将其标为失败并提示人工检查 Modal。远程提交和 SQLite 不存在跨系统事务，不能保证这一窗口内是否已经创建了远程任务；因此不会自动重试。
- 网络错误会重试**查询**，不会重试 GPU **生成**。远程结果长时间不可达时提示人工检查，不声称远程计算已停止。
- 视频通过 Modal Volume 拉回服务器，最大500 MiB；Range播放和下载均需要登录。

## 数据保护与限制

静态上传只接受能实际解码的 PNG/JPEG/WebP，去除 EXIF/元数据后重新编码为 JPEG。单图片最多 10 MiB、2400 万像素。规范化图片与参考视频合计最多 1 GiB。删除最后一个引用某素材的任务时会回收关联文件。本人未用于任何任务的上传可在作品页逐项清理。

`/api/status.configured` 仅表示令牌等配置存在，不等于已验证模型下载和 GPU 推理。费用不作虚假精确估计，metrics 仅记录 worker 实际返回的耗时与本地实际文件大小。

## 测试

```powershell
.venv/Scripts/python.exe -m pytest tests/backend -q
```

测试通过注入 StubProvider 验证流程，不访问 Modal，不消耗 GPU 额度。测试中的合成 MP4 字节只验证响应与文件边界，不冒充生成结果。

## 用量和官方账单

`GET /api/usage` 按UTC月返回本项目的已知耗时、资源费用估算与单独空闲预留；台账不含提示词，删除作品仍保留用量记录。每条任务使用提交时所选显卡的费率，默认显卡的 `MVS_GPU_USD_PER_SECOND` 优先于专用费率；CPU默认每物理核$0.0473/小时、内存每GiB $0.008/小时。CPU与系统内存按请求量和实际使用量的较大值计费，这里按请求资源估算。实际账单还包含未测得开销，不能把本项目估算剩余额称为真实账户余额。

`GET /api/usage/billing` 使用公开 Modal SDK 取得官方账单；查询最长20秒、成功缓存5分钟、刷新最短30秒间隔，失败保留上次快照。免费额度参考余量只根据配置的月额度（默认30）减官方已抵扣credits计算，不含额外赠送额度和未入账费用。接口与完整字段说明见 `docs/USAGE_API.md`。
