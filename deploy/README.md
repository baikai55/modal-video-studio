# 部署与运维

## 服务器

本项目使用 Docker Compose，支持 Linux ARM64 / AMD64。应用目录建议 `/opt/modal-video-studio`。

截至 2026-11-08，网站与余额用量页已经部署至 Oracle ARM 服务器，站点为 <https://video.yueming.uk>。HTTPS 登录页和健康检查正常，部署期间的 502 已解决；文生视频与 960×544 标准档单图生视频均已真实生成并回传。第三条图生视频已确认镜头明显向石桥推进，通过动态验收。下列部署命令用于维护或重建，不需要为了使用网站重复部署。

当前版本通过 71 项离线测试（后端 39 项、GPU 模块 32 项）及前端构建。提供 preview 768×512、standard 960×544、hd 1344×768 三档，均为 124 帧/24fps，约 5.2 秒；高清档已上线并完成真实图生与运动验收。Chrome 桌面与 390×844 手机布局已检查；线上原图、成片、用量接口未登录返回 401，登录后视频 Range 请求返回 206，高清完整下载与浏览器播放成功。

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

当前默认L40S、4物理核CPU、64GiB系统内存，5秒空闲窗口。Modal部署环境为MODAL_GPU_TYPE=L40S、MODAL_GPU_CPU_CORES=4、MODAL_GPU_MEMORY_MIB=65536；网站.env为MVS_GPU=L40S、MVS_CPU_CORES=4、MVS_MEMORY_GIB=64、MVS_GPU_USD_PER_SECOND=0.0005416666666666666。MVS_*不会改变GPU资源，只影响展示/估算。换GPU或CPU前确认排队和运行均为空，短暂停止本网站入口，再部署Modal并同步网站.env后恢复；保留其它.env字段及历史计价。性能对照见docs/STATE.md。

若曾测试A100显存驻留，恢复L40S部署时必须同时设置MODAL_H3_RUNTIME=default；a100-resident仅允许A100-80GB，默认不启用。该变量属于GPU部署环境，不是网站MVS_*计价配置。
