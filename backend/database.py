from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .config import Settings
from .measurements import clean_metrics
from .generation import model_for_mode, reference_ids, selected_uploads
from gpu.image_workflow import IMAGE_MODES, normalize_image_parameters
from gpu.options import WORKFLOWS, ORIGINAL


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def referenced_upload_ids(connection) -> set[str]:
    rows = connection.execute("SELECT input_id,end_input_id,reference_image_ids,reference_video_id FROM jobs")
    return {upload_id for row in rows for upload_id, _ in selected_uploads(dict(row))}


class Database:
    def __init__(self, path: Path, settings: Settings | None = None):
        self.path = path
        self.settings = settings or Settings()

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=15000")
        try:
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS uploads (
                    id TEXT PRIMARY KEY, path TEXT NOT NULL, width INTEGER NOT NULL,
                    height INTEGER NOT NULL, bytes INTEGER NOT NULL, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY, status TEXT NOT NULL, prompt TEXT NOT NULL,
                    preset_id TEXT NOT NULL, seed INTEGER NOT NULL, input_id TEXT,
                    created_at TEXT NOT NULL, started_at TEXT, completed_at TEXT,
                    width INTEGER NOT NULL, height INTEGER NOT NULL, num_frames INTEGER NOT NULL,
                    fps INTEGER NOT NULL, error TEXT, call_id TEXT, output_path TEXT,
                    metrics TEXT, FOREIGN KEY(input_id) REFERENCES uploads(id)
                );
                CREATE INDEX IF NOT EXISTS jobs_status_created ON jobs(status, created_at);
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY, expires_at REAL NOT NULL,
                    password_version TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS login_attempts (
                    id INTEGER PRIMARY KEY, client TEXT NOT NULL, created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS login_attempts_client ON login_attempts(client, created_at);
                CREATE TABLE IF NOT EXISTS share_keys (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, key_hash TEXT NOT NULL UNIQUE,
                    enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS usage_ledger (
                    job_id TEXT PRIMARY KEY, status TEXT NOT NULL, created_at TEXT NOT NULL,
                    started_at TEXT, completed_at TEXT, period_at TEXT NOT NULL,
                    preset_id TEXT NOT NULL, model TEXT NOT NULL, gpu TEXT NOT NULL,
                    metrics TEXT, pricing TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS usage_ledger_period ON usage_ledger(period_at);
                CREATE TABLE IF NOT EXISTS billing_cache (
                    period_month TEXT PRIMARY KEY, snapshot TEXT, updated_at TEXT,
                    last_attempt_at REAL NOT NULL DEFAULT 0, refreshing INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT
                );
                """
            )
            db.execute("BEGIN IMMEDIATE")
            migrations = {
                "uploads": {"kind": "TEXT NOT NULL DEFAULT 'image'", "duration": "REAL",
                            "fps": "REAL", "num_frames": "INTEGER", "has_audio": "INTEGER NOT NULL DEFAULT 0",
                            "share_key_id": "TEXT REFERENCES share_keys(id)"},
                "jobs": {"mode": "TEXT", "end_input_id": "TEXT",
                         "workflow": "TEXT NOT NULL DEFAULT 'original'", "gpu": "TEXT",
                         "is_benchmark": "INTEGER NOT NULL DEFAULT 0",
                         "image_parameters": "TEXT",
                         "reference_image_ids": "TEXT NOT NULL DEFAULT '[]'", "reference_video_id": "TEXT",
                         "reference_video_use_audio": "INTEGER NOT NULL DEFAULT 0",
                         "share_key_id": "TEXT REFERENCES share_keys(id)"},
                "sessions": {"share_key_id": "TEXT REFERENCES share_keys(id)"},
            }
            for table, additions in migrations.items():
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                for name, declaration in additions.items():
                    if name not in columns:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")
            db.execute("UPDATE jobs SET mode=CASE WHEN input_id IS NULL THEN 'text' ELSE 'image' END WHERE mode IS NULL")
            db.execute("""UPDATE jobs SET gpu=COALESCE(
                (SELECT gpu FROM usage_ledger WHERE job_id=jobs.id), ?) WHERE gpu IS NULL""", (self.settings.gpu,))
            self.sync_usage(db)

    def record_usage(self, db: sqlite3.Connection, row: sqlite3.Row | dict) -> None:
        # The ledger intentionally has no prompt, file path, image or credential columns.
        # Keep each job's original resource pricing when updating its lifecycle status.
        period_at = row["started_at"] or row["created_at"]
        stamp = datetime.fromisoformat(period_at)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        period_at = stamp.astimezone(timezone.utc).isoformat()
        try:
            metrics = clean_metrics(json.loads(row["metrics"] or "{}"))
        except (ValueError, TypeError):
            metrics = {}
        gpu = dict(row).get("gpu") or self.settings.gpu
        # Existing snapshots include retired GPUs and their original rates.
        snapshot = db.execute("SELECT pricing FROM usage_ledger WHERE job_id=?", (row["id"],)).fetchone()
        pricing = snapshot["pricing"] if snapshot else json.dumps(self.settings.pricing_snapshot(gpu))
        db.execute(
            """INSERT INTO usage_ledger
            (job_id,status,created_at,started_at,completed_at,period_at,preset_id,model,gpu,metrics,pricing)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(job_id) DO UPDATE SET status=excluded.status,
                started_at=excluded.started_at, completed_at=excluded.completed_at,
                period_at=excluded.period_at, metrics=excluded.metrics""",
            (row["id"], row["status"], row["created_at"], row["started_at"], row["completed_at"],
             period_at, row["preset_id"], model_for_mode(dict(row).get("mode") or "text", dict(row).get("workflow", ORIGINAL)), gpu, json.dumps(metrics) if metrics else None,
             pricing),
        )

    def sync_usage(self, connection: sqlite3.Connection | None = None) -> None:
        if connection is None:
            with self.connection() as connection:
                self.sync_usage(connection)
            return
        for row in connection.execute("SELECT * FROM jobs").fetchall():
            self.record_usage(connection, row)

    def job(self, job_id: str) -> dict | None:
        with self.connection() as db:
            row = db.execute("""SELECT jobs.*, COALESCE(uploads.has_audio, 0) AS reference_video_has_audio,
                                    share_keys.name AS owner_name
                             FROM jobs LEFT JOIN uploads ON uploads.id=jobs.reference_video_id
                             LEFT JOIN share_keys ON share_keys.id=jobs.share_key_id WHERE jobs.id=?""",
                             (job_id,)).fetchone()
            return dict(row) if row else None

    def update_job(self, job_id: str, **changes) -> None:
        allowed = {"status", "started_at", "completed_at", "error", "call_id", "output_path", "metrics"}
        if not changes or not changes.keys() <= allowed:
            raise ValueError("不支持的任务更新字段")
        with self.connection() as db:
            assignments = ", ".join(f"{key} = ?" for key in changes)
            db.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", (*changes.values(), job_id))
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
            if row:
                self.record_usage(db, row)

    def claim_or_resume(self) -> dict | None:
        with self.connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                """SELECT * FROM jobs WHERE status IN ('starting','running','recovering')
                   ORDER BY (status='recovering'), created_at LIMIT 1"""
            ).fetchone()
            if row:
                return dict(row)
            row = db.execute("SELECT * FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE jobs SET status='starting', started_at=? WHERE id=?", (now(), row["id"]))
                claimed = db.execute("SELECT * FROM jobs WHERE id=?", (row["id"],)).fetchone()
                self.record_usage(db, claimed)
                return dict(claimed)
            return None

    def recover_uncertain_dispatches(self) -> None:
        with self.connection() as db:
            db.execute(
                """UPDATE jobs SET status='failed', completed_at=?, error=?
                WHERE status IN ('starting','running') AND call_id IS NULL""",
                (now(), "服务曾在提交任务时中断，无法确认远端是否已开始。为避免重复计费，未自动重试；请先检查 Modal 任务。"),
            )
            self.sync_usage(db)


def public_job(row: dict) -> dict:
    keys = (
        "id", "status", "prompt", "preset_id", "seed", "input_id", "created_at",
        "started_at", "completed_at", "width", "height", "num_frames", "fps", "error",
    )
    result = {key: row[key] for key in keys}
    result["owner_name"] = "管理员" if row["share_key_id"] is None else row["owner_name"]
    result["mode"] = row.get("mode") or ("image" if row.get("input_id") else "text")
    result["end_input_id"] = row.get("end_input_id")
    result["reference_image_ids"] = reference_ids(row)
    result["reference_video_id"] = row.get("reference_video_id")
    result["reference_video_use_audio"] = bool(row.get("reference_video_use_audio", False))
    result["reference_video_has_audio"] = bool(row.get("reference_video_has_audio", False))
    result["can_recover"] = row["status"] == "failed" and bool(row.get("call_id"))
    result["model"] = model_for_mode(result["mode"], row.get("workflow", ORIGINAL))
    result["gpu"] = row.get("gpu")
    result["workflow"] = row.get("workflow", ORIGINAL)
    result["workflow_label"] = WORKFLOWS[result["workflow"]]
    result["is_benchmark"] = bool(row.get("is_benchmark"))
    done = row["status"] == "succeeded"
    is_image = result["mode"] in IMAGE_MODES
    result["image_parameters"] = normalize_image_parameters(
        result["workflow"], result["mode"], json.loads(row["image_parameters"]) if row.get("image_parameters") is not None else None,
    ) if is_image else None
    result["output_type"] = "image" if is_image else "video"
    result["image_url"] = f"/api/jobs/{row['id']}/image" if done and is_image else None
    result["video_url"] = f"/api/jobs/{row['id']}/video" if done and not is_image else None
    result["download_url"] = f"/api/jobs/{row['id']}/download" if done else None
    result["metrics"] = json.loads(row["metrics"]) if row.get("metrics") else None
    return result
