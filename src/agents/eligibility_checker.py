"""Agent 2: Eligibility Checker — strict 2026 graduate, 0-1 yr exp, paid-only, and Hyderabad filter."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from src.models import EligibilityStatus, RawJobPosting


ACTIVE_ENROLMENT_DISQUALIFIERS = [
    r"currently\s+enrolled",
    r"must\s+be\s+(?:a\s+)?(?:current|currently\s+enrolled)\s+student",
    r"pursuing\s+(?:a\s+)?(?:b\.?\s*tech|b\.?\s*e\.?|bachelor|master|degree)",
    r"must\s+return\s+to\s+(?:school|college|university)",
    r"returning\s+to\s+(?:school|college|university)",
    r"graduating\s+in\s+(?:2027|2028|2029)",
    r"(?:2027|2028|2029)\s*(?:batch|pass\s*out|graduates?)",
    r"pre[\s-]?final\s+year",
    r"penultimate\s+year",
    r"active\s+student\s+status\s+(?:is\s+)?(?:required|mandatory)",
    r"(?:summer|winter|spring|fall)\s+202[789]",
    r"\bph\.?d\.?\b",
    r"\bdoctorate\b",
]

GRADUATE_WELCOME_MARKERS = [
    r"2026\s*(?:batch|pass\s*out|graduate|graduating)",
    r"recent\s+graduate",
    r"new\s+grad",
    r"fresh\s+graduate",
    r"fresher",
    r"graduate\s+engineer\s+trainee",
    r"entry[\s-]level",
    r"b\.?\s*tech\s*/?\s*b\.?\s*e\.?\s*(?:graduate|completed|in\s+ece|in\s+cs)",
]


class EligibilityCheckerAgent:
    """Evaluates whether a 2026 B.Tech ECE completed graduate in Hyderabad is strictly eligible."""

    def __init__(self, candidate_cfg: dict[str, Any]) -> None:
        self.candidate_cfg = candidate_cfg
        loc_cfg = candidate_cfg.get("location_filters", {})
        self.approved_hyd = [a.lower() for a in loc_cfg.get("approved_hyderabad_areas", [])]
        self.excluded_cities = [c.lower() for c in loc_cfg.get("excluded_cities", [])]
        self.llm_cfg = candidate_cfg.get("llm_settings", {})

    def check(self, job: RawJobPosting) -> tuple[EligibilityStatus, float, list[str]]:
        """Return (eligibility_status, fresher_eligibility_score_0_to_100, reasons)."""
        reasons: list[str] = []
        hard_fail = False
        unclear_flags = 0

        text = f"{job.job_role}\n{job.graduation_eligibility}\n{job.required_experience}\n{job.job_description}"
        lower_text = text.lower()
        lower_loc = job.location.lower()

        # 1. Posting open/closed check
        if job.job_status == "Closed":
            hard_fail = True
            reasons.append("Job posting appears closed or no longer accepting applications.")

        # 2. Location check (strict Hyderabad / Telangana or Hyderabad-eligible Remote)
        has_hyd = any(area in lower_loc for area in self.approved_hyd)
        has_excluded_city = any(city in lower_loc for city in self.excluded_cities)
        is_india_remote = (
            job.work_mode == "Remote" or "remote" in lower_loc
        ) and any(tok in lower_loc for tok in ("india", "hyderabad", "telangana", "anywhere"))

        if has_hyd:
            reasons.append(f"Location verified for Hyderabad region ({job.location}).")
        elif is_india_remote and not has_excluded_city:
            reasons.append(f"Remote role available to Hyderabad/India applicants ({job.location}).")
        elif has_excluded_city:
            hard_fail = True
            reasons.append(f"Location '{job.location}' is outside Hyderabad (excluded city).")
        else:
            unclear_flags += 1
            reasons.append(f"Location '{job.location}' could not be confirmed as Hyderabad.")

        # 3. Paid vs unpaid internship check
        if job.job_type == "Internship":
            if job.salary_stipend.lower() == "unpaid" or re.search(r"\bunpaid\b", lower_text):
                hard_fail = True
                reasons.append("Unpaid internship excluded by candidate policy.")

        # 4. Experience requirement check (strictly <= 1 year minimum)
        min_exp = self._extract_min_years_experience(job.required_experience, text)
        if min_exp is not None:
            if min_exp > 1.0:
                hard_fail = True
                reasons.append(f"Requires {min_exp:g}+ years experience (exceeds 0-1 year fresher limit).")
            else:
                reasons.append(f"Experience requirement fits 0-1 year profile ({job.required_experience}).")
        else:
            if any(re.search(p, lower_text) for p in GRADUATE_WELCOME_MARKERS):
                reasons.append("Entry-level / fresher / graduate friendly wording found.")
            else:
                unclear_flags += 1
                reasons.append("Years of experience not disclosed; needs quick confirmation.")

        # 5. Completed 2026 graduate vs active student status check
        disq_match = next((p for p in ACTIVE_ENROLMENT_DISQUALIFIERS if re.search(p, lower_text)), None)
        if disq_match:
            hard_fail = True
            reasons.append("Excludes completed 2026 graduates (requires active enrolment or 2027/2028 batch).")
        elif job.job_type == "Internship":
            if any(re.search(p, lower_text) for p in GRADUATE_WELCOME_MARKERS):
                reasons.append("Internship accepts fresh graduates / 2026 batch.")
            else:
                unclear_flags += 1
                reasons.append(
                    "Internship does not explicitly confirm completed 2026 graduates are eligible."
                )

        # Optional free local Ollama tie-breaker on Unclear postings
        if not hard_fail and unclear_flags > 0 and self.llm_cfg.get("ollama_enabled"):
            ollama_verdict = self._ollama_verify(job)
            if ollama_verdict:
                status, note = ollama_verdict
                reasons.append(f"Local Ollama check: {note}")
                if status == "Ineligible":
                    hard_fail = True
                elif status == "Eligible":
                    unclear_flags = 0

        if hard_fail:
            return "Ineligible", 0.0, reasons
        if unclear_flags > 0:
            return "Unclear", 50.0, reasons
        return "Eligible", 100.0, reasons

    @staticmethod
    def _extract_min_years_experience(req_exp: str, full_text: str) -> float | None:
        """Extract minimum required years of experience if explicitly stated."""
        # Check explicit req_exp field first, then experience-related sentences
        candidates = [req_exp]
        for line in full_text.splitlines():
            if any(k in line.lower() for k in ("experience", "years", "yrs", "fresher")):
                candidates.append(line)

        for chunk in candidates:
            if not chunk or chunk == "Not disclosed":
                continue
            # Match ranges like 0-1 years, 2-4 years, 1 to 3 years
            m_range = re.search(r"(\d+(?:\.\d+)?)\s*[-–to]+\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", chunk, re.I)
            if m_range:
                return float(m_range.group(1))
            # Match single minimum like 2+ years, minimum 3 years
            m_single = re.search(r"(?:minimum|min\.?|at least)?\s*(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", chunk, re.I)
            if m_single:
                val = float(m_single.group(1))
                # Avoid false positives like "2026 years" or "10 years old company"
                if val <= 15:
                    return val
            if re.search(r"\b(fresher|entry[\s-]level|new grad|0\s*years?)\b", chunk, re.I):
                return 0.0
        return None

    def _ollama_verify(self, job: RawJobPosting) -> tuple[EligibilityStatus, str] | None:
        """Optional zero-cost local Ollama verification for ambiguous jobs."""
        base_url = str(self.llm_cfg.get("ollama_base_url", "http://localhost:11434")).rstrip("/")
        model = str(self.llm_cfg.get("ollama_model", "llama3.2"))
        prompt = (
            "You are a strict job eligibility checker for a COMPLETED 2026 B.Tech ECE graduate "
            "(0-1 years experience, based in Hyderabad, paid roles only, no active student status).\n"
            f"Company: {job.company_name}\nRole: {job.job_role}\nLocation: {job.location}\n"
            f"Description:\n{job.job_description[:1800]}\n\n"
            'Respond ONLY with JSON: {"status": "Eligible"|"Unclear"|"Ineligible", "reason": "short 1 sentence"}'
        )
        try:
            resp = httpx.post(
                f"{base_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False, "format": "json"},
                timeout=12.0,
            )
            if resp.status_code != 200:
                return None
            payload = json.loads(resp.json().get("response", "{}"))
            status = payload.get("status")
            reason = str(payload.get("reason", "")).strip()
            if status in ("Eligible", "Unclear", "Ineligible") and reason:
                return status, reason
        except Exception:
            return None
        return None

