"""Excel (.xlsx) 17-column tracker & daily markdown summary exporter."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from src.config_loader import DAILY_REPORTS_DIR, OUTPUT_DIR, ensure_runtime_dirs
from src.models import EvaluatedJob

COLUMNS_17 = [
    "Company Name",
    "Job Role",
    "Job Type",
    "Location",
    "Work Mode",
    "Required Experience",
    "Graduation Eligibility",
    "Required Skills",
    "Salary / Stipend",
    "Posting Date",
    "Application Deadline",
    "Job Description",
    "Official Application Link",
    "Job Status",
    "Eligibility Status",
    "Source Link",
    "Date Verified",
]

HEADER_FILL = PatternFill("solid", fgColor="1E3A5F")
HEADER_FONT = Font(color="FFFFFF", bold=True, size=10)
LINK_FONT = Font(color="1155CC", underline="single", size=10)
ELIGIBLE_FILL = PatternFill("solid", fgColor="E6F4EA")
UNCLEAR_FILL = PatternFill("solid", fgColor="FEF7E0")
INELIGIBLE_FILL = PatternFill("solid", fgColor="FCE8E6")
NEW_ROW_FILL = PatternFill("solid", fgColor="F0F7FF")


def _write_sheet(ws, jobs: list[EvaluatedJob], include_score_cols: bool = False) -> None:
    headers = list(COLUMNS_17)
    if include_score_cols:
        headers.extend(["Rank Score", "Skills Match %", "Resume Keywords to Highlight"])

    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.row_dimensions[1].height = 28
    ws.freeze_panes = "A2"

    for row_idx, job in enumerate(jobs, start=2):
        row_dict = job.to_spreadsheet_row()
        values = [row_dict[col] for col in COLUMNS_17]
        if include_score_cols:
            values.extend(
                [
                    job.overall_rank_score,
                    job.skills_match_score,
                    ", ".join(job.resume_keywords_to_highlight),
                ]
            )
        ws.append(values)

        for col_idx, col_name in enumerate(headers, start=1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if job.is_new_today and col_name not in ("Eligibility Status", "Job Status"):
                cell.fill = NEW_ROW_FILL

            if col_name in ("Official Application Link", "Source Link") and str(cell.value).startswith("http"):
                cell.hyperlink = str(cell.value)
                cell.font = LINK_FONT

            if col_name == "Eligibility Status":
                if cell.value == "Eligible":
                    cell.fill = ELIGIBLE_FILL
                elif cell.value == "Unclear":
                    cell.fill = UNCLEAR_FILL
                else:
                    cell.fill = INELIGIBLE_FILL

        ws.row_dimensions[row_idx].height = 42

    # Set clean column widths
    width_map = {
        "Company Name": 20,
        "Job Role": 30,
        "Job Type": 13,
        "Location": 22,
        "Work Mode": 16,
        "Required Experience": 18,
        "Graduation Eligibility": 28,
        "Required Skills": 28,
        "Salary / Stipend": 18,
        "Posting Date": 14,
        "Application Deadline": 18,
        "Job Description": 48,
        "Official Application Link": 36,
        "Job Status": 13,
        "Eligibility Status": 16,
        "Source Link": 32,
        "Date Verified": 20,
        "Rank Score": 12,
        "Skills Match %": 14,
        "Resume Keywords to Highlight": 34,
    }
    for col_idx, col_name in enumerate(headers, start=1):
        ws.column_dimensions[get_column_letter(col_idx)].width = width_map.get(col_name, 18)

    if jobs:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(jobs) + 1}"


def export_excel_tracker(
    all_jobs: list[EvaluatedJob],
    output_path: Path | None = None,
    save_daily_copy: bool = True,
) -> Path:
    """Export all tracked jobs into a multi-sheet 17-column Excel tracker."""
    ensure_runtime_dirs()
    target = output_path or (OUTPUT_DIR / "hyderabad_ai_jobs_tracker.xlsx")

    active_eligible = sorted(
        [j for j in all_jobs if j.job_status == "Open" and j.eligibility_status == "Eligible"],
        key=lambda j: j.overall_rank_score,
        reverse=True,
    )
    top_five = active_eligible[:5]
    new_today = [j for j in active_eligible if j.is_new_today]
    needs_review = sorted(
        [j for j in all_jobs if j.job_status != "Closed" and j.eligibility_status == "Unclear"],
        key=lambda j: j.overall_rank_score,
        reverse=True,
    )
    historical_or_ineligible = sorted(
        [j for j in all_jobs if j.job_status == "Closed" or j.eligibility_status == "Ineligible"],
        key=lambda j: (j.last_seen_at, j.overall_rank_score),
        reverse=True,
    )

    wb = Workbook()
    ws_active = wb.active
    ws_active.title = "Active Eligible Jobs"
    _write_sheet(ws_active, active_eligible, include_score_cols=True)

    ws_top5 = wb.create_sheet("Best 5 Picks")
    _write_sheet(ws_top5, top_five, include_score_cols=True)

    ws_new = wb.create_sheet("New Today")
    _write_sheet(ws_new, new_today, include_score_cols=True)

    ws_unclear = wb.create_sheet("Unclear - Verify")
    _write_sheet(ws_unclear, needs_review, include_score_cols=True)

    ws_hist = wb.create_sheet("Historical & Closed")
    _write_sheet(ws_hist, historical_or_ineligible, include_score_cols=False)

    wb.save(target)

    if save_daily_copy:
        date_str = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
        daily_xlsx = DAILY_REPORTS_DIR / f"hyderabad_ai_jobs_{date_str}.xlsx"
        wb.save(daily_xlsx)

    return target


def export_daily_markdown_summary(
    all_jobs: list[EvaluatedJob],
    newly_closed: list[EvaluatedJob] | None = None,
    run_date: str | None = None,
) -> Path:
    """Generate the Section 10 daily markdown digest."""
    ensure_runtime_dirs()
    run_date = run_date or datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d")
    out_path = DAILY_REPORTS_DIR / f"summary_{run_date}.md"

    active_eligible = sorted(
        [j for j in all_jobs if j.job_status == "Open" and j.eligibility_status == "Eligible"],
        key=lambda j: j.overall_rank_score,
        reverse=True,
    )
    new_openings = [j for j in active_eligible if j.is_new_today]
    still_open = [j for j in active_eligible if not j.is_new_today]
    approaching_deadlines = [
        j for j in active_eligible if j.application_deadline not in ("Not disclosed", "")
    ]
    closed_jobs = newly_closed or [j for j in all_jobs if j.job_status == "Closed" and j.last_seen_at == run_date]
    top_five = active_eligible[:5]

    lines: list[str] = [
        f"# Daily AI/ML Job Digest — Hyderabad 2026 Graduates ({run_date})",
        "",
        f"- **New eligible openings today:** {len(new_openings)}",
        f"- **Previously found jobs still open:** {len(still_open)}",
        f"- **Approaching / disclosed deadlines:** {len(approaching_deadlines)}",
        f"- **Closed jobs detected:** {len(closed_jobs)}",
        "",
        "## Best Five Opportunities for You",
        "",
    ]

    if not top_five:
        lines.append("_No active eligible openings matched yet. Check 'Unclear - Verify' or expand company boards._")
    else:
        for idx, job in enumerate(top_five, start=1):
            lines.append(
                f"### {idx}. {job.company_name} — {job.job_role} (Score: {job.overall_rank_score}/100)"
            )
            lines.append(
                f"- **Type / Mode:** {job.job_type} | {job.work_mode} | **Location:** {job.location}"
            )
            lines.append(
                f"- **Experience:** {job.required_experience} | **Salary/Stipend:** {job.salary_stipend}"
            )
            lines.append(
                f"- **Resume Keywords to Highlight:** {', '.join(job.resume_keywords_to_highlight) or 'Python, AI/ML, FastAPI'}"
            )
            lines.append(f"- **Apply Directly:** {job.official_application_link}")
            lines.append("")

    def _append_section(title: str, items: list[EvaluatedJob]) -> None:
        lines.append(f"## {title}")
        lines.append("")
        if not items:
            lines.append("_None today._")
            lines.append("")
            return
        for j in items[:25]:
            lines.append(
                f"- **{j.company_name}** — [{j.job_role}]({j.official_application_link}) "
                f"({j.job_type}, {j.location}, Score: {j.overall_rank_score})"
            )
        lines.append("")

    _append_section("New Openings Today", new_openings)
    _append_section("Previously Found Jobs Still Accepting Applications", still_open)
    _append_section("Jobs with Disclosed Deadlines", approaching_deadlines)
    _append_section("Jobs That Have Closed", closed_jobs)

    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path

