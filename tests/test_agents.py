"""Comprehensive tests for Agent 1 extractors, Agent 2 eligibility, Agent 3 matching, storage & Excel export."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from src.agents.eligibility_checker import EligibilityCheckerAgent
from src.agents.resume_matcher import ResumeMatcherAgent
from src.config_loader import load_candidate_profile, load_companies_config
from src.exporter import COLUMNS_17, export_daily_markdown_summary, export_excel_tracker
from src.extractors import (
    detect_closed_posting,
    extract_experience,
    extract_salary_stipend,
    extract_skills,
    is_target_role_title,
)
from src.models import RawJobPosting, compute_job_uid
from src.resume_parser import build_fulltime_queries_from_resume, parse_resume_bytes
from src.static_site import build_static_site
from src.storage import JobStorage


def _make_job(**overrides) -> RawJobPosting:
    defaults = dict(
        company_name="NVIDIA",
        job_role="Junior AI Engineer - Generative AI",
        job_type="Full-time",
        location="Hyderabad, Telangana, India",
        work_mode="Hybrid",
        required_experience="0-1 years",
        graduation_eligibility="2026 B.Tech ECE/CSE graduates",
        required_skills=["Python", "LLM APIs", "RAG", "FastAPI"],
        salary_stipend="₹12 LPA",
        posting_date="2026-12-10",
        application_deadline="2026-12-31",
        job_description=(
            "We are hiring fresh 2026 graduates (0-1 years experience) in HITEC City, Hyderabad "
            "to build RAG pipelines using Python, FastAPI, LLM APIs, and NLP."
        ),
        official_application_link="https://nvidia.wd5.myworkdayjobs.com/job/HYD-123",
        job_status="Open",
        source_link="https://nvidia.wd5.myworkdayjobs.com",
        external_job_id="HYD-123",
        company_tier="mnc",
    )
    defaults.update(overrides)
    return RawJobPosting(**defaults)


def test_extractors_basic():
    assert is_target_role_title("Generative AI Engineer")
    assert is_target_role_title("Graduate Engineer Trainee - AI/ML")
    assert not is_target_role_title("Senior Staff ML Architect")
    assert detect_closed_posting("Sorry, this job is no longer accepting applications.")
    assert extract_experience("Requires 0-1 years of experience in Python.").startswith("0-1 years")
    assert "25,000" in extract_salary_stipend("Stipend: ₹25,000 per month")
    skills = extract_skills("Build RAG chatbots with Python, FastAPI, React, and MQTT.")
    assert {"Python", "RAG", "FastAPI", "React", "MQTT"}.issubset(set(skills))


def test_agent2_strict_eligibility():
    cfg = load_candidate_profile()
    checker = EligibilityCheckerAgent(cfg)

    # 1. Valid 2026 graduate Hyderabad full-time role
    eligible_job = _make_job()
    status, score, _ = checker.check(eligible_job)
    assert status == "Eligible"
    assert score == 100.0

    # 2. Active student / 2027 batch internship -> Ineligible
    student_intern = _make_job(
        job_type="Internship",
        job_role="AI/ML Intern",
        job_description="Must be currently enrolled in B.Tech graduating in 2027 and returning to university.",
        graduation_eligibility="2027 batch currently enrolled",
    )
    status, score, _ = checker.check(student_intern)
    assert status == "Ineligible"
    assert score == 0.0

    # 3. >1 year experience -> Ineligible
    exp_job = _make_job(
        required_experience="2-4 years",
        job_description="Minimum 2+ years of production ML experience required in Hyderabad.",
    )
    status, _, _ = checker.check(exp_job)
    assert status == "Ineligible"

    # 4. Unpaid internship -> Ineligible
    unpaid_intern = _make_job(
        job_type="Internship",
        salary_stipend="Unpaid",
        job_description="Unpaid internship for 2026 graduates in Hyderabad.",
    )
    status, _, _ = checker.check(unpaid_intern)
    assert status == "Ineligible"

    # 5. Non-Hyderabad location -> Ineligible
    blr_job = _make_job(location="Bengaluru, Karnataka, India")
    status, _, _ = checker.check(blr_job)
    assert status == "Ineligible"

    # 6. Paid internship with undisclosed graduation policy -> Unclear
    unclear_intern = _make_job(
        job_type="Internship",
        salary_stipend="₹30,000/month",
        graduation_eligibility="Not disclosed",
        job_description="Paid AI/ML internship in Gachibowli, Hyderabad. 0-1 years experience. Build Python RAG systems.",
    )
    status, score, _ = checker.check(unclear_intern)
    assert status == "Unclear"
    assert score == 50.0


def test_agent3_resume_matcher_ranking():
    cand_cfg = load_candidate_profile()
    comp_cfg = load_companies_config()
    checker = EligibilityCheckerAgent(cand_cfg)
    matcher = ResumeMatcherAgent(cand_cfg, comp_cfg)

    strong_job = _make_job()
    s_elig, s_score, s_reasons = checker.check(strong_job)
    strong_eval = matcher.evaluate_and_rank(strong_job, s_elig, s_score, s_reasons)

    weak_job = _make_job(
        company_name="Unknown Local Corp",
        company_tier="other",
        job_role="Python Developer",
        required_skills=["Python"],
        salary_stipend="Not disclosed",
        job_description="Python scripting role for 2026 graduates in Madhapur, Hyderabad. 0-1 years experience.",
    )
    w_elig, w_score, w_reasons = checker.check(weak_job)
    weak_eval = matcher.evaluate_and_rank(weak_job, w_elig, w_score, w_reasons)

    assert strong_eval.overall_rank_score > weak_eval.overall_rank_score
    assert "Python" in strong_eval.matched_skills
    assert any("Project:" in kw for kw in strong_eval.resume_keywords_to_highlight)


def test_storage_dedup_and_excel_export(tmp_path: Path):
    cand_cfg = load_candidate_profile()
    comp_cfg = load_companies_config()
    checker = EligibilityCheckerAgent(cand_cfg)
    matcher = ResumeMatcherAgent(cand_cfg, comp_cfg)

    job1 = _make_job()
    # Same URL with extra UTM tracking params must deduplicate to same job_uid
    uid_a = compute_job_uid("NVIDIA", "Junior AI Engineer", "https://nvidia.wd5.myworkdayjobs.com/job/HYD-123")
    uid_b = compute_job_uid(
        "NVIDIA",
        "Junior AI Engineer",
        "https://nvidia.wd5.myworkdayjobs.com/job/HYD-123/?utm_source=linkedin",
    )
    assert uid_a == uid_b

    elig, score, reasons = checker.check(job1)
    eval_job = matcher.evaluate_and_rank(job1, elig, score, reasons)

    storage = JobStorage(db_path=tmp_path / "test_jobs.db")
    stats1 = storage.upsert_jobs([eval_job], run_date="2026-12-15")
    assert stats1["new_today"] == 1

    storage.update_user_status(eval_job.job_uid, "Saved")
    stats2 = storage.upsert_jobs([eval_job], run_date="2026-12-16")
    assert stats2["new_today"] == 0
    assert stats2["still_open"] == 1

    loaded = storage.load_all_jobs()
    assert len(loaded) == 1
    assert loaded[0].user_status == "Saved"
    assert loaded[0].first_seen_at == "2026-12-15"

    xlsx_path = tmp_path / "tracker.xlsx"
    export_excel_tracker(loaded, output_path=xlsx_path, save_daily_copy=False)
    wb = load_workbook(xlsx_path)
    ws = wb["Active Eligible Jobs"]
    headers = [cell.value for cell in ws[1]]
    assert headers[:17] == COLUMNS_17
    assert ws.cell(row=2, column=1).value == "NVIDIA"

    md_path = export_daily_markdown_summary(loaded, run_date="2026-12-15")
    assert md_path.exists()


def test_resume_parser_and_fulltime_rescoring():
    sample_resume = (
        "B.Tech ECE 2026 Graduate. Skills: Python, FastAPI, React, RAG, LLM APIs, MQTT, Cloud Computing.\n"
        "Built Digital Battery Passport and AI-Powered Judicial Services Chatbot."
    )
    parsed = parse_resume_bytes("resume.txt", sample_resume.encode("utf-8"))
    assert "FastAPI" in parsed
    skills = extract_skills(parsed)
    queries = build_fulltime_queries_from_resume(parsed, skills)
    assert any("Full" in q or "Fresher" in q or "Trainee" in q for q in queries)
    assert any("FastAPI" in q for q in queries)

    cand_cfg = load_candidate_profile()
    comp_cfg = load_companies_config()
    custom_resume = {
        "filename": "resume.txt",
        "resume_text": parsed,
        "extracted_skills": skills,
        "fulltime_queries": queries,
    }
    matcher = ResumeMatcherAgent(cand_cfg, comp_cfg, custom_resume=custom_resume)
    checker = EligibilityCheckerAgent(cand_cfg)

    ft_job = _make_job(
        job_role="Python FastAPI Backend Developer",
        job_type="Full-time",
        required_skills=["Python", "FastAPI", "REST APIs", "React"],
        job_description="Full-time 0-1 years fresher role in Hyderabad using Python, FastAPI, React, and Cloud Computing.",
    )
    elig, score, reasons = checker.check(ft_job)
    evaluated = matcher.evaluate_and_rank(ft_job, elig, score, reasons)
    rescored = matcher.rescore_evaluated_job(evaluated)
    assert rescored.job_type == "Full-time"
    assert rescored.overall_rank_score >= 70.0


def test_mnc_portal_configs_loaded():
    comp_cfg = load_companies_config()
    assert len(comp_cfg.get("eightfold_boards", [])) >= 3
    assert len(comp_cfg.get("oracle_cloud_boards", [])) >= 1
    assert comp_cfg.get("amazon_jobs", {}).get("enabled") is True


def test_build_static_site_for_netlify(tmp_path: Path):
    cand_cfg = load_candidate_profile()
    comp_cfg = load_companies_config()
    checker = EligibilityCheckerAgent(cand_cfg)
    matcher = ResumeMatcherAgent(cand_cfg, comp_cfg)

    job = _make_job()
    elig, score, reasons = checker.check(job)
    eval_job = matcher.evaluate_and_rank(job, elig, score, reasons)

    site_out = build_static_site([eval_job], site_dir=tmp_path / "site")
    assert (site_out / "index.html").exists()
    assert (site_out / "jobs.json").exists()
    assert "NVIDIA" in (site_out / "jobs.json").read_text(encoding="utf-8")


