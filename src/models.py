"""Shared Pydantic data models for the Hyderabad AI/ML Fresher Job Search Agent."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Literal
from urllib.parse import urlparse, urlunparse

from pydantic import BaseModel, Field


JobStatus = Literal["Open", "Closed", "Unverified"]
EligibilityStatus = Literal["Eligible", "Unclear", "Ineligible"]
JobType = Literal["Internship", "Full-time", "Trainee"]
WorkMode = Literal["Work from Office", "Hybrid", "Remote", "Not disclosed"]


def normalize_url(url: str) -> str:
    """Strip tracking query parameters and trailing slashes for stable deduplication."""
    if not url:
        return ""
    parsed = urlparse(url.strip())
    clean_path = parsed.path.rstrip("/")
    # Keep essential query params for ATS systems that identify jobs by query id (e.g. gh_jid)
    keep_query = ""
    if parsed.query and any(k in parsed.query.lower() for k in ("gh_jid=", "jobid=", "id=", "jk=")):
        keep_query = parsed.query
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), clean_path, "", keep_query, ""))


def compute_job_uid(company: str, title: str, official_url: str, external_id: str = "") -> str:
    """Compute a deterministic unique identifier to prevent duplicate listings."""
    norm_url = normalize_url(official_url)
    if norm_url:
        basis = f"url::{norm_url}"
    elif external_id:
        basis = f"id::{company.strip().lower()}::{external_id.strip().lower()}"
    else:
        slug_company = re.sub(r"[^a-z0-9]+", "", company.lower())
        slug_title = re.sub(r"[^a-z0-9]+", "", title.lower())
        basis = f"slug::{slug_company}::{slug_title}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:20]


class RawJobPosting(BaseModel):
    """Output produced by Agent 1 (Job Finder) before eligibility and resume scoring."""

    company_name: str
    job_role: str
    job_type: JobType = "Full-time"
    location: str = "Not disclosed"
    work_mode: WorkMode = "Not disclosed"
    required_experience: str = "Not disclosed"
    graduation_eligibility: str = "Not disclosed"
    required_skills: list[str] = Field(default_factory=list)
    salary_stipend: str = "Not disclosed"
    posting_date: str = "Not disclosed"
    application_deadline: str = "Not disclosed"
    job_description: str = ""
    official_application_link: str
    job_status: JobStatus = "Unverified"
    source_link: str
    date_verified: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M IST")
    )
    external_job_id: str = ""
    source_platform: str = "Official Career Page"
    company_tier: Literal["mnc", "product", "startup", "other"] = "other"

    @property
    def job_uid(self) -> str:
        return compute_job_uid(
            self.company_name,
            self.job_role,
            self.official_application_link,
            self.external_job_id,
        )


class EvaluatedJob(BaseModel):
    """Complete record after Agent 2 (Eligibility Checker) and Agent 3 (Resume Matcher)."""

    job_uid: str
    company_name: str
    job_role: str
    job_type: JobType
    location: str
    work_mode: WorkMode
    required_experience: str
    graduation_eligibility: str
    required_skills: str
    salary_stipend: str
    posting_date: str
    application_deadline: str
    job_description: str
    official_application_link: str
    job_status: JobStatus
    eligibility_status: EligibilityStatus
    source_link: str
    date_verified: str

    # Agent 2 & Agent 3 metadata
    external_job_id: str = ""
    source_platform: str = "Official Career Page"
    company_tier: str = "other"
    eligibility_reasons: list[str] = Field(default_factory=list)
    skills_match_score: float = 0.0
    fresher_eligibility_score: float = 0.0
    company_reputation_score: float = 0.0
    salary_growth_score: float = 0.0
    overall_rank_score: float = 0.0
    matched_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    resume_keywords_to_highlight: list[str] = Field(default_factory=list)

    # Historical tracking
    first_seen_at: str = ""
    last_seen_at: str = ""
    is_new_today: bool = True
    user_status: str = "Not Applied"

    def to_spreadsheet_row(self) -> dict[str, str]:
        """Return exact 17-column dictionary ordered per Section 7 specification."""
        return {
            "Company Name": self.company_name,
            "Job Role": self.job_role,
            "Job Type": self.job_type,
            "Location": self.location,
            "Work Mode": self.work_mode,
            "Required Experience": self.required_experience,
            "Graduation Eligibility": self.graduation_eligibility,
            "Required Skills": self.required_skills,
            "Salary / Stipend": self.salary_stipend,
            "Posting Date": self.posting_date,
            "Application Deadline": self.application_deadline,
            "Job Description": self.job_description[:1200],
            "Official Application Link": self.official_application_link,
            "Job Status": self.job_status,
            "Eligibility Status": self.eligibility_status,
            "Source Link": self.source_link,
            "Date Verified": self.date_verified,
        }

