from __future__ import annotations

import json
import logging
import math
import re
import time
from datetime import datetime, timezone
from decimal import Decimal

from .config import Settings
from .database import Database, now
from .provider import Provider

logger = logging.getLogger("modal_video_studio.billing")
CACHE_SECONDS = 300
MIN_REFRESH_SECONDS = 30


def number(value: object) -> float:
    if not isinstance(value, (int, float, Decimal)) or isinstance(value, bool):
        raise ValueError("Invalid billing number")
    parsed = Decimal(str(value))
    if not parsed.is_finite() or abs(parsed) > Decimal("1e15"):
        raise ValueError("Invalid billing number")
    return float(parsed)


def number_map(value: object) -> dict[str, float]:
    if not isinstance(value, dict):
        raise ValueError("Invalid billing breakdown")
    result = {}
    for key, item in value.items():
        if not isinstance(key, str):
            continue
        # SDK returns display labels such as "Credits" / "Deployed Apps";
        # normalize like Modal's JSON CLI instead of silently dropping those keys.
        normalized = re.sub(r"\s+", "_", key.strip().lower())
        if not re.fullmatch(r"[a-z0-9_.-]{1,80}", normalized):
            continue
        if normalized in result:
            raise ValueError("Ambiguous billing label")
        result[normalized] = number(item)
    return result


def clean_snapshot(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Invalid billing response")
    return {
        "metered_cost_usd": number(value.get("metered_cost")),
        "billed_cost_usd": number(value.get("billed_cost")),
        "adjustments": number_map(value.get("adjustments")),
        "breakdown": number_map(value.get("breakdown")),
    }


class BillingReader:
    def __init__(self, database: Database, settings: Settings, provider: Provider):
        self.database = database
        self.settings = settings
        self.provider = provider

    def _read_row(self, month: str) -> dict | None:
        with self.database.connection() as connection:
            row = connection.execute("SELECT * FROM billing_cache WHERE period_month=?", (month,)).fetchone()
        return dict(row) if row else None

    def _view(self, month: str, row: dict | None, unavailable: bool = False) -> dict:
        row = row or {}
        snapshot = json.loads(row["snapshot"]) if row.get("snapshot") else None
        timestamp = time.time()
        updated_at = row.get("updated_at")
        cache_age = timestamp - datetime.fromisoformat(updated_at).timestamp() if updated_at else math.inf
        stale = unavailable or snapshot is None or cache_age >= CACHE_SECONDS or bool(row.get("last_error"))
        refreshing = bool(row.get("refreshing")) and timestamp - row.get("last_attempt_at", 0) < 120
        if unavailable:
            message = "尚未配置可用的 Modal 官方账单连接；如有缓存，仅显示上次取回的数据。"
        elif row.get("last_error"):
            message = "本次官方账单查询失败，保留上次成功数据；作品和任务不受影响，请稍后刷新。"
        elif refreshing:
            message = "正在读取官方账单，暂时显示已缓存的数据。"
        else:
            message = "官方账单可能延迟入账；更新时间为查询时刻。参考余量不含额外赠送额度和未入账费用。"
        credits = max(0.0, -snapshot["adjustments"].get("credits", 0.0)) if snapshot else None
        return {
            "available": snapshot is not None,
            "stale": stale,
            "refreshing": refreshing,
            "source": "modal_billing_api",
            "period_month": month,
            "updated_at": updated_at,
            "retry_after_seconds": max(0, math.ceil(MIN_REFRESH_SECONDS - (timestamp - row.get("last_attempt_at", 0)))),
            "metered_cost_usd": snapshot["metered_cost_usd"] if snapshot else None,
            "billed_cost_usd": snapshot["billed_cost_usd"] if snapshot else None,
            "credits_applied_usd": credits,
            "included_credit_reference_usd": self.settings.included_credit_usd,
            "included_credit_reference_remaining_usd": round(max(0, self.settings.included_credit_usd - credits), 8) if credits is not None else None,
            "adjustments": snapshot["adjustments"] if snapshot else {},
            "breakdown": snapshot["breakdown"] if snapshot else {},
            "message": message,
            "billing_url": self.settings.modal_billing_url,
        }

    def read(self, refresh: bool = False) -> dict:
        month = datetime.now(timezone.utc).strftime("%Y-%m")
        configured = self.settings.provider == "modal" and self.provider.configured() and callable(getattr(self.provider, "billing_summary", None))
        if not configured:
            return self._view(month, self._read_row(month), unavailable=True)
        timestamp = time.time()
        with self.database.connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            found = connection.execute("SELECT * FROM billing_cache WHERE period_month=?", (month,)).fetchone()
            row = dict(found) if found else None
            if row:
                last_attempt = row["last_attempt_at"]
                if timestamp - last_attempt < MIN_REFRESH_SECONDS:
                    return self._view(month, row)
                if row["refreshing"] and timestamp - last_attempt < 120:
                    return self._view(month, row)
                if row["updated_at"] and not refresh and not row["last_error"]:
                    age = timestamp - datetime.fromisoformat(row["updated_at"]).timestamp()
                    if age < CACHE_SECONDS:
                        return self._view(month, row)
            connection.execute(
                """INSERT INTO billing_cache(period_month,last_attempt_at,refreshing) VALUES (?,?,1)
                ON CONFLICT(period_month) DO UPDATE SET last_attempt_at=excluded.last_attempt_at,refreshing=1""",
                (month, timestamp),
            )
        try:
            snapshot = clean_snapshot(self.provider.billing_summary())
            fetched = now()
            # Do not attach a post-rollover current-month response to the preceding month.
            if datetime.now(timezone.utc).strftime("%Y-%m") != month:
                raise ValueError("Billing month changed during query")
            with self.database.connection() as connection:
                connection.execute(
                    "UPDATE billing_cache SET snapshot=?,updated_at=?,refreshing=0,last_error=NULL WHERE period_month=?",
                    (json.dumps(snapshot), fetched, month),
                )
        except Exception as exc:
            logger.warning("Official billing query failed (%s)", type(exc).__name__)
            with self.database.connection() as connection:
                connection.execute("UPDATE billing_cache SET refreshing=0,last_error='unavailable' WHERE period_month=?", (month,))
        return self._view(month, self._read_row(month))
