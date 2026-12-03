# 用量页 API 契约 v1

以下接口仅允许管理员登录后访问，分享 Key 身份请求返回403，沿用同源/CSRF 保护。金额单位为美元（USD），估算金额保留最多6位小数；未知值为 `null`，绝不自动填0。仅用于本项目成本观察，不是 Modal 实时账单。

## GET /api/usage

可选查询参数：`month=YYYY-MM`（默认 UTC 当前月，与官方账单一致）、`limit=100`（1–500）、`offset=0`。summary 总是汇总完整月份，分页只影响 records。

下方金额示例使用2026-11-08的历史L40S费率，仅说明字段；实际记录使用每条任务保存的显卡与计价快照，当前部署示例配置见文末。

```json
{
  "currency": "USD",
  "period": {"month": "2026-11", "timezone": "UTC", "starts_at": "2026-11-01T00:00:00+00:00", "ends_at": "2026-12-01T00:00:00+00:00"},
  "summary": {
    "budget_usd": 30,
    "estimated_compute_usd": 0.466832,
    "idle_reserve_usd": 0.003682,
    "estimated_total_usd": 0.470514,
    "estimated_remaining_usd": 29.529486,
    "jobs_total": 1,
    "jobs_with_measurements": 1,
    "jobs_unknown_cost": 0,
    "jobs_not_started": 0,
    "startup_seconds": 10,
    "generation_seconds": 600,
    "other_seconds": 23.9,
    "measured_seconds": 633.9
  },
  "rates": {
    "gpu": "L40S",
    "gpu_usd_per_second": 0.0005416666666666666,
    "cpu_usd_per_core_second": 0.000013138888888888889,
    "memory_usd_per_gib_second": 0.000002222222222222222,
    "cpu_cores": 4,
    "memory_gib": 64,
    "combined_usd_per_second": 0.0007364444444444444,
    "idle_reserve_seconds": 5,
    "verified_at": "2026-11-08",
    "source_url": "https://modal.com/pricing"
  },
  "billing_url": "https://modal.com/settings",
  "records": [{
    "job_id": "32位任务id",
    "status": "succeeded",
    "created_at": "2026-11-08T14:00:00+00:00",
    "started_at": "2026-11-08T14:00:01+00:00",
    "completed_at": "2026-11-08T14:10:35+00:00",
    "model": "MiniMax H3",
    "gpu": "L40S",
    "preset_id": "preview",
    "deleted": false,
    "measurement_status": "complete",
    "is_cold_start": true,
    "startup_seconds": 10,
    "generation_seconds": 600,
    "other_seconds": 23.9,
    "total_seconds": 633.9,
    "estimated_startup_usd": 0.007364,
    "estimated_generation_usd": 0.441867,
    "estimated_other_usd": 0.017601,
    "estimated_compute_usd": 0.466832,
    "idle_reserve_seconds": 5,
    "idle_reserve_usd": 0.003682,
    "estimated_total_usd": 0.470514
  }],
  "pagination": {"limit": 100, "offset": 0, "total": 1},
  "notes": ["具体中文计量边界说明由后端提供"]
}
```

上面数字仅为采用当前 5 秒预留配置的新记录示例，不是预置数据或实测值，也不会覆盖历史记录。账户数据改用下面的官方账单接口，不实现手动余额输入。

### 计量含义

- `startup_seconds`：本次启动 ComfyUI 进程的实测时间，不含权重加载，**不是完整云容器冷启动**。
- `generation_seconds`：整个工作流耗时，**包括权重加载、编码、采样与解码**；不能称为纯采样时间。
- `other_seconds`：本次 worker 方法内其它处理时间；不包含所有平台开销。
- `total_seconds`：worker 方法实测时间；没有该字段但有分项时，只估算已知部分。
- `is_cold_start`：仅表示本次是否启动 ComfyUI 进程。未知为 null。
- `measurement_status` 为 `complete` / `partial` / `unknown` / `not_started`。complete 只指本方法内计量分项齐全，**不表示完整账单**。
- queued/cancelled 且从未启动属于 not_started；失败或运行中没有计量信息属于 unknown。旧任务不补造启动分项。
- 同一可识别 `container_id` 的最后一次已计量任务只分配一次空闲**预留估算**，新记录默认5秒，金额按该任务保存的GPU/CPU/内存费率计算，不是实际空闲费用；随着同容器后续任务出现会移动该预留。无法识别容器时空闲预留为0，notes明确说明未计入未知空闲。
- 删除视频或任务不会删除用量台账；记录不保存提示词、原图或密钥。
- 当前配置 rates 用于新记录；已保存记录保留其计价配置，包括调整前的 60 秒空闲预留与原估算费用，不按新默认值追溯重算。预算余额是“月预算减本项目已知估算”，不扣减账户快照、不冒充账户余额。
- 汇总费用不包含未知失败任务、容器引导、模型CPU缓存下载、其他项目、存储，CPU/内存实际用量超出请求的部分也不在估算中。

## GET /api/usage/billing

通过公开 SDK `modal.Workspace.from_context().billing.summary(cycle='this month')` 取得当前 UTC 月账单。独立接口，不能跟随3秒任务轮询请求；页面进入用量页时读一次，用户点刷新时可加 `?refresh=true`。

```json
{
  "available": true,
  "stale": false,
  "refreshing": false,
  "source": "modal_billing_api",
  "period_month": "2026-11",
  "updated_at": "2026-11-07T15:00:00+00:00",
  "retry_after_seconds": 30,
  "metered_cost_usd": 0.29704068,
  "billed_cost_usd": 0,
  "credits_applied_usd": 0.24,
  "included_credit_reference_usd": 30,
  "included_credit_reference_remaining_usd": 29.76,
  "adjustments": {"credits": -0.24, "network_egress_allowance": -0.05704068},
  "breakdown": {"deployed_apps": 0.23432946, "ephemeral_apps": 0.00572054, "network_egress": 0.05704068},
  "message": "官方账单存在入账延迟；参考余量不含额外赠送额度。",
  "billing_url": "https://modal.com/settings"
}
```

- 正常缓存5分钟；强制刷新最短间隔30秒，首次没有数据时会查询一次。后台可能返回延迟账单，`updated_at` 是取回时刻，不能称所有消费截至该时刻已入账。
- `credits_applied_usd` 为官方负数 credits adjustment 的正数抵扣量。参考剩余=`max(0,配置的每月30 - 抵扣量)`，**不含其他赠送额度、不同套餐和未来尚未入账费用**。
- 初次配置/查询失败：`available=false`，金额字段和updated_at为null，stale=true。已有缓存后失败：保留上次官方数据，stale=true，message提示；不影响作品或用量页。
- `refreshing` 表示另一个请求正在取回数据，避免同时触发多次账单API。`retry_after_seconds` 是距离下次允许刷新需等待的秒数。
- `adjustments`、`breakdown` 是官方账单中经过数字白名单处理的字段，不是本项目即时估算。

## 配置

`MVS_MONTHLY_BUDGET_USD=30`；`MVS_INCLUDED_CREDIT_USD=30`；CPU默认0.0473/3600美元/核秒；内存默认0.008/3600美元/GiB秒。可用`MVS_CPU_USD_PER_CORE_SECOND`、`MVS_MEMORY_USD_PER_GIB_SECOND`覆盖。`MVS_CPU_CORES=4`；`MVS_MEMORY_GIB=64`；`MVS_IDLE_RESERVE_SECONDS=5`。

默认显卡由`MVS_GPU`指定，其费率使用`MVS_GPU_USD_PER_SECOND`；未设置时保留历史值1.95/3600美元/秒。非默认L40S使用`MVS_L40S_USD_PER_SECOND`（默认0.000553），非默认H100使用`MVS_H100_USD_PER_SECOND`（默认0.001192）。默认显卡的通用费率优先于对应专用费率。根目录`.env.example`已把默认L40S通用费率显式设为0.000553。

新任务按所选显卡保存计价快照；更新部署配置或重新同步台账不会改写历史计价。响应顶层`rates`仅表示当前默认资源，逐任务估算使用各自快照，不能用一个顶层费率重算所有显卡的历史任务。

`MVS_IDLE_RESERVE_SECONDS` 只控制项目预留估算，需与 GPU 部署的 `scaledown_window=5` 保持一致；修改它不会单独改变远端 GPU 的缩容设置。已核对的 Modal SDK 允许缩容窗口 2–3600 秒，但不保证设置 5 秒后恰好第 5 秒停止计费。较短窗口可能增加后续任务的冷启动次数。

历史L40S费率于2026-11-08通过Modal公开SDK rates核实；当前部署示例的L40S/H100每秒参考费率依据2026-12-02公开价格记录。单价需随实际部署更新，不把历史核对日期当成实时价格验证。

CPU费率单位为物理核小时；CPU和系统内存按请求量与实际使用量的较高者计费，标量CPU请求不是硬上限。Modal默认部署使用`MODAL_GPU_TYPE/MODAL_GPU_CPU_CORES/MODAL_GPU_MEMORY_MIB`；网站选择非默认显卡时通过`with_options`申请GPU及网站配置的CPU/内存资源，两边配置须匹配。价格变量只用于估算。变更默认部署前确认排队与运行都为空，历史记录保留原计价。
