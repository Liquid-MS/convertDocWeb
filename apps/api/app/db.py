from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import DATA_DIR, RETAIN_SECONDS

_lock = threading.Lock()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime) -> str:
    return value.isoformat()


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATA_DIR / "jobs.sqlite3", check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    summary TEXT,
                    download_name TEXT,
                    ahead INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    options TEXT
                )
                """
            )
            columns = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
            if "options" not in columns:
                conn.execute("ALTER TABLE jobs ADD COLUMN options TEXT")
            conn.commit()
        finally:
            conn.close()


def job_dir(job_id: str) -> Any:
    return DATA_DIR / "jobs" / job_id


def insert_job(job_id: str, conversion: str, download_name: str, options: dict | None = None) -> None:
    now = utcnow()
    with _lock:
        conn = connect()
        try:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, type, status, progress, download_name, options,
                    created_at, updated_at, expires_at
                ) VALUES (?, ?, 'queued', 0, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    conversion,
                    download_name,
                    json.dumps(options or {}, ensure_ascii=False),
                    iso(now),
                    iso(now),
                    iso(now + timedelta(seconds=RETAIN_SECONDS)),
                ),
            )
            conn.commit()
        finally:
            conn.close()


def update_job(job_id: str, **fields: Any) -> None:
    if not fields:
        return
    fields["updated_at"] = iso(utcnow())
    if "summary" in fields and not isinstance(fields["summary"], str):
        fields["summary"] = json.dumps(fields["summary"], ensure_ascii=False)
    columns = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [job_id]
    with _lock:
        conn = connect()
        try:
            conn.execute(f"UPDATE jobs SET {columns} WHERE id = ?", values)
            conn.commit()
        finally:
            conn.close()


def get_job(job_id: str) -> dict[str, Any] | None:
    with _lock:
        conn = connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        finally:
            conn.close()
    if row is None:
        return None
    data = dict(row)
    if data.get("summary"):
        data["summary"] = json.loads(data["summary"])
    if data.get("options"):
        data["options"] = json.loads(data["options"])
    else:
        data["options"] = {}
    return data


def list_by_status(*statuses: str) -> list[dict[str, Any]]:
    marks = ",".join("?" for _ in statuses)
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                f"SELECT * FROM jobs WHERE status IN ({marks}) ORDER BY created_at",
                statuses,
            ).fetchall()
        finally:
            conn.close()
    return [dict(row) for row in rows]


def queue_ahead(job_id: str) -> int:
    job = get_job(job_id)
    if job is None or job["status"] != "queued":
        return 0
    with _lock:
        conn = connect()
        try:
            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM jobs WHERE status = 'running')
                    + (SELECT COUNT(*) FROM jobs
                       WHERE status = 'queued' AND created_at < ?)
                AS ahead
                """,
                (job["created_at"],),
            ).fetchone()
        finally:
            conn.close()
    return int(row["ahead"]) if row else 0


def expire_due(now: datetime | None = None) -> list[str]:
    current = iso(now or utcnow())
    with _lock:
        conn = connect()
        try:
            rows = conn.execute(
                """
                SELECT id FROM jobs
                WHERE status IN ('succeeded', 'failed')
                  AND expires_at <= ?
                """,
                (current,),
            ).fetchall()
            ids = [row["id"] for row in rows]
            if ids:
                marks = ",".join("?" for _ in ids)
                conn.execute(
                    f"UPDATE jobs SET status = 'expired', error = '结果已过期并删除', updated_at = ? WHERE id IN ({marks})",
                    [current, *ids],
                )
                conn.commit()
        finally:
            conn.close()
    return ids
