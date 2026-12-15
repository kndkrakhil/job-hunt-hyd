"""SQLite persistence for deduplication, historical tracking, and daily delta comparison."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config_loader import DATA_DIR, ensure_runtime_dirs
from src.models import EvaluatedJob, JobStatus, normalize_url


class JobStorage:
    """Thread-safe SQLite store preventing duplicates and tracking job lifecycle across days."""

    def __init__(self, db_path: Path | None = None) -> None:
        ensure_runtime_dirs()
        self.db_path = db_path or (DATA_DIR / "jobs.db")
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_uid TEXT PRIMARY KEY,
                    official_url_norm TEXT NOT NULL,
                    external_job_id TEXT DEFAULT '',
                    company_name TEXT NOT NULL,
                    job_role TEXT NOT NULL,
                    job_status TEXT NOT NULL,
                    eligibility_status TEXT NOT NULL,
                    overall_rank_score REAL NOT NULL DEFAULT 0.0,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    user_status TEXT NOT NULL DEFAULT 'Not Applied',
                    payload_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_url ON jobs(official_url_norm)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS run_history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_at TEXT NOT NULL,
                    run_date TEXT NOT NULL,
                    sources_checked INTEGER NOT NULL,
                    sources_succeeded INTEGER NOT NULL,
                    total_discovered INTEGER NOT NULL,
                    new_today INTEGER NOT NULL,
                    closed_today INTEGER NOT NULL,
                    eligible_open INTEGER NOT NULL
                )
                """
            )

    @staticmethod
    def today_str() -> str:
        return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")

    def upsert_jobs(self, jobs: list[EvaluatedJob], run_date: str | None = None) -> dict[str, int]:
        """Insert new jobs and update existing ones while preserving first_seen_at and user_status."""
        run_date = run_date or self.today_str()
        stats = {"new_today": 0, "still_open": 0, "closed_today": 0}

        with self._connect() as conn:
            existing_rows = conn.execute(
                "SELECT job_uid, official_url_norm, first_seen_at, user_status, job_status, payload_json FROM jobs"
            ).fetchall()

            by_uid = {r["job_uid"]: dict(r) for r in existing_rows}
            by_url = {r["official_url_norm"]: dict(r) for r in existing_rows if r["official_url_norm"]}

            seen_uids: set[str] = set()
            for job in jobs:
                url_norm = normalize_url(job.official_application_link)
                prev = by_uid.get(job.job_uid) or (by_url.get(url_norm) if url_norm else None)

                # If matched via secondary normalized URL, keep canonical job_uid
                if prev:
                    prev_job = EvaluatedJob.model_validate_json(prev["payload_json"])
                    # Preserve richer description/eligibility if a later scan hit a rate limit
                    if (
                        len(prev_job.job_description or "") > 100
                        and prev_job.job_description != "Not disclosed"
                        and (not job.job_description or job.job_description == "Not disclosed" or len(job.job_description) < 80)
                    ):
                        prev_job.last_seen_at = run_date
                        prev_job.date_verified = job.date_verified
                        prev_job.job_status = job.job_status
                        job = prev_job
                    else:
                        job.job_uid = prev["job_uid"]
                        job.first_seen_at = prev["first_seen_at"]
                        job.last_seen_at = run_date
                        job.is_new_today = prev["first_seen_at"] == run_date
                        job.user_status = prev["user_status"]
                    if prev["job_status"] != "Closed" and job.job_status == "Closed":
                        stats["closed_today"] += 1
                    elif job.job_status == "Open":
                        stats["still_open"] += 1
                else:
                    job.first_seen_at = run_date
                    job.last_seen_at = run_date
                    job.is_new_today = True
                    stats["new_today"] += 1

                if job.job_uid in seen_uids:
                    continue
                seen_uids.add(job.job_uid)

                conn.execute(
                    """
                    INSERT INTO jobs (
                        job_uid, official_url_norm, external_job_id, company_name,
                        job_role, job_status, eligibility_status, overall_rank_score,
                        first_seen_at, last_seen_at, user_status, payload_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_uid) DO UPDATE SET
                        official_url_norm = excluded.official_url_norm,
                        external_job_id = excluded.external_job_id,
                        company_name = excluded.company_name,
                        job_role = excluded.job_role,
                        job_status = excluded.job_status,
                        eligibility_status = excluded.eligibility_status,
                        overall_rank_score = excluded.overall_rank_score,
                        last_seen_at = excluded.last_seen_at,
                        payload_json = excluded.payload_json
                    """,
                    (
                        job.job_uid,
                        url_norm,
                        job.external_job_id,
                        job.company_name,
                        job.job_role,
                        job.job_status,
                        job.eligibility_status,
                        job.overall_rank_score,
                        job.first_seen_at,
                        job.last_seen_at,
                        job.user_status,
                        job.model_dump_json(),
                    ),
                )
        return stats

    def update_verified_statuses(
        self, url_statuses: dict[str, JobStatus], verified_at: str
    ) -> list[EvaluatedJob]:
        """Update job_status for previously active jobs that were re-verified (e.g., now Closed)."""
        newly_closed: list[EvaluatedJob] = []
        with self._connect() as conn:
            rows = conn.execute("SELECT job_uid, payload_json FROM jobs WHERE job_status != 'Closed'").fetchall()
            for row in rows:
                job = EvaluatedJob.model_validate_json(row["payload_json"])
                new_status = url_statuses.get(job.official_application_link)
                if not new_status:
                    continue
                was_open = job.job_status == "Open"
                job.job_status = new_status
                job.date_verified = verified_at
                if was_open and new_status == "Closed":
                    newly_closed.append(job)
                conn.execute(
                    "UPDATE jobs SET job_status = ?, payload_json = ? WHERE job_uid = ?",
                    (new_status, job.model_dump_json(), job.job_uid),
                )
        return newly_closed

    def load_all_jobs(self) -> list[EvaluatedJob]:
        run_date = self.today_str()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json, user_status, first_seen_at, last_seen_at FROM jobs ORDER BY overall_rank_score DESC"
            ).fetchall()
        jobs: list[EvaluatedJob] = []
        for r in rows:
            job = EvaluatedJob.model_validate_json(r["payload_json"])
            job.user_status = r["user_status"]
            job.first_seen_at = r["first_seen_at"]
            job.last_seen_at = r["last_seen_at"]
            job.is_new_today = r["first_seen_at"] == run_date
            jobs.append(job)
        return jobs

    def get_open_urls_to_reverify(self, exclude_seen_date: str) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT payload_json FROM jobs WHERE job_status != 'Closed' AND last_seen_at != ?",
                (exclude_seen_date,),
            ).fetchall()
        urls: list[str] = []
        for r in rows:
            data = json.loads(r["payload_json"])
            if data.get("official_application_link"):
                urls.append(data["official_application_link"])
        return urls

    def update_user_status(self, job_uid: str, user_status: str) -> None:
        with self._connect() as conn:
            row = conn.execute("SELECT payload_json FROM jobs WHERE job_uid = ?", (job_uid,)).fetchone()
            if not row:
                return
            job = EvaluatedJob.model_validate_json(row["payload_json"])
            job.user_status = user_status
            conn.execute(
                "UPDATE jobs SET user_status = ?, payload_json = ? WHERE job_uid = ?",
                (user_status, job.model_dump_json(), job_uid),
            )

    def record_run(
        self,
        sources_checked: int,
        sources_succeeded: int,
        total_discovered: int,
        new_today: int,
        closed_today: int,
        eligible_open: int,
    ) -> None:
        now_ist = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M IST")
        run_date = self.today_str()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO run_history (
                    run_at, run_date, sources_checked, sources_succeeded,
                    total_discovered, new_today, closed_today, eligible_open
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now_ist,
                    run_date,
                    sources_checked,
                    sources_succeeded,
                    total_discovered,
                    new_today,
                    closed_today,
                    eligible_open,
                ),
            )

    def get_run_history(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM run_history ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

