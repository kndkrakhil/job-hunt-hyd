"""Agent 1: Job Finder — discovers and verifies live AI/ML fresher jobs from free official ATS & job APIs."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import parse_qs, unquote, urlparse

import httpx
from bs4 import BeautifulSoup

from src.extractors import (
    detect_closed_posting,
    extract_deadline,
    extract_experience,
    extract_graduation_eligibility,
    extract_salary_stipend,
    extract_skills,
    html_to_clean_text,
    infer_job_type,
    infer_work_mode,
    is_target_role_title,
)
from src.models import JobStatus, RawJobPosting

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-IN,en;q=0.9",
}

HYD_PREFILTER_TOKENS = (
    "hyderabad",
    "hitec",
    "hi-tech",
    "gachibowli",
    "madhapur",
    "financial district",
    "nanakramguda",
    "kondapur",
    "manikonda",
    "secunderabad",
    "telangana",
    "remote - india",
    "india - remote",
    "india (remote)",
    "anywhere in india",
)


def _now_ist() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M IST")


def _location_looks_relevant(location_text: str) -> bool:
    if not location_text:
        return False
    lower = location_text.lower()
    return any(tok in lower for tok in HYD_PREFILTER_TOKENS)


def _format_iso_date(raw: str | int | float | None) -> str:
    if not raw:
        return "Not disclosed"
    if isinstance(raw, (int, float)):
        # Epoch ms (Lever) or seconds
        ts = raw / 1000.0 if raw > 1e11 else float(raw)
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except (ValueError, OSError):
            return "Not disclosed"
    raw_str = str(raw).strip()
    m = re.match(r"(\d{4}-\d{2}-\d{2})", raw_str)
    if m:
        return m.group(1)
    return raw_str[:30]


class JobFinderAgent:
    """Discovers and verifies real, currently open job postings using zero-cost public sources."""

    def __init__(
        self,
        companies_cfg: dict[str, Any],
        candidate_cfg: dict[str, Any],
        timeout_seconds: float = 15.0,
        max_concurrency: int = 6,
    ) -> None:
        self.companies_cfg = companies_cfg
        self.candidate_cfg = candidate_cfg
        self.timeout = timeout_seconds
        self.semaphore = asyncio.Semaphore(max_concurrency)
        self.stats: dict[str, Any] = {
            "sources_checked": 0,
            "sources_succeeded": 0,
            "raw_candidates": 0,
            "errors": [],
        }

    async def discover_all(
        self,
        include_linkedin: bool = True,
        include_ddg: bool = True,
        resume_queries: list[str] | None = None,
        fulltime_only: bool = False,
        progress_cb: Callable[[str], None] | None = None,
    ) -> list[RawJobPosting]:
        """Run all free public ATS and job board discovery tasks concurrently."""
        self.stats = {"sources_checked": 0, "sources_succeeded": 0, "raw_candidates": 0, "errors": []}

        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            tasks: list[asyncio.Task[list[RawJobPosting]]] = []

            for entry in self.companies_cfg.get("greenhouse_boards", []):
                tasks.append(asyncio.create_task(self._fetch_greenhouse(client, entry)))

            for entry in self.companies_cfg.get("lever_boards", []):
                tasks.append(asyncio.create_task(self._fetch_lever(client, entry)))

            for entry in self.companies_cfg.get("ashby_boards", []):
                tasks.append(asyncio.create_task(self._fetch_ashby(client, entry)))

            for entry in self.companies_cfg.get("workday_boards", []):
                if not entry.get("disabled"):
                    tasks.append(asyncio.create_task(self._fetch_workday(client, entry)))

            for entry in self.companies_cfg.get("smartrecruiters_boards", []):
                tasks.append(asyncio.create_task(self._fetch_smartrecruiters(client, entry)))

            for entry in self.companies_cfg.get("eightfold_boards", []):
                tasks.append(asyncio.create_task(self._fetch_eightfold(client, entry)))

            for entry in self.companies_cfg.get("oracle_cloud_boards", []):
                tasks.append(asyncio.create_task(self._fetch_oracle_cloud(client, entry)))

            amazon_cfg = self.companies_cfg.get("amazon_jobs", {})
            if amazon_cfg.get("enabled"):
                for q in amazon_cfg.get("queries", ["AI", "Python"])[:5]:
                    tasks.append(asyncio.create_task(self._fetch_amazon_jobs(client, q)))

            if include_linkedin:
                base_keywords = self.companies_cfg.get("search_queries", {}).get("linkedin_keywords", [])
                for kw in base_keywords[:5]:
                    tasks.append(
                        asyncio.create_task(
                            self._fetch_linkedin_guest(
                                client,
                                kw,
                                job_type_filter="F" if fulltime_only else None,
                            )
                        )
                    )
                # Dedicated resume-driven Full-time entry-level searches (f_JT=F, f_E=2)
                for r_kw in (resume_queries or [])[:5]:
                    tasks.append(
                        asyncio.create_task(
                            self._fetch_linkedin_guest(
                                client,
                                r_kw,
                                job_type_filter="F",
                                exp_levels="2",
                            )
                        )
                    )

            if include_ddg:
                queries = self.companies_cfg.get("search_queries", {}).get("ddg_ats_queries", [])
                for q in queries[:4]:
                    tasks.append(asyncio.create_task(self._fetch_ddg_ats(client, q)))

            if progress_cb:
                progress_cb(f"Agent 1: Querying {len(tasks)} free career sources...")

            results: list[RawJobPosting] = []
            for coro in asyncio.as_completed(tasks):
                batch = await coro
                results.extend(batch)

        if fulltime_only:
            results = [r for r in results if r.job_type in ("Full-time", "Trainee")]

        # Deduplicate raw postings by job_uid before Agent 2
        deduped: dict[str, RawJobPosting] = {}
        for item in results:
            deduped.setdefault(item.job_uid, item)

        self.stats["raw_candidates"] = len(deduped)
        return list(deduped.values())

    async def verify_urls(self, urls: list[str]) -> dict[str, JobStatus]:
        """Re-check previously stored URLs to detect closed or expired postings."""
        statuses: dict[str, JobStatus] = {}
        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            tasks = [self._check_single_url(client, url) for url in urls if url]
            for url, status in await asyncio.gather(*tasks):
                statuses[url] = status
        return statuses

    async def _check_single_url(self, client: httpx.AsyncClient, url: str) -> tuple[str, JobStatus]:
        async with self.semaphore:
            try:
                resp = await client.get(url)
                if resp.status_code in (404, 410):
                    return url, "Closed"
                if resp.status_code >= 400:
                    return url, "Unverified"
                text = html_to_clean_text(resp.text[:15000])
                if detect_closed_posting(text):
                    return url, "Closed"
                return url, "Open"
            except Exception:
                return url, "Unverified"

    async def _fetch_greenhouse(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        self.stats["sources_checked"] += 1
        board = entry["board"]
        company = entry["company"]
        tier = entry.get("tier", "other")
        api_url = f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(api_url)
                if resp.status_code != 200:
                    return out
                data = resp.json()
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"Greenhouse {company}: {exc}")
                return out

        for job in data.get("jobs", []):
            title = str(job.get("title", "")).strip()
            loc = str((job.get("location") or {}).get("name") or "").strip()
            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            text = html_to_clean_text(job.get("content", ""))
            apply_url = str(job.get("absolute_url") or "").strip()
            if not apply_url:
                continue

            status: JobStatus = "Closed" if detect_closed_posting(text) else "Open"
            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc or "Not disclosed",
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(job.get("updated_at")),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=apply_url,
                    job_status=status,
                    source_link=f"https://boards.greenhouse.io/{board}",
                    date_verified=_now_ist(),
                    external_job_id=str(job.get("id", "")),
                    source_platform="Greenhouse Official ATS",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_lever(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        self.stats["sources_checked"] += 1
        board = entry["board"]
        company = entry["company"]
        tier = entry.get("tier", "other")
        api_url = f"https://api.lever.co/v0/postings/{board}?mode=json"
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(api_url)
                if resp.status_code != 200:
                    return out
                postings = resp.json()
                if not isinstance(postings, list):
                    return out
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"Lever {company}: {exc}")
                return out

        for job in postings:
            title = str(job.get("text", "")).strip()
            cats = job.get("categories") or {}
            loc = str(cats.get("location") or "").strip()
            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            parts = [str(job.get("descriptionPlain", ""))]
            for lst in job.get("lists") or []:
                parts.append(str(lst.get("text", "")))
                parts.append(html_to_clean_text(str(lst.get("content", ""))))
            parts.append(str(job.get("additionalPlain", "")))
            text = "\n".join(p for p in parts if p).strip()

            apply_url = str(job.get("hostedUrl") or job.get("applyUrl") or "").strip()
            if not apply_url:
                continue

            workplace = str(job.get("workplaceType") or "")
            work_mode = infer_work_mode(f"{loc} {workplace}", text)
            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc or "Not disclosed",
                    work_mode=work_mode,
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(job.get("createdAt")),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=apply_url,
                    job_status="Closed" if detect_closed_posting(text) else "Open",
                    source_link=f"https://jobs.lever.co/{board}",
                    date_verified=_now_ist(),
                    external_job_id=str(job.get("id", "")),
                    source_platform="Lever Official ATS",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_ashby(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        self.stats["sources_checked"] += 1
        board = entry["board"]
        company = entry["company"]
        tier = entry.get("tier", "other")
        api_url = f"https://api.ashbyhq.com/posting-api/job-board/{board}"
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(api_url)
                if resp.status_code != 200:
                    return out
                data = resp.json()
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"Ashby {company}: {exc}")
                return out

        for job in data.get("jobs", []):
            title = str(job.get("title", "")).strip()
            loc = str(job.get("location") or "").strip()
            if job.get("isRemote") and "india" in loc.lower():
                loc = f"{loc} (Remote)"
            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            text = str(job.get("descriptionPlain") or html_to_clean_text(job.get("descriptionHtml", "")))
            apply_url = str(job.get("jobUrl") or job.get("applyUrl") or "").strip()
            if not apply_url:
                continue

            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc or "Not disclosed",
                    work_mode="Remote" if job.get("isRemote") else infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(job.get("publishedDate")),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=apply_url,
                    job_status="Open" if job.get("isListed", True) else "Closed",
                    source_link=f"https://jobs.ashbyhq.com/{board}",
                    date_verified=_now_ist(),
                    external_job_id=str(job.get("id", "")),
                    source_platform="Ashby Official ATS",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_workday(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        self.stats["sources_checked"] += 1
        company = entry["company"]
        host = entry["host"]
        tenant = entry["tenant"]
        site = entry["site"]
        tier = entry.get("tier", "mnc")
        api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
        out: list[RawJobPosting] = []

        payload = {"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": "Hyderabad"}
        async with self.semaphore:
            try:
                resp = await client.post(
                    api_url,
                    json=payload,
                    headers={"Content-Type": "application/json", "Accept": "application/json"},
                )
                if resp.status_code != 200:
                    return out
                data = resp.json()
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"Workday {company}: {exc}")
                return out

        candidates = []
        for job in data.get("jobPostings", []):
            title = str(job.get("title", "")).strip()
            loc = str(job.get("locationsText") or "").strip()
            ext_path = str(job.get("externalPath") or "").strip()
            if ext_path and is_target_role_title(title) and (_location_looks_relevant(loc) or not loc):
                candidates.append(job)

        # Fetch full details for matching candidates (capped politely)
        for job in candidates[:12]:
            ext_path = job["externalPath"]
            detail_api = f"https://{host}/wday/cxs/{tenant}/{site}{ext_path}"
            public_url = f"https://{host}/en-US/{site}{ext_path}"
            async with self.semaphore:
                try:
                    d_resp = await client.get(detail_api, headers={"Accept": "application/json"})
                    if d_resp.status_code != 200:
                        continue
                    info = d_resp.json().get("jobPostingInfo", {})
                except Exception:
                    continue

            loc = str(info.get("location") or job.get("locationsText") or "").strip()
            if not _location_looks_relevant(loc):
                continue

            title = str(info.get("title") or job.get("title") or "").strip()
            text = html_to_clean_text(str(info.get("jobDescription") or ""))
            official_url = str(info.get("externalUrl") or public_url).strip()
            posted = _format_iso_date(info.get("startDate") or job.get("postedOn"))
            req_id = str(info.get("jobReqId") or ext_path.split("/")[-1])

            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc,
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=posted,
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=official_url,
                    job_status="Closed" if detect_closed_posting(text) else "Open",
                    source_link=f"https://{host}/en-US/{site}",
                    date_verified=_now_ist(),
                    external_job_id=req_id,
                    source_platform="Workday Official Portal",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_smartrecruiters(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        self.stats["sources_checked"] += 1
        company = entry["company"]
        company_id = entry["company_id"]
        tier = entry.get("tier", "mnc")
        api_url = f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings?q=Hyderabad&limit=25"
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(api_url)
                if resp.status_code != 200:
                    return out
                data = resp.json()
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"SmartRecruiters {company}: {exc}")
                return out

        for job in data.get("content", []):
            title = str(job.get("name", "")).strip()
            loc_obj = job.get("location") or {}
            loc = ", ".join(p for p in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if p)
            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            posting_id = str(job.get("id", ""))
            detail_url = f"https://api.smartrecruiters.com/v1/companies/{company_id}/postings/{posting_id}"
            text = ""
            apply_url = f"https://jobs.smartrecruiters.com/{company_id}/{posting_id}"
            async with self.semaphore:
                try:
                    d_resp = await client.get(detail_url)
                    if d_resp.status_code == 200:
                        d_json = d_resp.json()
                        sections = (d_json.get("jobAd") or {}).get("sections") or {}
                        parts = [
                            html_to_clean_text(str((sec or {}).get("text", "")))
                            for sec in sections.values()
                            if isinstance(sec, dict)
                        ]
                        text = "\n".join(parts)
                        apply_url = str(d_json.get("applyUrl") or d_json.get("postingUrl") or apply_url)
                except Exception:
                    pass

            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc or "Hyderabad",
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(job.get("releasedDate")),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=apply_url,
                    job_status="Closed" if detect_closed_posting(text) else "Open",
                    source_link=f"https://careers.smartrecruiters.com/{company_id}",
                    date_verified=_now_ist(),
                    external_job_id=posting_id,
                    source_platform="SmartRecruiters Official ATS",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_linkedin_guest(
        self,
        client: httpx.AsyncClient,
        keywords: str,
        job_type_filter: str | None = None,
        exp_levels: str = "1,2",
    ) -> list[RawJobPosting]:
        """Fetch public LinkedIn guest job search results (no login/token needed)."""
        self.stats["sources_checked"] += 1
        search_url = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
        params: dict[str, Any] = {
            "keywords": keywords,
            "location": "Hyderabad, Telangana, India",
            "f_TPR": "r604800",  # Last 7 days
            "f_E": exp_levels,  # 1=Internship, 2=Entry level
            "start": 0,
        }
        if job_type_filter:
            params["f_JT"] = job_type_filter  # F=Full-time, I=Internship
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(search_url, params=params)
                if resp.status_code != 200:
                    return out
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"LinkedIn '{keywords}': {exc}")
                return out

        soup = BeautifulSoup(resp.text, "lxml")
        cards = soup.select("li")
        mnc_names = {c.lower() for c in self.companies_cfg.get("top_mncs", [])}

        for card in cards[:10]:
            title_el = card.select_one("h3.base-search-card__title")
            company_el = card.select_one("h4.base-search-card__subtitle")
            loc_el = card.select_one("span.job-search-card__location")
            link_el = card.select_one("a.base-card__full-link")
            time_el = card.select_one("time")

            if not (title_el and company_el and link_el):
                continue

            title = title_el.get_text(strip=True)
            company = company_el.get_text(strip=True)
            loc = loc_el.get_text(strip=True) if loc_el else "Hyderabad"
            href = str(link_el.get("href", "")).split("?")[0]
            posted = str(time_el.get("datetime", "Not disclosed")) if time_el else "Not disclosed"

            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            job_id_match = re.search(r"-(\d+)/?$", href)
            job_id = job_id_match.group(1) if job_id_match else ""

            # Fetch public posting detail for description & direct external apply link
            text = ""
            official_url = href
            status: JobStatus = "Open"
            if job_id:
                detail_url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
                async with self.semaphore:
                    try:
                        d_resp = await client.get(detail_url)
                        if d_resp.status_code == 200:
                            d_soup = BeautifulSoup(d_resp.text, "lxml")
                            desc_box = d_soup.select_one("div.show-more-less-html__markup")
                            if desc_box:
                                text = html_to_clean_text(str(desc_box))
                            ext_apply = d_soup.select_one("a.apply-button")
                            if ext_apply and ext_apply.get("href"):
                                raw_ext = str(ext_apply["href"])
                                # Extract actual target URL if wrapped in LinkedIn redirect
                                parsed_ext = urlparse(raw_ext)
                                qs = parse_qs(parsed_ext.query)
                                if "url" in qs:
                                    official_url = unquote(qs["url"][0])
                            if detect_closed_posting(text):
                                status = "Closed"
                        elif d_resp.status_code in (404, 410):
                            status = "Closed"
                    except Exception:
                        pass

            tier = "mnc" if company.lower() in mnc_names else "other"
            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc,
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=posted,
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=official_url,
                    job_status=status,
                    source_link=href,
                    date_verified=_now_ist(),
                    external_job_id=job_id,
                    source_platform="LinkedIn Public Jobs",
                    company_tier=tier,  # type: ignore[arg-type]
                )
            )
        return out

    async def _fetch_ddg_ats(self, client: httpx.AsyncClient, query: str) -> list[RawJobPosting]:
        """Use DuckDuckGo HTML search (no API key) to discover direct ATS links, then verify live."""
        self.stats["sources_checked"] += 1
        out: list[RawJobPosting] = []
        async with self.semaphore:
            try:
                resp = await client.post(
                    "https://html.duckduckgo.com/html/",
                    data={"q": query},
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
                if resp.status_code != 200:
                    return out
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"DDG search: {exc}")
                return out

        soup = BeautifulSoup(resp.text, "lxml")
        links: list[tuple[str, str]] = []
        for a in soup.select("a.result__a")[:8]:
            title = a.get_text(strip=True)
            href = str(a.get("href", ""))
            # DuckDuckGo wraps links in /l/?uddg=...
            if "uddg=" in href:
                qs = parse_qs(urlparse(href).query)
                if "uddg" in qs:
                    href = unquote(qs["uddg"][0])
            if href.startswith("http"):
                links.append((title, href))

        for raw_title, url in links:
            async with self.semaphore:
                try:
                    page = await client.get(url)
                    if page.status_code in (404, 410):
                        continue
                    if page.status_code >= 400:
                        continue
                    text = html_to_clean_text(page.text)
                except Exception:
                    continue

            if detect_closed_posting(text):
                continue
            if not _location_looks_relevant(text[:2500] + " " + raw_title):
                continue
            clean_title = raw_title.split(" - ")[0].split(" | ")[0].strip()
            if not is_target_role_title(clean_title):
                continue

            host = urlparse(url).netloc.replace("www.", "")
            company = host.split(".")[0].title()
            if "greenhouse.io" in host or "lever.co" in host or "ashbyhq.com" in host:
                parts = [p for p in urlparse(url).path.split("/") if p]
                if parts:
                    company = parts[0].replace("-", " ").title()

            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=clean_title,
                    job_type=infer_job_type(clean_title, text),
                    location="Hyderabad, Telangana",
                    work_mode=infer_work_mode("Hyderabad", text),
                    required_experience=extract_experience(text, clean_title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{clean_title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date="Not disclosed",
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=url,
                    job_status="Open",
                    source_link=url,
                    date_verified=_now_ist(),
                    external_job_id="",
                    source_platform="Official Career Discovery",
                    company_tier="other",
                )
            )
        return out

    async def _fetch_amazon_jobs(self, client: httpx.AsyncClient, query: str) -> list[RawJobPosting]:
        """Fetch live Hyderabad roles directly from Amazon Jobs public JSON API."""
        self.stats["sources_checked"] += 1
        api_url = "https://www.amazon.jobs/en/search.json"
        params = {
            "base_query": query,
            "loc_query": "Hyderabad, Telangana, India",
            "result_limit": 25,
            "offset": 0,
        }
        out: list[RawJobPosting] = []

        async with self.semaphore:
            try:
                resp = await client.get(api_url, params=params, headers={"Accept": "application/json"})
                if resp.status_code != 200:
                    return out
                data = resp.json()
                self.stats["sources_succeeded"] += 1
            except Exception as exc:
                self.stats["errors"].append(f"Amazon '{query}': {exc}")
                return out

        for job in data.get("jobs", []):
            title = str(job.get("title", "")).strip()
            loc = str(job.get("normalized_location") or job.get("location") or "").strip()
            if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                continue

            job_path = str(job.get("job_path") or "").strip()
            if not job_path:
                continue
            official_url = f"https://www.amazon.jobs{job_path}"

            text = "\n".join(
                p
                for p in (
                    html_to_clean_text(str(job.get("description", ""))),
                    html_to_clean_text(str(job.get("basic_qualifications", ""))),
                    html_to_clean_text(str(job.get("preferred_qualifications", ""))),
                )
                if p
            ).strip()

            job_type = "Internship" if job.get("is_intern") else infer_job_type(title, text)
            if job.get("university_job") and job_type == "Full-time":
                graduation_hint = "University / Fresh Graduate role"
            else:
                graduation_hint = extract_graduation_eligibility(text)

            out.append(
                RawJobPosting(
                    company_name="Amazon",
                    job_role=title,
                    job_type=job_type,
                    location=loc,
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=graduation_hint,
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(job.get("posted_date") or job.get("updated_time")),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=official_url,
                    job_status="Closed" if detect_closed_posting(text) else "Open",
                    source_link="https://www.amazon.jobs/en/locations/hyderabad-india",
                    date_verified=_now_ist(),
                    external_job_id=str(job.get("id_icims") or job.get("id") or ""),
                    source_platform="Amazon Official Jobs API",
                    company_tier="mnc",
                )
            )
        return out

    async def _fetch_eightfold(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        """Fetch live Hyderabad roles from Eightfold PCSX career JSON APIs (Microsoft, Qualcomm, PayPal)."""
        self.stats["sources_checked"] += 1
        company = entry["company"]
        base_url = str(entry["base_url"]).rstrip("/")
        domain = entry["domain"]
        job_url_prefix = str(entry["job_url_prefix"]).rstrip("/")
        tier = entry.get("tier", "mnc")
        out: list[RawJobPosting] = []

        candidate_positions: dict[str, dict[str, Any]] = {}
        succeeded_any = False
        for query in ("AI", "Python", "Software", "Intern"):
            async with self.semaphore:
                try:
                    resp = await client.get(
                        f"{base_url}/api/pcsx/search",
                        params={
                            "domain": domain,
                            "query": query,
                            "location": "Hyderabad, Telangana, India",
                            "start": 0,
                        },
                        headers={"Accept": "application/json"},
                    )
                    if resp.status_code != 200:
                        continue
                    succeeded_any = True
                    positions = (resp.json().get("data") or {}).get("positions") or []
                    for pos in positions:
                        pos_id = str(pos.get("id", ""))
                        title = str(pos.get("name", "")).strip()
                        locs = ", ".join(str(x) for x in (pos.get("locations") or []))
                        if pos_id and is_target_role_title(title) and _location_looks_relevant(locs):
                            candidate_positions.setdefault(pos_id, pos)
                except Exception as exc:
                    self.stats["errors"].append(f"Eightfold {company} '{query}': {exc}")

        if succeeded_any:
            self.stats["sources_succeeded"] += 1

        for pos_id, pos in list(candidate_positions.items())[:12]:
            detail_data: dict[str, Any] = {}
            async with self.semaphore:
                try:
                    d_resp = await client.get(
                        f"{base_url}/api/pcsx/position_details",
                        params={"domain": domain, "position_id": pos_id},
                        headers={"Accept": "application/json"},
                    )
                    if d_resp.status_code == 200:
                        detail_data = d_resp.json().get("data") or {}
                except Exception:
                    pass

            title = str(detail_data.get("name") or pos.get("name") or "").strip()
            locs_list = detail_data.get("locations") or pos.get("locations") or ["Hyderabad"]
            loc = ", ".join(str(x) for x in locs_list)
            text = html_to_clean_text(str(detail_data.get("jobDescription") or ""))
            posted_ts = detail_data.get("postedTs") or pos.get("postedTs")
            official_url = f"{job_url_prefix}/{pos_id}"

            out.append(
                RawJobPosting(
                    company_name=company,
                    job_role=title,
                    job_type=infer_job_type(title, text),
                    location=loc,
                    work_mode=infer_work_mode(loc, text),
                    required_experience=extract_experience(text, title),
                    graduation_eligibility=extract_graduation_eligibility(text),
                    required_skills=extract_skills(f"{title}\n{text}"),
                    salary_stipend=extract_salary_stipend(text),
                    posting_date=_format_iso_date(posted_ts),
                    application_deadline=extract_deadline(text),
                    job_description=text[:3000],
                    official_application_link=official_url,
                    job_status="Closed" if detect_closed_posting(text) else "Open",
                    source_link=base_url,
                    date_verified=_now_ist(),
                    external_job_id=str(detail_data.get("displayJobId") or pos.get("displayJobId") or pos_id),
                    source_platform=f"{company} Official Careers (Eightfold)",
                    company_tier=tier,
                )
            )
        return out

    async def _fetch_oracle_cloud(self, client: httpx.AsyncClient, entry: dict[str, Any]) -> list[RawJobPosting]:
        """Fetch live Hyderabad roles from Oracle Recruiting Cloud REST API (JPMorgan Chase, etc.)."""
        self.stats["sources_checked"] += 1
        company = entry["company"]
        host = entry["host"]
        site = entry["site"]
        tier = entry.get("tier", "mnc")
        api_url = f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
        out: list[RawJobPosting] = []

        seen_ids: set[str] = set()
        succeeded_any = False
        for kw in ("Hyderabad", "AI", "Python"):
            async with self.semaphore:
                try:
                    resp = await client.get(
                        api_url,
                        params={
                            "onlyData": "true",
                            "expand": "requisitionList.secondaryLocations",
                            "finder": f"findReqs;siteNumber={site},limit=25,keyword={kw}",
                        },
                        headers={"Accept": "application/json"},
                    )
                    if resp.status_code != 200:
                        continue
                    succeeded_any = True
                    items = resp.json().get("items") or []
                    reqs = (items[0].get("requisitionList") or []) if items else []
                except Exception as exc:
                    self.stats["errors"].append(f"OracleCloud {company}: {exc}")
                    continue

            for req in reqs:
                req_id = str(req.get("Id", ""))
                if not req_id or req_id in seen_ids:
                    continue
                seen_ids.add(req_id)

                title = str(req.get("Title", "")).strip()
                primary_loc = str(req.get("PrimaryLocation") or "").strip()
                sec_locs = ", ".join(
                    str(s.get("Name", "")) for s in (req.get("secondaryLocations") or []) if isinstance(s, dict)
                )
                loc = f"{primary_loc}, {sec_locs}".strip(" ,")
                if not (is_target_role_title(title) and _location_looks_relevant(loc)):
                    continue

                parts = [
                    html_to_clean_text(str(req.get("ShortDescriptionStr") or "")),
                    html_to_clean_text(str(req.get("ExternalResponsibilitiesStr") or "")),
                    html_to_clean_text(str(req.get("ExternalQualificationsStr") or "")),
                ]
                text = "\n".join(p for p in parts if p).strip()
                official_url = f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{req_id}"

                out.append(
                    RawJobPosting(
                        company_name=company,
                        job_role=title,
                        job_type=infer_job_type(title, text),
                        location=primary_loc or loc,
                        work_mode=infer_work_mode(str(req.get("WorkplaceType") or loc), text),
                        required_experience=extract_experience(text, title),
                        graduation_eligibility=extract_graduation_eligibility(text),
                        required_skills=extract_skills(f"{title}\n{text}"),
                        salary_stipend=extract_salary_stipend(text),
                        posting_date=_format_iso_date(req.get("PostedDate")),
                        application_deadline=_format_iso_date(req.get("PostingEndDate")),
                        job_description=text[:3000],
                        official_application_link=official_url,
                        job_status="Closed" if detect_closed_posting(text) else "Open",
                        source_link=f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}",
                        date_verified=_now_ist(),
                        external_job_id=req_id,
                        source_platform=f"{company} Official Careers (Oracle Cloud)",
                        company_tier=tier,
                    )
                )

        if succeeded_any:
            self.stats["sources_succeeded"] += 1
        return out

    async def inspect_single_url(self, url: str) -> RawJobPosting | None:
        """Fetch and parse any single job URL (official portal or job board) for instant checking."""
        clean_url = url.strip()
        if not clean_url.startswith("http"):
            return None

        async with httpx.AsyncClient(
            headers=DEFAULT_HEADERS,
            timeout=self.timeout,
            follow_redirects=True,
        ) as client:
            try:
                resp = await client.get(clean_url)
            except Exception:
                return None

        if resp.status_code in (404, 410):
            return RawJobPosting(
                company_name=urlparse(clean_url).netloc.replace("www.", "").split(".")[0].title(),
                job_role="Closed / Unavailable Posting",
                location="Not disclosed",
                official_application_link=clean_url,
                source_link=clean_url,
                job_status="Closed",
                date_verified=_now_ist(),
            )
        if resp.status_code >= 400:
            return None

        soup = BeautifulSoup(resp.text, "lxml")
        page_title = soup.title.get_text(strip=True) if soup.title else ""
        h1 = soup.select_one("h1")
        role_title = h1.get_text(strip=True) if h1 else (page_title.split("|")[0].split("-")[0].strip() or "Job Role")
        text = html_to_clean_text(resp.text)

        host = urlparse(clean_url).netloc.replace("www.", "")
        company = host.split(".")[0].title()
        if "greenhouse.io" in host or "lever.co" in host or "ashbyhq.com" in host:
            parts = [p for p in urlparse(clean_url).path.split("/") if p]
            if parts:
                company = parts[0].replace("-", " ").title()
        elif "amazon.jobs" in host:
            company = "Amazon"
        elif "microsoft.com" in host:
            company = "Microsoft"
        elif "qualcomm.com" in host:
            company = "Qualcomm"
        elif "jpmc.fa.oraclecloud.com" in host:
            company = "JPMorgan Chase"

        loc = "Hyderabad, Telangana" if _location_looks_relevant(text[:3000]) else "Not disclosed"
        mnc_names = {c.lower() for c in self.companies_cfg.get("top_mncs", [])}
        tier = "mnc" if company.lower() in mnc_names else "other"

        return RawJobPosting(
            company_name=company,
            job_role=role_title[:120],
            job_type=infer_job_type(role_title, text),
            location=loc,
            work_mode=infer_work_mode(loc, text),
            required_experience=extract_experience(text, role_title),
            graduation_eligibility=extract_graduation_eligibility(text),
            required_skills=extract_skills(f"{role_title}\n{text}"),
            salary_stipend=extract_salary_stipend(text),
            posting_date="Not disclosed",
            application_deadline=extract_deadline(text),
            job_description=text[:3000],
            official_application_link=clean_url,
            job_status="Closed" if detect_closed_posting(text) else "Open",
            source_link=clean_url,
            date_verified=_now_ist(),
            source_platform="Direct URL Check",
            company_tier=tier,  # type: ignore[arg-type]
        )

