# Job Search Agent – Hyderabad AI/ML Fresher Opportunities (2026)

A **100% free, unlimited-token** 3-agent job search and verification system built for a **2026 B.Tech ECE Graduate** seeking AI/ML, Generative AI, and Software Engineering opportunities in **Hyderabad**.

## Architecture (Zero Paid API Keys Required)

1. **Agent 1 – Job Finder (`src/agents/job_finder.py`)**
   - Queries free official ATS endpoints (Greenhouse, Lever, Ashby, Workday CXS, SmartRecruiters), LinkedIn public guest job search, and DuckDuckGo ATS search.
   - Verifies live URLs and extracts posting dates, deadlines, salary/stipend, experience, and direct official application links without fabricating missing values.
2. **Agent 2 – Eligibility Checker (`src/agents/eligibility_checker.py`)**
   - Enforces completed 2026 graduate rules: excludes active-student-only internships, 2027/2028-only batches, >1 year experience requirements, unpaid internships, and non-Hyderabad locations.
   - Supports optional free local **Ollama** (`ollama_enabled: true` in `config/candidate_profile.yaml`) as a zero-cost tie-breaker for `Unclear` postings.
3. **Agent 3 – Resume Matcher (`src/agents/resume_matcher.py`)**
   - Ranks jobs locally with `scikit-learn` TF-IDF + skill/project overlap using the 40% Skills/Resume, 25% Fresher Eligibility, 20% Company Reputation, 15% Salary/Growth formula.
   - Suggests matched skills and project keywords to highlight on your resume.
4. **Tracker, Excel Export & Daily 9:00 AM IST Automation**
   - SQLite deduplication (`data/jobs.db`) separates new openings from previously discovered open and closed postings.
   - Exports a formatted 17-column Excel tracker (`output/hyderabad_ai_jobs_tracker.xlsx`) and daily markdown digest (`output/daily_reports/summary_YYYY-MM-DD.md`).

## Quick Start

```powershell
# 1. Run a live discovery & verification scan from CLI
python run_daily.py

# 2. Launch the interactive Streamlit dashboard
streamlit run streamlit_app.py

# 3. (Optional) Register daily 9:00 AM IST Windows Task Scheduler job
powershell -ExecutionPolicy Bypass -File scripts/setup_windows_scheduler.ps1
```

