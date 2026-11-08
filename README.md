# 映作 · H3 视频工作台

个人中文视频生成网站。自己的服务器运行网页、任务队列和作品库；Modal 按需启动 GPU，用本地 MiniMax H3 工作流生成带声音的视频。

## 功能

- 密码登录，文生视频、单图生视频、首尾帧、多图参考、动作迁移及视频人物编辑。
- 参考模式最多4张图片、1段2–5.2秒视频；视频上传上限50MiB。可选择同时参考原视频声音，声音由模型重新生成，不保证原话逐字保留。
- 三档约5.2秒的短片预设：轻量预览768×512、标准短片960×544、高清短片1344×768；支持固定种子和持久化排队，三档均有真实成功记录。
- 任务状态、失败提示、视频播放、下载和历史管理。
- 余额与用量页：Modal 官方已入账用量、每月免费额度参考余量，以及每条任务分阶段耗时与费用估算。
- H3 FL2VA负责文生、图生和首尾帧，Ref2VA负责图片/视频/声音参考，单张 L40S；空闲后缩至零，不自动重复派发失败的付费任务。
- 网页、原图和视频均受登录保护。模型不下载到网站服务器。

## 当前验收状态

2026-11-08，六种生成方式、原视频声音参考及余额用量页已上线至 <https://video.yueming.uk>。文生视频和 960×544 标准档图生视频均已真实生成、回传并下载；Chrome 桌面和 390×844 手机布局正常，原图、成片、用量接口的登录保护与视频分段读取已验证。

第三条标准档图生视频已通过动态验收：沿用第二条的参考图和种子，明确镜头向前推进后，画面向石桥移动，近处两侧门柱和灯笼逐渐移出，桥体变大，未出现首条灯笼同时亮起的跳变。第二条几乎静止的结果已记录为对比；清晰度仍受 768×512 原参考图与量化影响，不保证所有细节完美。完整实测记录见 `docs/STATE.md`。

## 目录

```text
frontend/          React / TypeScript 界面
backend/           FastAPI、SQLite、Modal 适配
gpu/               固定版本 ComfyUI、H3 工作流及模型缓存
tests/             不使用真实GPU的自动测试
deploy/            Docker部署和维护
docs/PLAN.md       实施计划与验收清单
docs/STATE.md      当前进展、验证结果和未完成事项
docs/API.md        前后端与GPU接口约定
docs/DECISIONS.md  架构选择和变更
```

## 本地开发

PowerShell 7，从仓库根目录执行：

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -r backend/requirements-dev.txt
npm --prefix frontend ci
npm --prefix frontend run build
$env:ADMIN_PASSWORD='替换为至少12位的开发密码'
$env:MVS_COOKIE_SECURE='false'
.venv/Scripts/python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8328
```

未配置 Modal 时可以查看界面，生成按钮会提示尚未连接。测试 provider 必须显式指定为 fake，页面会提示该模式不会生成真实视频。

本机开发如需视频上传，需将ffmpeg和ffprobe加入PATH；生产Docker镜像自带。视频规范化在网站CPU单并发执行，模型推理仍只在Modal。

## 部署

先按 `gpu/README.md` 部署推理服务并准备权重，再配置 `.env` 中的管理员密码与 Modal 凭据。详细说明见 `deploy/README.md`。

```powershell
./deploy/deploy.ps1 -Server '服务器地址' -IdentityFile 'SSH私钥路径' -EnvFile './.env'
```

服务仅监听服务器回环地址 `http://127.0.0.1:8328`。Cloudflare Tunnel 的 Public Hostname 指向该地址；网站通过 HTTPS 域名访问。

## 验证

```powershell
.venv/Scripts/python.exe -m pytest tests -q
npm --prefix frontend run build
```

2026-11-08，171项离线测试通过（后端59项、GPU112项），前端构建及真实CPU视频转码通过。Ref2VA的2图＋视频＋声音人物替换和FL2VA首尾帧均以768×512完成真实动态验收；参考高清尚未实测。新增高清档 1344×768、124 帧/24fps 已完成真实图生、明确运动、浏览器完整播放及下载验收，端到端约6分8秒。单条验收不能保证所有提示词的效果；实测结果、已部署版本、已知问题请以 `docs/STATE.md` 为准。

## 费用

模型启动、加载、生成和空闲等待缩容可能消耗计算额度；CPU、内存也计费。界面展示真实任务耗时，不以它冒充精确账单。免费额度和支出上限由 Modal 控制台管理。

“余额与用量”通过 Modal 公开 SDK 查询账单，正常缓存5分钟，手动刷新最短间隔30秒。入账存在延迟；免费额度参考余量按配置的月度额度减去已入账抵扣计算，不包括额外赠送额度。

逐任务费用按记录的时长与GPU/CPU/内存费率估算。服务启动只计 ComfyUI 进程启动，不含权重加载；工作流生成包含权重加载、编码、采样和解码。完整云容器引导、未知失败任务、CPU模型缓存等开销以官方账单为准。

按用户要求，当前版本将空闲缩容窗口由 60 秒改为 5 秒，新任务的空闲预留默认也为 5 秒，按现有配置估算为 $0.003945。该窗口不保证恰好第 5 秒停止计费；缩短窗口会减少保温等待，也更容易让下一条任务重新冷启动。历史任务保留当时的 60 秒预留与费用，未采集的分项仍显示“未记录”。删除作品不删除用量台账。部署确认见 `docs/STATE.md`，接口与详细口径见 `docs/USAGE_API.md`。

## 私密配置

`.env`、`work/`、`data/` 与模型权重均不进入 Git。管理员密码和 API token 不发送到前端。通过官方模型本地推理，不接海螺在线生成 API；“本地”不构成对任何第三方权重或模型行为的无限制保证。
