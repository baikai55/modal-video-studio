from __future__ import annotations

import json
import asyncio
import math
import time
import uuid
from dataclasses import replace
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.billing import BillingReader
from backend.config import Settings
from backend.database import Database
from backend.measurements import clean_metrics
from backend.provider import ModalProvider
from backend.security import hash_password
from backend.usage import usage_report

PASSWORD = "usage-test-password-2026"
PASSWORD_HASH = hash_password(PASSWORD)
MONTH = "2026-11"


class BillingStub:
    def __init__(self):
        self.calls = 0
        self.failure = False

    def configured(self):
        return True

    def billing_summary(self):
        self.calls += 1
        if self.failure:
            raise RuntimeError("secret-value-should-never-be-returned")
        return {
            "metered_cost": Decimal("0.29704068"), "billed_cost": Decimal("0"),
            "adjustments": {"Credits": Decimal("-0.24"), "Network Egress Allowance": Decimal("-0.05704068"),
                            "Free Storage": Decimal(0), "Plan Cost": Decimal(0), "Reservation Adjustment": Decimal(0)},
            "breakdown": {"Deployed Apps": Decimal("0.23432946"), "Ephemeral Apps": Decimal("0.00572054"),
                          "Network Egress": Decimal("0.05704068"), "LLM Tokens": Decimal(0), "Volumes": Decimal(0)},
            "secret": "not-part-of-white-list",
        }


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", static_dir=tmp_path / "static",
                    admin_password_hash=PASSWORD_HASH, cookie_secure=False,
                    provider="modal", worker_enabled=False, min_free_disk_bytes=0,
                    cpu_cores=8)  # Historical pricing fixtures keep their original resources.


@pytest.fixture
def database(settings):
    db = Database(settings.data_dir / "studio.sqlite3", settings)
    db.initialize()
    return db


def seed(db, *, status="succeeded", timestamp="2026-11-07T12:00:00+00:00", metrics=None, job_id=None, started=True):
    job_id = job_id or uuid.uuid4().hex
    with db.connection() as conn:
        conn.execute(
            """INSERT INTO jobs(id,status,prompt,preset_id,seed,created_at,started_at,completed_at,
            width,height,num_frames,fps,metrics) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (job_id, status, "私密提示词不进入台账", "preview", 42, timestamp, timestamp if started else None,
             timestamp if status in {"succeeded", "failed", "cancelled"} else None,
             768, 512, 124, 24, json.dumps(metrics) if metrics else None),
        )
        db.record_usage(conn, conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone())
    return job_id


def full_metrics(container="a" * 32, warm=False):
    return {"startup_seconds": 0 if warm else 10, "generation_seconds": 40 if warm else 90,
            "other_seconds": 0 if warm else 5, "total_seconds": 40 if warm else 105,
            "is_cold_start": not warm, "container_id": container, "output_bytes": 1234}


def report(db, settings, **kwargs):
    return usage_report(db, settings, kwargs.get("month", MONTH), kwargs.get("limit", 100), kwargs.get("offset", 0))


def test_phase_costs_do_not_double_count_total_and_warm_idle_once(database, settings):
    first = seed(database, metrics=full_metrics())
    second = seed(database, timestamp="2026-11-07T12:02:00+00:00", metrics=full_metrics(warm=True))
    data = report(database, settings)
    by_id = {row["job_id"]: row for row in data["records"]}
    assert by_id[first]["estimated_compute_usd"] == 0.082845
    assert by_id[first]["idle_reserve_seconds"] == 0
    assert by_id[second]["idle_reserve_seconds"] == 5
    assert by_id[second]["idle_reserve_usd"] == 0.003945
    assert by_id[second]["startup_seconds"] == 0
    assert by_id[second]["is_cold_start"] is False
    assert data["summary"]["estimated_total_usd"] == 0.11835
    assert data["summary"]["measured_seconds"] == 145
    assert data["summary"]["estimated_remaining_usd"] == 29.88165


def test_missing_legacy_metrics_stay_unknown_and_failures_count(database, settings):
    old = seed(database, metrics={"generation_seconds": 10, "total_seconds": 15})
    failed = seed(database, status="failed")
    cancelled = seed(database, status="cancelled", started=False)
    data = report(database, settings)
    by_id = {row["job_id"]: row for row in data["records"]}
    assert by_id[old]["startup_seconds"] is None
    assert by_id[old]["estimated_startup_usd"] is None
    assert by_id[old]["is_cold_start"] is None
    assert by_id[old]["measurement_status"] == "partial"
    assert by_id[failed]["estimated_compute_usd"] is None
    assert by_id[failed]["measurement_status"] == "unknown"
    assert by_id[cancelled]["measurement_status"] == "not_started"
    assert by_id[cancelled]["estimated_compute_usd"] == 0
    assert data["summary"]["jobs_unknown_cost"] == 1
    assert data["summary"]["jobs_not_started"] == 1


def test_known_generation_without_total_only_estimates_known_part(database, settings):
    seed(database, metrics={"generation_seconds": 60})
    record = report(database, settings)["records"][0]
    assert record["total_seconds"] is None
    assert record["estimated_compute_usd"] == 0.04734
    assert record["idle_reserve_usd"] == 0


def test_pagination_does_not_truncate_month_summary(database, settings):
    for i in range(3):
        seed(database, timestamp=f"2026-11-07T12:0{i}:00+00:00", metrics=full_metrics(container=str(i) * 32))
    full = report(database, settings)
    page = report(database, settings, limit=1, offset=1)
    assert len(page["records"]) == 1
    assert page["pagination"] == {"limit": 1, "offset": 1, "total": 3}
    assert full["summary"] == page["summary"]


def test_utc_month_and_cross_month_container_idle_not_duplicated(database, settings):
    earlier = seed(database, timestamp="2026-10-31T23:59:00+00:00", metrics=full_metrics())
    later = seed(database, timestamp="2026-11-01T00:01:00+00:00", metrics=full_metrics(warm=True))
    october = report(database, settings, month="2026-10")
    november = report(database, settings)
    assert october["records"][0]["job_id"] == earlier
    assert october["summary"]["idle_reserve_usd"] == 0
    assert november["records"][0]["job_id"] == later
    assert november["period"]["timezone"] == "UTC"
    assert november["period"]["starts_at"] == "2026-11-01T00:00:00+00:00"


def test_delete_job_keeps_usage_ledger_and_migration_is_idempotent(settings):
    app = create_app(settings, BillingStub())
    job_id = seed(app.state.database, metrics=full_metrics())
    with TestClient(app) as client:
        assert client.post("/api/auth/login", json={"password": PASSWORD}).status_code == 200
        initial = client.get("/api/usage?month=2026-11").json()
        assert client.delete(f"/api/jobs/{job_id}").status_code == 200
        after = client.get("/api/usage?month=2026-11").json()
        assert after["summary"] == initial["summary"]
        assert after["records"][0]["deleted"] is True
    app.state.database.initialize()
    app.state.database.initialize()
    with app.state.database.connection() as conn:
        assert conn.execute("SELECT COUNT(*) FROM usage_ledger").fetchone()[0] == 1
        columns = [row[1] for row in conn.execute("PRAGMA table_info(usage_ledger)")]
        assert "prompt" not in columns and "input_id" not in columns
        assert "私密提示词" not in str(tuple(conn.execute("SELECT * FROM usage_ledger").fetchone()))


def test_historical_pricing_not_overwritten_by_current_rates(database, settings):
    legacy = Database(database.path, replace(settings, idle_reserve_seconds=60))
    old_id = seed(legacy, metrics=full_metrics())
    before = report(database, settings)["summary"]["estimated_total_usd"]
    new_settings = replace(settings, gpu_usd_per_second=1.0)
    reopened = Database(database.path, new_settings)
    reopened.initialize()
    after = report(reopened, new_settings)
    assert after["summary"]["estimated_total_usd"] == before
    assert after["rates"]["gpu_usd_per_second"] == 1.0
    assert after["rates"]["idle_reserve_seconds"] == 5
    assert after["records"][0]["idle_reserve_seconds"] == 60
    assert after["records"][0]["idle_reserve_usd"] == 0.04734
    new_id = seed(reopened, timestamp="2026-11-07T12:02:00+00:00", metrics=full_metrics(container="b" * 32))
    records = {row["job_id"]: row for row in report(reopened, new_settings)["records"]}
    assert records[new_id]["idle_reserve_seconds"] == 5
    assert records[old_id]["idle_reserve_seconds"] == 60


def test_four_core_default_and_explicit_cpu_override(monkeypatch):
    monkeypatch.delenv("MVS_CPU_CORES", raising=False)
    assert Settings().cpu_cores == Settings.from_env().cpu_cores == 4
    monkeypatch.setenv("MVS_CPU_CORES", "8")
    assert Settings.from_env().cpu_cores == 8


def test_four_core_pricing_preserves_historical_eight_core_costs(database, settings):
    old_id = seed(database, metrics=full_metrics())
    current = replace(settings, cpu_cores=Settings().cpu_cores)
    reopened = Database(database.path, current)
    reopened.initialize()
    new_id = seed(reopened, timestamp="2026-11-08T12:00:00+00:00",
                  metrics=full_metrics(container="b" * 32))
    data = report(reopened, current)
    records = {row["job_id"]: row for row in data["records"]}
    assert data["rates"]["cpu_cores"] == 4
    assert data["rates"]["combined_usd_per_second"] * 3600 == pytest.approx(2.6512)
    assert data["rates"]["verified_at"] == "2026-11-08"
    assert records[new_id]["estimated_compute_usd"] == 0.077327
    assert records[new_id]["idle_reserve_usd"] == 0.003682
    assert records[old_id]["estimated_compute_usd"] == 0.082845
    assert records[old_id]["idle_reserve_usd"] == 0.003945


def test_metrics_whitelist_rejects_fake_numbers_and_strings():
    value = clean_metrics({"startup_seconds": True, "generation_seconds": float("nan"),
                           "total_seconds": -1, "other_seconds": float("inf"),
                           "container_id": "api-token-is-not-a-container", "is_cold_start": "yes",
                           "prompt": "private", "output_bytes": 12})
    assert value == {"output_bytes": 12}


def test_invalid_price_configuration_is_rejected(settings):
    with pytest.raises(ValueError):
        replace(settings, gpu_usd_per_second=float("nan")).validate()
    with pytest.raises(ValueError):
        replace(settings, memory_gib=-1).validate()
    assert settings.job_timeout_seconds == 3600


def test_configured_billing_link_is_used_for_both_reports(database, settings, monkeypatch):
    target = "https://modal.com/settings/test-workspace/usage"
    monkeypatch.setenv("MVS_MODAL_BILLING_URL", target)
    configured = Settings.from_env()
    configured.validate()
    assert configured.modal_billing_url == target
    settings = replace(settings, modal_billing_url=target)
    assert report(database, settings)["billing_url"] == target
    assert BillingReader(database, settings, BillingStub()).read()["billing_url"] == target
    assert Settings().modal_billing_url == "https://modal.com/settings"


@pytest.mark.parametrize("url", ["http://modal.com/settings", "https://modal.com.example/settings",
                               "https://someone@modal.com/settings", "javascript:alert(1)"])
def test_billing_link_rejects_non_official_targets(settings, url):
    with pytest.raises(ValueError, match="MVS_MODAL_BILLING_URL"):
        replace(settings, modal_billing_url=url).validate()


def test_official_billing_exact_values_cache_and_refresh_limit(database, settings):
    provider = BillingStub()
    reader = BillingReader(database, settings, provider)
    first = reader.read()
    assert first["available"] is True and first["stale"] is False
    assert first["metered_cost_usd"] == 0.29704068
    assert first["billed_cost_usd"] == 0
    assert first["credits_applied_usd"] == 0.24
    assert first["included_credit_reference_remaining_usd"] == 29.76
    assert first["adjustments"]["network_egress_allowance"] == -0.05704068
    assert first["breakdown"]["deployed_apps"] == 0.23432946
    assert first["breakdown"]["llm_tokens"] == 0
    assert "secret" not in json.dumps(first)
    reader.read()
    reader.read(refresh=True)
    assert provider.calls == 1
    with database.connection() as conn:
        conn.execute("UPDATE billing_cache SET last_attempt_at=?", (time.time() - 31,))
    reader.read(refresh=True)
    assert provider.calls == 2


def test_official_billing_failure_retains_old_snapshot_and_no_secret(database, settings):
    provider = BillingStub()
    reader = BillingReader(database, settings, provider)
    initial = reader.read()
    provider.failure = True
    with database.connection() as conn:
        conn.execute("UPDATE billing_cache SET last_attempt_at=?", (time.time() - 31,))
    failed = reader.read(refresh=True)
    assert failed["available"] is True and failed["stale"] is True
    assert failed["updated_at"] == initial["updated_at"]
    assert failed["metered_cost_usd"] == initial["metered_cost_usd"]
    assert "secret-value" not in json.dumps(failed)
    reader.read(refresh=True)
    assert provider.calls == 2


def test_first_billing_failure_does_not_invent_balance(database, settings):
    provider = BillingStub()
    provider.failure = True
    data = BillingReader(database, settings, provider).read()
    assert data["available"] is False and data["stale"] is True
    assert data["updated_at"] is None
    assert data["metered_cost_usd"] is None
    assert data["included_credit_reference_remaining_usd"] is None


def test_official_billing_cache_is_retained_across_process_restart(database, settings):
    original = BillingStub()
    first = BillingReader(database, settings, original).read()
    later = BillingStub()
    reopened = Database(database.path, settings)
    reopened.initialize()
    second = BillingReader(reopened, settings, later).read()
    assert second["metered_cost_usd"] == first["metered_cost_usd"]
    assert later.calls == 0


def test_usage_and_billing_api_require_auth_and_validate_month(settings):
    provider = BillingStub()
    with TestClient(create_app(settings, provider)) as client:
        assert client.get("/api/usage").status_code == 401
        assert client.get("/api/usage/billing").status_code == 401
        assert provider.calls == 0
        client.post("/api/auth/login", json={"password": PASSWORD})
        assert client.get("/api/usage?month=2026-13").status_code == 422
        assert client.get("/api/usage?limit=501").status_code == 422
        assert client.get("/api/usage?offset=-1").status_code == 422
        assert client.get("/api/usage/billing").json()["available"] is True


def test_real_billing_is_not_queried_in_offline_mode(database, settings):
    provider = BillingStub()
    data = BillingReader(database, replace(settings, provider="fake"), provider).read()
    assert data["available"] is False
    assert provider.calls == 0


def test_public_sdk_billing_query_is_cancelled_on_timeout(settings, monkeypatch):
    import modal
    import backend.provider as provider_module

    cancelled = []

    async def slow_summary(**kwargs):
        try:
            await asyncio.sleep(30)
        finally:
            cancelled.append(True)

    workspace = SimpleNamespace(billing=SimpleNamespace(summary=SimpleNamespace(aio=slow_summary)))
    monkeypatch.setattr(modal, "Workspace", SimpleNamespace(from_context=lambda: workspace))
    monkeypatch.setattr(provider_module, "BILLING_QUERY_TIMEOUT_SECONDS", 0.01)
    with pytest.raises(TimeoutError):
        ModalProvider(settings).billing_summary()
    assert cancelled == [True]
