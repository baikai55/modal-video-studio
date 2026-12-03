# 部署与运维

## 服务器

本项目使用 Docker Compose，支持 Linux ARM64 / AMD64。应用目录建议 `/opt/modal-video-studio`。

截至2026-12-03，网站、分享Key、余额用量页、显卡/工作流选择和九档规格已经部署至Oracle ARM服务器，站点为 <https://video.yueming.uk>。最新页面追加了工作流质量/速度备注。下列部署命令用于维护或重建，不需要为了使用网站重复部署。

规格包含四档横屏、四档竖屏和一档方形，尺寸见根目录README。时长可填写5–15秒整数，24fps，按17k+5向上对齐，默认124帧约5.2秒。已有1344×768、243帧的十组显卡/工作流实测；新增竖屏、方形、1080p和15秒视频尚未完成GPU生成验收。部署、检查和实测范围以`docs/STATE.md`为准。

首次部署：复制源码与 `.env`，然后：

```sh
sudo install -d -o 10001 -g 10001 -m 0750 /opt/modal-video-studio/data
cd /opt/modal-video-studio
sudo chmod 600 .env
sudo docker compose build app
sudo docker compose up -d app
curl -fsS http://127.0.0.1:8328/api/health
```

Cloudflare Tunnel 新增 Public Hostname，类型 HTTP，服务地址 `127.0.0.1:8328`。当前部署服务器上的 cloudflared 已核实使用 host 网络，因此该地址可达。

浏览器通过 HTTPS 域名访问；不要在 Cloudflare 缓存 `/api/*` 或用户视频响应。域名确定后设置 `MVS_PUBLIC_URL=https://实际域名` 并仅重建本项目容器。

本次域名对应 `MVS_PUBLIC_URL=https://video.yueming.uk`，生产使用 `MVS_COOKIE_SECURE=true`。管理员密码、Modal 凭据仅写入受保护的服务器 `.env`，不能写入前端、源码或文档。

本项目不启动独立公网 ComfyUI；不修改其他容器或 Cloudflare 路由。

## 常用命令

```sh
cd /opt/modal-video-studio
sudo docker compose ps
sudo docker compose logs --tail 100 app
sudo docker compose up -d --build app
sudo docker compose stop app
```

## 备份

备份 `.env` 和整个 `data/`。备份数据前停止本项目容器，以保证 SQLite、任务记录与输出文件一致；完成后重新启动。备份文件包含敏感配置与私人图片，应限制访问。

```sh
cd /opt/modal-video-studio
sudo docker compose stop app
sudo install -d -o root -g root -m 0700 /选定备份目录
sudo tar -czf /选定备份目录/modal-video-studio-backup.tar.gz .env data
sudo chmod 0600 /选定备份目录/modal-video-studio-backup.tar.gz
sudo docker compose start app
```

恢复时停止本项目、恢复 `.env`/`data`、确认 `data` 属于 UID/GID 10001，再启动。已派发的 Modal 任务不会因为网站停止而自动取消；不要通过删除数据库来重新尝试任务。

这份备份包含网站数据库、原图和服务器已取回的视频，不包含 Modal 权重卷或输出卷。权重卷目前缓存四个 H3 基础版文件，约 40.07 GB（37.32 GiB）；恢复网站时无需把它们下载到 Oracle。

## 凭据与远端存储维护

本次通过 Modal 官方授权流程取得的凭据有效期为 90 天。到期前用官方方式续期，把新值写入服务器 `.env`，随后仅重建本项目容器以载入环境；不要把真实值粘贴进命令记录或文档。单独编辑 `.env` 不会更新已经运行的容器环境。

```sh
cd /opt/modal-video-studio
sudo chmod 0600 .env
sudo docker compose up -d --force-recreate app
```

网页删除作品会删除服务器中的对应文件与作品记录，已产生的用量台账保留；**不会自动清理 Modal 输出 Volume**。远端同一任务通常有 MP4 和结果记录 JSON；确认网站已取回、任务没有运行、需要的作品已备份后，再通过 Modal 控制台按任务编号手动清理。不要清空权重 Volume 来删除某条视频。

## 额度与真实测量

GPU 默认单容器、空闲缩至零。启动、模型加载、生成及等候缩容均可能计费。“余额与用量”页分别展示 Modal 官方已入账用量、按已入账抵扣计算的免费额度参考余量，以及每条任务的分段耗时与费用估算。官方账单正常缓存 5 分钟，手动刷新最短间隔 30 秒；入账可能延迟。额度和 Spend limit 以 Modal 控制台为准。

已完成的一条 768×512、124 帧文生视频工作流耗时 97.433 秒，函数内总耗时 131.267 秒，包含 H.264 成片和 AAC 32kHz 双声道音轨。首条结束后已通过 SDK 只读统计和容器列表确认 GPU 缩至零。这是一次实际测量，不保证以后冷启动、不同提示词或图生任务耗时相同。

第二条 960×544、124 帧图生视频的 ComfyUI 服务启动为 20.088 秒、工作流为 136.045 秒、其它处理为 0.779 秒，总计 156.912 秒；已知计算估算 $0.123804，另计空闲 60 秒预留 $0.047340。这条成片几乎静止，保留为对比结果。

第三条沿用同图同种子，明确描述镜头向前推进后，通过动态验收。其 ComfyUI 服务启动为 11.495 秒、工作流为 140.069 秒、其它处理为 0.683 秒，总计 152.247 秒；计算估算 $0.120123，加空闲 60 秒预留 $0.047340，合计 $0.167463。服务启动不包含所有云容器引导，工作流包含模型加载，空闲预留不是实际费用。清晰度仍受原参考图和量化影响；完整记录见 `docs/STATE.md`。

## GPU资源同步

默认仍为L40S、4物理核CPU、64GiB系统内存、5秒空闲窗口。Modal默认部署使用`MODAL_GPU_TYPE=L40S`、`MODAL_GPU_CPU_CORES=4`、`MODAL_GPU_MEMORY_MIB=65536`；网站`.env`使用`MVS_GPU=L40S`、`MVS_CPU_CORES=4`、`MVS_MEMORY_GIB=64`。两边默认配置须一致。

网页每条任务可另选L40S或H100。非默认显卡通过Modal `with_options`覆盖GPU，并采用网站的CPU/内存配置；这些参数会影响该任务实际申请的资源。`MODAL_GPU_TYPE`本身仍只接受L40S或A100-80GB，H100走任务选择路径。

`.env.example`显式设置`MVS_GPU_USD_PER_SECOND=0.000553`、`MVS_L40S_USD_PER_SECOND=0.000553`、`MVS_H100_USD_PER_SECOND=0.001192`。默认显卡使用第一个费率，其它显卡使用专用费率；价格变量仅用于估算，不改变平台收费。未设置第一个变量时仍使用代码保留的历史默认值`1.95/3600`，部署时需显式核对价格。

加速工作流还需在网站`.env`和Modal部署进程中设置相同的`MODAL_SAGE_IMAGE_ID`，并在Modal模型卷准备Ref2VA、FP8和Turbo所需文件；完整前置条件与CPU缓存命令见`gpu/README.md`。只修改网站变量不能把SageAttention安装到远端镜像中。

变更默认部署资源或推理镜像前确认排队和运行均为空，短暂停止本网站入口，再部署Modal并同步网站`.env`后恢复；保留其它配置和历史计价。普通任务的L40S/H100选择不需要重新部署。性能对照见`docs/STATE.md`。

若曾测试A100显存驻留，恢复L40S部署时必须同时设置MODAL_H3_RUNTIME=default；a100-resident仅允许A100-80GB，默认不启用。该变量属于GPU部署环境，不是网站MVS_*计价配置。
