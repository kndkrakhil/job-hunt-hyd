"""End-to-end 3-Agent orchestration pipeline (Agent 1 -> Agent 2 -> Agent 3 -> Storage & Exports)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from src.agents.eligibility_checker import EligibilityCheckerAgent
from src.agents.job_finder import JobFinderAgent
from src.agents.resume_matcher import ResumeMatcherAgent
from src.config_loader import load_candidate_profile, load_companies_config
from src.exporter import export_daily_markdown_summary, export_excel_tracker
from src.models import EvaluatedJob
from src.resume_parser import build_fulltime_queries_from_resume, load_active_resume
from src.static_site import build_static_site
from src.storage import JobStorage


class JobSearchPipeline:
    """Coordinates Agent 1 (Finder), Agent 2 (Eligibility), Agent 3 (Resume Matcher), and exports."""

    def __init__(
        self,
        candidate_cfg: dict[str, Any] | None = None,
        companies_cfg: dict[str, Any] | None = None,
        storage: JobStorage | None = None,
        custom_resume: dict[str, Any] | None = None,
    ) -> None:
        self.candidate_cfg = candidate_cfg or load_candidate_profile()
        self.companies_cfg = companies_cfg or load_companies_config()
        self.storage = storage or JobStorage()
        self.custom_resume = custom_resume if custom_resume is not None else load_active_resume()
        self.finder = JobFinderAgent(self.companies_cfg, self.candidate_cfg)
        self.checker = EligibilityCheckerAgent(self.candidate_cfg)
        self.matcher = ResumeMatcherAgent(
            self.candidate_cfg, self.companies_cfg, custom_resume=self.custom_resume
        )

    def _get_resume_fulltime_queries(self) -> list[str]:
        if self.custom_resume and self.custom_resume.get("fulltime_queries"):
            return list(self.custom_resume["fulltime_queries"])
        return build_fulltime_queries_from_resume(
            self.matcher.resume_corpus,
            self.matcher.candidate_skills,
        )

    def rescore_stored_jobs(self) -> int:
        """Re-score all stored jobs against the active resume and refresh exports."""
        jobs = self.storage.load_all_jobs()
        if not jobs:
            return 0
        rescored = [self.matcher.rescore_evaluated_job(j) for j in jobs]
        self.storage.upsert_jobs(rescored, run_date=self.storage.today_str())
        all_jobs = self.storage.load_all_jobs()
        export_excel_tracker(all_jobs)
        export_daily_markdown_summary(all_jobs, run_date=self.storage.today_str())
        build_static_site(all_jobs)
        return len(all_jobs)

    def evaluate_single_url(self, url: str, save_to_tracker: bool = True) -> EvaluatedJob | None:
        """Fetch any job URL and evaluate eligibility + resume match on demand."""
        raw = asyncio.run(self.finder.inspect_single_url(url))
        if raw is None:
            return None
        elig_status, elig_score, reasons = self.checker.check(raw)
        scored = self.matcher.evaluate_and_rank(raw, elig_status, elig_score, reasons)
        if save_to_tracker:
            self.storage.upsert_jobs([scored], run_date=self.storage.today_str())
            all_jobs = self.storage.load_all_jobs()
            export_excel_tracker(all_jobs)
            export_daily_markdown_summary(all_jobs, run_date=self.storage.today_str())
            build_static_site(all_jobs)
        return scored

    async def run_async(
        self,
        include_linkedin: bool = True,
        include_ddg: bool = True,
        reverify_existing: bool = True,
        fulltime_only: bool = False,
        progress_cb: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        run_date = self.storage.today_str()
        now_ist = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M IST")

        if progress_cb:
            progress_cb("Agent 1 (Job Finder): Searching official career portals & full-time resume matches...")

        raw_jobs = await self.finder.discover_all(
            include_linkedin=include_linkedin,
            include_ddg=include_ddg,
            resume_queries=self._get_resume_fulltime_queries(),
            fulltime_only=fulltime_only,
            progress_cb=progress_cb,
        )

        if progress_cb:
            progress_cb(
                f"Agent 2 (Eligibility Checker): Verifying {len(raw_jobs)} discovered postings..."
            )

        evaluated: list[EvaluatedJob] = []
        for raw in raw_jobs:
            elig_status, elig_score, reasons = self.checker.check(raw)
            scored = self.matcher.evaluate_and_rank(raw, elig_status, elig_score, reasons)
            evaluated.append(scored)

        if progress_cb:
            progress_cb("Agent 3 (Resume Matcher): Ranking & updating duplicate-safe tracker...")

        delta_stats = self.storage.upsert_jobs(evaluated, run_date=run_date)

        newly_closed: list[EvaluatedJob] = []
        if reverify_existing:
            urls_to_check = self.storage.get_open_urls_to_reverify(exclude_seen_date=run_date)
            if urls_to_check:
                if progress_cb:
                    progress_cb(f"Verifying {len(urls_to_check)} previously open links...")
                url_statuses = await self.finder.verify_urls(urls_to_check[:40])
                newly_closed = self.storage.update_verified_statuses(url_statuses, now_ist)

        all_jobs = self.storage.load_all_jobs()
        eligible_open = sum(
            1 for j in all_jobs if j.job_status == "Open" and j.eligibility_status == "Eligible"
        )

        self.storage.record_run(
            sources_checked=self.finder.stats["sources_checked"],
            sources_succeeded=self.finder.stats["sources_succeeded"],
            total_discovered=len(evaluated),
            new_today=delta_stats["new_today"],
            closed_today=delta_stats["closed_today"] + len(newly_closed),
            eligible_open=eligible_open,
        )

        xlsx_path: Path = export_excel_tracker(all_jobs)
        md_path: Path = export_daily_markdown_summary(
            all_jobs, newly_closed=newly_closed, run_date=run_date
        )
        site_dir: Path = build_static_site(all_jobs)

        return {
            "run_at": now_ist,
            "sources_checked": self.finder.stats["sources_checked"],
            "sources_succeeded": self.finder.stats["sources_succeeded"],
            "discovered_count": len(evaluated),
            "new_today": delta_stats["new_today"],
            "still_open": delta_stats["still_open"],
            "closed_today": delta_stats["closed_today"] + len(newly_closed),
            "eligible_open": eligible_open,
            "excel_path": str(xlsx_path),
            "summary_path": str(md_path),
            "site_dir": str(site_dir),
            "errors": self.finder.stats["errors"][:10],
        }

    def run(
        self,
        include_linkedin: bool = True,
        include_ddg: bool = True,
        reverify_existing: bool = True,
        fulltime_only: bool = False,
        progress_cb: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        return asyncio.run(
            self.run_async(
                include_linkedin=include_linkedin,
                include_ddg=include_ddg,
                reverify_existing=reverify_existing,
                fulltime_only=fulltime_only,
                progress_cb=progress_cb,
            )
        )

