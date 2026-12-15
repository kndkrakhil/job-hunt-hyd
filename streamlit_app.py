"""Streamlit dashboard for the Hyderabad 2026 AI/ML Fresher Job Search Agent."""

from __future__ import annotations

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
from src.resume_parser import (
    build_fulltime_queries_from_resume,
    clear_active_resume,
    load_active_resume,
    parse_resume_bytes,
    save_active_resume,
)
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


@st.dialog("Resume & full-time matching options", width="large", icon=":material/description:")
def open_resume_dialog(candidate_cfg: dict, companies_cfg: dict) -> None:
    active_resume = load_active_resume()
    if active_resume:
        st.success(
            f"Active custom resume: **{active_resume['filename']}** "
            f"({len(active_resume.get('extracted_skills', []))} skills detected)"
        )
    else:
        st.info("Currently using your built-in 2026 B.Tech ECE profile (`config/candidate_profile.yaml`).")

    uploaded = st.file_uploader(
        "Upload your resume (PDF, DOCX, TXT, or MD)",
        type=["pdf", "docx", "txt", "md"],
    )

    default_text = active_resume["resume_text"] if active_resume else ""
    default_name = active_resume["filename"] if active_resume else "custom_resume.txt"

    if uploaded is not None:
        parsed_text = parse_resume_bytes(uploaded.name, uploaded.getvalue())
        if parsed_text:
            default_text = parsed_text
            default_name = uploaded.name

    resume_text = st.text_area(
        "Resume text (used by Agent 1 for full-time discovery & Agent 3 for scoring)",
        value=default_text,
        height=220,
        placeholder="Upload a PDF/DOCX above or paste your resume text here...",
    )

    if resume_text.strip():
        preview_queries = build_fulltime_queries_from_resume(resume_text, [])
        st.caption("**Full-time search queries generated from your resume:** " + " · ".join(preview_queries))

    col_save, col_reset = st.columns(2)
    with col_save:
        if st.button(
            "Save resume & re-score all jobs",
            icon=":material/check_circle:",
            type="primary",
            width="stretch",
            disabled=not resume_text.strip(),
        ):
            saved = save_active_resume(default_name, resume_text.strip())
            pipeline = JobSearchPipeline(
                candidate_cfg=candidate_cfg,
                companies_cfg=companies_cfg,
                custom_resume=saved,
            )
            updated_count = pipeline.rescore_stored_jobs()
            st.cache_data.clear()
            st.toast(
                f"Saved resume & re-scored {updated_count} jobs!",
                icon=":material/check_circle:",
            )
            st.rerun()

    with col_reset:
        if st.button(
            "Reset to default 2026 ECE profile",
            icon=":material/restart_alt:",
            width="stretch",
            disabled=active_resume is None,
        ):
            clear_active_resume()
            pipeline = JobSearchPipeline(
                candidate_cfg=candidate_cfg,
                companies_cfg=companies_cfg,
                custom_resume={},
            )
            pipeline.rescore_stored_jobs()
            st.cache_data.clear()
            st.toast("Reset to default candidate profile.", icon=":material/restart_alt:")
            st.rerun()


@st.dialog("Check any job URL", width="medium", icon=":material/link:")
def open_url_checker_dialog(candidate_cfg: dict, companies_cfg: dict) -> None:
    st.caption(
        "Paste any official company career page or job posting URL to verify live status, "
        "2026 graduate eligibility, and your resume match score."
    )
    target_url = st.text_input(
        "Job posting URL",
        placeholder="https://www.amazon.jobs/en/jobs/...",
    )
    save_to_tracker = st.checkbox("Save to job tracker & Excel if valid", value=True)

    if st.button(
        "Verify & score URL",
        icon=":material/search_check:",
        type="primary",
        width="stretch",
        disabled=not target_url.strip().startswith("http"),
    ):
        with st.spinner("Fetching posting and running Agent 2 + Agent 3..."):
            pipeline = JobSearchPipeline(candidate_cfg=candidate_cfg, companies_cfg=companies_cfg)
            result = pipeline.evaluate_single_url(target_url.strip(), save_to_tracker=save_to_tracker)

        if result is None:
            st.error("Could not fetch or parse that URL (page may block automated requests or be invalid).")
        else:
            st.cache_data.clear()
            st.markdown(f"### {result.company_name} — {result.job_role}")
            with st.container(horizontal=True):
                st.metric("Rank score", f"{result.overall_rank_score}/100", border=True)
                st.metric("Eligibility", result.eligibility_status, border=True)
                st.metric("Status", result.job_status, border=True)
            st.markdown(
                f"**Type / Mode:** {result.job_type} · {result.work_mode} · **Location:** {result.location}\n\n"
                f"**Experience:** {result.required_experience} · **Salary/Stipend:** {result.salary_stipend}\n\n"
                f"**Matched skills:** {', '.join(result.matched_skills) or 'None detected'}\n\n"
                f"**Eligibility notes:** {' | '.join(result.eligibility_reasons)}"
            )
            if save_to_tracker:
                st.success("Saved to your tracker and Excel sheet!")


def apply_filters(
    jobs: list[EvaluatedJob],
    selected_types: list[str],
    selected_modes: list[str],
    selected_elig: list[str],
    min_score: int,
    only_new: bool,
    search_q: str,
    sort_by: str,
) -> list[EvaluatedJob]:
    filtered = [
        j
        for j in jobs
        if (not selected_types or j.job_type in selected_types)
        and (not selected_modes or j.work_mode in selected_modes)
        and (not selected_elig or j.eligibility_status in selected_elig)
        and j.overall_rank_score >= min_score
        and (not only_new or j.is_new_today)
        and (
            not search_q.strip()
            or search_q.lower()
            in f"{j.company_name} {j.job_role} {j.required_skills} {j.location} {' '.join(j.matched_skills)}".lower()
        )
    ]
    if sort_by == "Skills match %":
        filtered.sort(key=lambda j: j.skills_match_score, reverse=True)
    elif sort_by == "Company A-Z":
        filtered.sort(key=lambda j: j.company_name.lower())
    else:
        filtered.sort(key=lambda j: j.overall_rank_score, reverse=True)
    return filtered


st.title(":material/rocket_launch: Hyderabad AI/ML Fresher Job Agent (2026)")
st.caption(
    "Zero-cost, unlimited-token 3-agent job discovery system: Agent 1 (Job Finder) · "
    "Agent 2 (Eligibility Checker) · Agent 3 (Resume Matcher)"
)

candidate_cfg = load_candidate_profile()
companies_cfg = load_companies_config()
active_resume = load_active_resume()

# Sidebar controls and scan trigger
with st.sidebar:
    st.subheader(":material/description: Resume")
    if active_resume:
        st.caption(f"Using: **{active_resume['filename']}**")
    else:
        st.caption("Using: **Default 2026 ECE profile**")

    if st.button(
        "Resume options",
        icon=":material/upload_file:",
        width="stretch",
        key="sidebar_resume_btn",
    ):
        open_resume_dialog(candidate_cfg, companies_cfg)

    st.divider()
    st.subheader(":material/tune: Discovery controls")
    fulltime_only = st.toggle(
        "Full-time & trainee only (based on resume)",
        value=False,
        help="Focus discovery on full-time and graduate trainee opportunities matched to your resume.",
    )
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
            fulltime_only=fulltime_only,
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
fulltime_open = [
    j
    for j in all_jobs
    if j.job_status == "Open"
    and j.job_type in ("Full-time", "Trainee")
    and j.eligibility_status in ("Eligible", "Unclear")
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
    st.metric("Full-time & trainee leads", len(fulltime_open), border=True)
    st.metric("Needs manual review", len(unclear_jobs), border=True)
    last_run = history[0]["run_at"] if history else "Never run"
    st.metric("Last verified run", last_run, border=True)

# Action & Export bar
excel_path = OUTPUT_DIR / "hyderabad_ai_jobs_tracker.xlsx"
with st.container(horizontal=True):
    if st.button(
        "Resume options",
        icon=":material/description:",
        key="main_resume_btn",
    ):
        open_resume_dialog(candidate_cfg, companies_cfg)

    if st.button(
        "Check any job URL",
        icon=":material/link:",
        key="main_url_check_btn",
    ):
        open_url_checker_dialog(candidate_cfg, companies_cfg)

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
        "Full-time jobs (Resume match)",
        "All jobs",
        "Needs review (Unclear)",
        "Historical & filtered",
        "Automation & sources",
    ],
    default="Best 5 picks",
    label_visibility="collapsed",
)

# Shared Filter Options panel for all job views
if view_tab != "Automation & sources":
    default_types = (
        ["Full-time", "Trainee"]
        if view_tab == "Full-time jobs (Resume match)"
        else ["Full-time", "Trainee", "Internship"]
    )
    default_elig = (
        ["Eligible"]
        if view_tab == "Best 5 picks"
        else ["Eligible", "Unclear"]
        if view_tab == "Full-time jobs (Resume match)"
        else ["Unclear"]
        if view_tab == "Needs review (Unclear)"
        else ["Eligible", "Unclear", "Ineligible"]
    )

    with st.container(border=True):
        f_col1, f_col2, f_col3 = st.columns([2, 2, 2])
        with f_col1:
            selected_types = st.pills(
                "Job type",
                options=["Full-time", "Trainee", "Internship"],
                selection_mode="multi",
                default=default_types,
                key=f"type_filter_{view_tab}",
            )
        with f_col2:
            selected_modes = st.pills(
                "Work mode",
                options=["Work from Office", "Hybrid", "Remote", "Not disclosed"],
                selection_mode="multi",
                default=["Work from Office", "Hybrid", "Remote", "Not disclosed"],
                key=f"mode_filter_{view_tab}",
            )
        with f_col3:
            selected_elig = st.pills(
                "Eligibility status",
                options=["Eligible", "Unclear", "Ineligible"],
                selection_mode="multi",
                default=default_elig,
                key=f"elig_filter_{view_tab}",
            )

        s_col1, s_col2, s_col3, s_col4 = st.columns([3, 2, 1.5, 1.5])
        with s_col1:
            search_q = st.text_input(
                "Search company, role, skill, or area",
                placeholder="e.g. FastAPI, RAG, Python, HITEC City, NVIDIA...",
                key=f"search_{view_tab}",
            )
        with s_col2:
            sort_by = st.selectbox(
                "Sort by",
                options=["Rank score (high to low)", "Skills match %", "Company A-Z"],
                key=f"sort_{view_tab}",
            )
        with s_col3:
            min_score = st.slider(
                "Min match score",
                min_value=0,
                max_value=100,
                value=0,
                step=5,
                key=f"min_score_{view_tab}",
            )
        with s_col4:
            only_new = st.toggle(
                "New today only",
                value=False,
                key=f"only_new_{view_tab}",
            )

if view_tab == "Best 5 picks":
    st.subheader(":material/star: Top opportunities ranked for your resume")
    base_best = [j for j in all_jobs if j.job_status != "Closed"]
    filtered_best = apply_filters(
        base_best,
        selected_types,
        selected_modes,
        selected_elig,
        min_score,
        only_new,
        search_q,
        sort_by,
    )
    if not filtered_best:
        st.info(
            "No matching jobs for the current filters. Try including `Unclear` eligibility or lowering the minimum score."
        )
    else:
        for rank, job in enumerate(filtered_best[:5], start=1):
            with st.container(border=True):
                head_col, action_col = st.columns([4, 1])
                with head_col:
                    badge = " · **NEW TODAY**" if job.is_new_today else ""
                    st.markdown(
                        f"### #{rank} {job.company_name} — {job.job_role}{badge}"
                    )
                    st.caption(
                        f"{job.job_type} · {job.work_mode} · {job.location} · "
                        f"Exp: {job.required_experience} · Pay: {job.salary_stipend} · "
                        f"Eligibility: {job.eligibility_status}"
                    )
                with action_col:
                    st.metric("Match score", f"{job.overall_rank_score}/100")
                    st.link_button(
                        "Apply directly",
                        job.official_application_link,
                        icon=":material/open_in_new:",
                        width="stretch",
                    )

                st.markdown(
                    f"**Skills match:** {job.skills_match_score}%  |  "
                    f"**Matched:** {', '.join(job.matched_skills) or 'Core engineering'}  |  "
                    f"**Resume keywords:** {', '.join(job.resume_keywords_to_highlight) or 'Python, AI/ML'}"
                )

elif view_tab in (
    "Full-time jobs (Resume match)",
    "All jobs",
    "Needs review (Unclear)",
    "Historical & filtered",
):
    dataset = (
        [j for j in all_jobs if j.job_status != "Closed"]
        if view_tab in ("Full-time jobs (Resume match)", "All jobs", "Needs review (Unclear)")
        else closed_or_ineligible
    )
    filtered = apply_filters(
        dataset,
        selected_types,
        selected_modes,
        selected_elig,
        min_score,
        only_new,
        search_q,
        sort_by,
    )

    if not filtered:
        st.info("No postings match the active filter combination.")
    else:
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
                    "Resume keywords": ", ".join(j.resume_keywords_to_highlight[:4]),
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
                "Resume keywords",
                "Eligibility",
                "Status",
                "Apply link",
                "Verified",
            ],
            hide_index=True,
            key=f"editor_{view_tab}",
        )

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
                "- **Agent 1 (Job Finder):** Public Greenhouse, Lever, Ashby, Workday, SmartRecruiters, LinkedIn guest (with full-time resume queries) & DuckDuckGo ATS feeds.\n"
                "- **Agent 2 (Eligibility Checker):** Deterministic 2026 graduate, 0–1 yr experience, paid-only, Hyderabad filter (+ optional free local Ollama).\n"
                "- **Agent 3 (Resume Matcher):** Local `scikit-learn` TF-IDF + uploaded PDF/DOCX resume skill scoring (0 paid API tokens)."
            )

    if history:
        with st.container(border=True):
            st.subheader(":material/history: Recent pipeline runs")
            st.dataframe(pd.DataFrame(history), hide_index=True)
