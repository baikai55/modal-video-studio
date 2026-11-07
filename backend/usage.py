from __future__ import annotations

import json
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

from .config import Settings
from .database import Database
from .measurements import TIMING_FIELDS, clean_metrics

PRECISION = Decimal("0.000001")


def decimal(value: int | float | str) -> Decimal:
    return Decimal(str(value))


def money(value: Decimal | int | float) -> float:
    return float(decimal(value).quantize(PRECISION, rounding=ROUND_HALF_UP))


def combined_rate(pricing: dict) -> Decimal:
    return (decimal(pricing["gpu_usd_per_second"])
            + decimal(pricing["cpu_usd_per_core_second"]) * decimal(pricing["cpu_cores"])
            + decimal(pricing["memory_usd_per_gib_second"]) * decimal(pricing["memory_gib"]))


def month_period(month: str | None = None) -> tuple[str, datetime, datetime]:
    if month is None:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
    first = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone.utc)
    end = first.replace(year=first.year + 1, month=1) if first.month == 12 else first.replace(month=first.month + 1)
    return month, first, end


def metrics_from_row(row: dict) -> dict:
    try:
        return clean_metrics(json.loads(row["metrics"] or "{}"))
    except (ValueError, TypeError):
        return {}


def record_view(row: dict, reserve_job_ids: set[str]) -> dict:
    values = metrics_from_row(row)
    pricing = json.loads(row["pricing"])
    rate = combined_rate(pricing)
    timings = {name: values.get(name) for name in TIMING_FIELDS}
    present = [value for value in timings.values() if value is not None]
    not_started = row["status"] in {"queued", "cancelled"} and row["started_at"] is None
    if not_started:
        measurement_status = "not_started"
        compute_cost = Decimal(0)
    elif not present:
        measurement_status = "unknown"
        compute_cost = None
    else:
        measurement_status = "complete" if all(value is not None for value in timings.values()) else "partial"
        # total covers the method; component durations are never added on top of it.
        measured_total = timings["total_seconds"]
        if measured_total is None:
            measured_total = sum(value or 0 for key, value in timings.items() if key != "total_seconds")
        compute_cost = decimal(measured_total) * rate
    reserve_seconds = float(pricing["idle_reserve_seconds"]) if row["job_id"] in reserve_job_ids else 0
    reserve_cost = decimal(reserve_seconds) * rate
    result = {
        key: row[key] for key in ("job_id", "status", "created_at", "started_at", "completed_at", "model", "gpu", "preset_id")
    }
    result.update(timings)
    result.update({
        "deleted": bool(row["deleted"]),
        "measurement_status": measurement_status,
        "is_cold_start": values.get("is_cold_start"),
        "estimated_compute_usd": money(compute_cost) if compute_cost is not None else None,
        "idle_reserve_seconds": reserve_seconds,
        "idle_reserve_usd": money(reserve_cost),
        "estimated_total_usd": money(compute_cost + reserve_cost) if compute_cost is not None else None,
    })
    for phase in ("startup", "generation", "other"):
        seconds = timings[f"{phase}_seconds"]
        result[f"estimated_{phase}_usd"] = money(decimal(seconds) * rate) if seconds is not None else None
    return result


def usage_report(database: Database, settings: Settings, month: str | None, limit: int, offset: int) -> dict:
    month, first, end = month_period(month)
    database.sync_usage()
    with database.connection() as db:
        rows = [dict(row) for row in db.execute(
            "SELECT * FROM usage_ledger WHERE period_at>=? AND period_at<? ORDER BY period_at DESC,job_id DESC",
            (first.isoformat(), end.isoformat()),
        ).fetchall()]
        # Cross-month visibility prevents allocating the same container's last-idle reserve
        # to both months if two jobs happen to cross a billing boundary.
        all_rows = [dict(row) for row in db.execute(
            "SELECT * FROM usage_ledger WHERE metrics IS NOT NULL ORDER BY period_at,job_id"
        ).fetchall()]
    last_by_container = {}
    for row in all_rows:
        values = metrics_from_row(row)
        container = values.get("container_id")
        if container and any(name in values for name in TIMING_FIELDS):
            last_by_container[container] = row["job_id"]
    reserve_ids = set(last_by_container.values())
    records = [record_view(row, reserve_ids) for row in rows]
    compute = sum((decimal(row["estimated_compute_usd"] or 0) for row in records), Decimal(0))
    idle = sum((decimal(row["idle_reserve_usd"]) for row in records), Decimal(0))
    total = compute + idle
    summary = {
        "budget_usd": settings.monthly_budget_usd,
        "estimated_compute_usd": money(compute),
        "idle_reserve_usd": money(idle),
        "estimated_total_usd": money(total),
        "estimated_remaining_usd": money(max(Decimal(0), decimal(settings.monthly_budget_usd) - total)),
        "jobs_total": len(records),
        "jobs_with_measurements": sum(row["measurement_status"] in {"complete", "partial"} for row in records),
        "jobs_unknown_cost": sum(row["measurement_status"] == "unknown" for row in records),
        "jobs_not_started": sum(row["measurement_status"] == "not_started" for row in records),
    }
    for name in ("startup_seconds", "generation_seconds", "other_seconds"):
        summary[name] = round(sum(row[name] or 0 for row in records), 3)
    summary["measured_seconds"] = round(sum(
        row["total_seconds"] if row["total_seconds"] is not None
        else sum(row[name] or 0 for name in ("startup_seconds", "generation_seconds", "other_seconds"))
        for row in records
    ), 3)
    rates = settings.pricing_snapshot()
    rates["combined_usd_per_second"] = float(combined_rate(rates))
    notes = [
        "本页费用按本项目已知实测耗时和配置资源单价推算，不是 Modal 真实账单或实时账户余额。",
        "启动时间仅指 ComfyUI 进程启动；生成时间包含权重加载、编码、采样和解码，无法单独拆出纯模型加载时间。",
        f"当前空闲预留为{settings.idle_reserve_seconds:g}秒，仅对每个可识别容器最后一次任务估算；历史记录沿用当时配置。它不是实测费用，热任务不重复累计，未知容器空闲未计入。",
        "未包含平台容器引导、模型CPU缓存下载、未知失败任务、其他项目及存储费用；CPU/内存超过请求量的部分也未计入。",
        "旧记录缺失分项显示未知；部分记录只能估算已知耗时。删视频或任务不会删除不含提示词的用量台账。",
        "按任务开始时间归入 UTC 自然月；跨月长任务未拆分到各月，因此与平台账单可能有差异。",
    ]
    if settings.provider == "fake":
        notes.insert(0, "当前是离线测试模式；这里的测试任务不能代表真实 GPU 使用。")
    return {
        "currency": "USD", "period": {"month": month, "timezone": "UTC", "starts_at": first.isoformat(), "ends_at": end.isoformat()},
        "summary": summary, "rates": rates, "billing_url": settings.modal_billing_url,
        "records": records[offset:offset + limit], "pagination": {"limit": limit, "offset": offset, "total": len(records)},
        "notes": notes,
    }
