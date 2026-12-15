"""Streamlit dashboard for the Hyderabad 2026 AI/ML Fresher Job Search Agent."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from src.config_loader import (
    DAILY_REPORTS_DIR,
    OUTPUT_DIR,
    load_candidate_profile,
    load_companies_config,
)
from src.exporter import export_excel_tracker
from src.models import EvaluatedJob
from src.pipeline import JobSearchPipeline
from src.storage import JobStorage

st.set_page_config(
    page_title="Hyderabad AI/ML Job Search Agent (2026)",
    page_icon=":material/work_outline:",
    layout="wide",
)


@st.cache_data(ttl="5m")
def load_cached_jobs() -> list[dict]:
    storage = JobStorage()
    return [j.model_dump() for j in storage.load_all_jobs()]


@st.cache_data(ttl="5m")
def load_cached_history() -> list[dict]:
    storage = JobStorage()
    return storage.get_run_history(limit=10)


def _jobs_from_dicts(items: list[dict]) -> list[EvaluatedJob]:
    return [EvaluatedJob.model_validate(item) for item in items]


st.title(":material/rocket_launch: Hyderabad AI/ML Fresher Job Agent (2026)")
st.caption(
    "Zero-cost, unlimited-token 3-agent job discovery system: Agent 1 (Job Finder) · "
    "Agent 2 (Eligibility Checker) · Agent 3 (Resume Matcher)"
)

candidate_cfg = load_candidate_profile()
companies_cfg = load_companies_config()

# Sidebar controls and scan trigger
with st.sidebar:
    st.subheader(":material/tune: Discovery controls")
    include_linkedin = st.toggle("Include LinkedIn public jobs", value=True)
    include_ddg = st.toggle("Include DuckDuckGo ATS search", value=True)
    reverify_existing = st.toggle("Re-verify previously open links", value=True)

    run_clicked = st.button(
        "Run 3-agent job search now",
        icon=":material/play_arrow:",
        type="primary",
        width="stretch",
    )

    st.divider()
    st.subheader(":material/person: Candidate profile")
    st.markdown(
        f"**Degree:** {candidate_cfg['candidate']['degree']} ({candidate_cfg['candidate']['graduation_year']}, {candidate_cfg['candidate']['graduation_status']})\n\n"
        f"**Location:** {candidate_cfg['candidate']['location']}\n\n"
        "**Experience:** 0–1 year (Fresher)\n\n"
        "**Policy:** Paid roles only · No active-student-only internships"
    )

if run_clicked:
    status_box = st.status("Running 3-agent discovery pipeline...", expanded=True)
    try:
        pipeline = JobSearchPipeline(candidate_cfg=candidate_cfg, companies_cfg=companies_cfg)

        def _update(msg: str) -> None:
            status_box.write(msg)

        summary = pipeline.run(
            include_linkedin=include_linkedin,
            include_ddg=include_ddg,
            reverify_existing=reverify_existing,
            progress_cb=_update,
        )
        st.cache_data.clear()
        status_box.update(
            label=(
                f"Done: {summary['discovered_count']} checked · "
                f"{summary['new_today']} new today · {summary['eligible_open']} active eligible"
            ),
            state="complete",
        )
        st.toast("Job tracker and Excel export updated!", icon=":material/check_circle:")
    except Exception as exc:
        status_box.update(label="Pipeline error", state="error")
        st.error(f"Run failed: {exc}")

all_jobs = _jobs_from_dicts(load_cached_jobs())
history = load_cached_history()

active_eligible = [
    j for j in all_jobs if j.job_status == "Open" and j.eligibility_status == "Eligible"
]
new_today = [j for j in active_eligible if j.is_new_today]
unclear_jobs = [
    j for j in all_jobs if j.job_status != "Closed" and j.eligibility_status == "Unclear"
]
closed_or_ineligible = [
    j for j in all_jobs if j.job_status == "Closed" or j.eligibility_status == "Ineligible"
]

# Top KPI Row
with st.container(horizontal=True):
    st.metric("Active eligible jobs", len(active_eligible), f"+{len(new_today)} new today", border=True)
    st.metric("Needs manual review", len(unclear_jobs), border=True)
    st.metric("Closed / filtered out", len(closed_or_ineligible), border=True)
    last_run = history[0]["run_at"] if history else "Never run"
    st.metric("Last verified run", last_run, border=True)

# Export bar
excel_path = OUTPUT_DIR / "hyderabad_ai_jobs_tracker.xlsx"
with st.container(horizontal=True):
    if excel_path.exists():
        st.download_button(
            "Download 17-column Excel tracker",
            data=excel_path.read_bytes(),
            file_name="hyderabad_ai_jobs_tracker.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            icon=":material/download:",
        )
    elif all_jobs:
        if st.button("Generate Excel tracker", icon=":material/table_view:"):
            export_excel_tracker(all_jobs)
            st.rerun()

    latest_md = sorted(DAILY_REPORTS_DIR.glob("summary_*.md"), reverse=True)
    if latest_md:
        st.download_button(
            "Download latest daily digest (.md)",
            data=latest_md[0].read_bytes(),
            file_name=latest_md[0].name,
            mime="text/markdown",
            icon=":material/article:",
        )

view_tab = st.segmented_control(
    "View",
    options=[
        "Best 5 picks",
        "All eligible jobs",
        "Needs review (Unclear)",
        "Historical & filtered",
        "Automation & sources",
    ],
    default="Best 5 picks",
    label_visibility="collapsed",
)

if view_tab == "Best 5 picks":
    st.subheader(":material/star: Top 5 opportunities ranked for your 2026 ECE profile")
    if not active_eligible:
        st.info(
            "No active eligible jobs stored yet. Click **Run 3-agent job search now** in the sidebar to discover live Hyderabad openings."
        )
    else:
        for rank, job in enumerate(active_eligible[:5], start=1):
            with st.container(border=True):
                head_col, action_col = st.columns([4, 1])
                with head_col:
                    badge = " · **NEW TODAY**" if job.is_new_today else ""
                    st.markdown(
                        f"### #{rank} {job.company_name} — {job.job_role}{badge}"
                    )
                    st.caption(
                        f"{job.job_type} · {job.work_mode} · {job.location} · "
                        f"Exp: {job.required_experience} · Pay: {job.salary_stipend}"
                    )
                with action_col:
                    st.metric("Match score", f"{job.overall_rank_score}/100")
                    st.link_button(
                        "Apply directly",
                        job.official_application_link,
                        icon=":material/open_in_new:",
                        width="stretch",
                    )

                with st.container(horizontal=True):
                    st.markdown(
                        f"**Skills match:** {job.skills_match_score}%  |  "
                        f"**Matched:** {', '.join(job.matched_skills) or 'Core engineering'}  |  "
                        f"**Resume keywords:** {', '.join(job.resume_keywords_to_highlight) or 'Python, AI/ML'}"
                    )

elif view_tab in ("All eligible jobs", "Needs review (Unclear)", "Historical & filtered"):
    dataset = (
        active_eligible
        if view_tab == "All eligible jobs"
        else unclear_jobs
        if view_tab == "Needs review (Unclear)"
        else closed_or_ineligible
    )

    if not dataset:
        st.info("No postings in this category yet.")
    else:
        job_types = st.pills(
            "Filter by job type",
            options=["Full-time", "Trainee", "Internship"],
            selection_mode="multi",
            default=["Full-time", "Trainee", "Internship"],
        )
        search_q = st.text_input(
            "Search company, role, or skill",
            placeholder="e.g. NVIDIA, RAG, FastAPI, Intern...",
        )

        filtered = [
            j
            for j in dataset
            if (not job_types or j.job_type in job_types)
            and (
                not search_q.strip()
                or search_q.lower()
                in f"{j.company_name} {j.job_role} {j.required_skills} {j.location}".lower()
            )
        ]

        df = pd.DataFrame(
            [
                {
                    "job_uid": j.job_uid,
                    "Company": j.company_name,
                    "Job role": j.job_role,
                    "Type": j.job_type,
                    "Location": j.location,
                    "Work mode": j.work_mode,
                    "Experience": j.required_experience,
                    "Salary / Stipend": j.salary_stipend,
                    "Rank score": j.overall_rank_score,
                    "Skills match": j.skills_match_score,
                    "Eligibility": j.eligibility_status,
                    "Status": j.job_status,
                    "My tracker": j.user_status,
                    "Apply link": j.official_application_link,
                    "Verified": j.date_verified,
                }
                for j in filtered
            ]
        )

        edited = st.data_editor(
            df,
            column_config={
                "job_uid": None,
                "Rank score": st.column_config.ProgressColumn(
                    "Rank score", min_value=0, max_value=100, format="%.1f"
                ),
                "Skills match": st.column_config.NumberColumn("Skills %", format="%.1f%%"),
                "Apply link": st.column_config.LinkColumn("Official apply link", display_text="Open"),
                "My tracker": st.column_config.SelectboxColumn(
                    "My tracker",
                    options=["Not Applied", "Saved", "Applied", "Interview", "Rejected"],
                    required=True,
                ),
            },
            disabled=[
                "Company",
                "Job role",
                "Type",
                "Location",
                "Work mode",
                "Experience",
                "Salary / Stipend",
                "Rank score",
                "Skills match",
                "Eligibility",
                "Status",
                "Apply link",
                "Verified",
            ],
            hide_index=True,
            key=f"editor_{view_tab}",
        )

        # Persist user application status edits back to SQLite
        if not df.empty:
            storage = JobStorage()
            changed = False
            for idx, row in edited.iterrows():
                if row["My tracker"] != df.loc[idx, "My tracker"]:
                    storage.update_user_status(str(row["job_uid"]), str(row["My tracker"]))
                    changed = True
            if changed:
                st.cache_data.clear()
                st.toast("Saved application tracker status.", icon=":material/save:")

elif view_tab == "Automation & sources":
    col_a, col_b = st.columns(2)
    with col_a:
        with st.container(border=True):
            st.subheader(":material/schedule: Daily 9:00 AM IST free automation")
            st.markdown(
                "Run once in PowerShell to register the free Windows Task Scheduler job:\n"
                "```powershell\n"
                "powershell -ExecutionPolicy Bypass -File scripts/setup_windows_scheduler.ps1\n"
                "```\n"
                "Or push this repo to GitHub to use `.github/workflows/daily_job_search.yml` "
                "(scheduled at `30 3 * * *` UTC = 9:00 AM IST)."
            )
    with col_b:
        with st.container(border=True):
            st.subheader(":material/memory: Free zero-token architecture")
            st.markdown(
                "- **Agent 1 (Job Finder):** Public Greenhouse, Lever, Ashby, Workday, SmartRecruiters, LinkedIn guest & DuckDuckGo ATS feeds.\n"
                "- **Agent 2 (Eligibility Checker):** Deterministic 2026 graduate, 0–1 yr experience, paid-only, Hyderabad filter (+ optional free local Ollama).\n"
                "- **Agent 3 (Resume Matcher):** Local `scikit-learn` TF-IDF + skill/project scoring (0 paid API tokens)."
            )

    if history:
        with st.container(border=True):
            st.subheader(":material/history: Recent pipeline runs")
            st.dataframe(pd.DataFrame(history), hide_index=True)

