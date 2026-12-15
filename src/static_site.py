"""Static HTML/JS dashboard generator for zero-cost Netlify hosting."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.config_loader import DAILY_REPORTS_DIR, OUTPUT_DIR, ROOT_DIR
from src.models import EvaluatedJob

SITE_DIR = ROOT_DIR / "site"


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Hyderabad AI/ML Job Agent (2026)</title>
  <style>
    :root {
      --bg: #f8fafc;
      --card: #ffffff;
      --text: #0f172a;
      --muted: #475569;
      --border: #e2e8f0;
      --primary: #1e3a5f;
      --primary-hover: #152c49;
      --green-bg: #dcfce7;
      --green-fg: #166534;
      --amber-bg: #fef3c7;
      --amber-fg: #92400e;
      --red-bg: #fee2e2;
      --red-fg: #991b1b;
      --blue-bg: #dbeafe;
      --blue-fg: #1e40af;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container { max-width: 1240px; margin: 0 auto; padding: 24px 16px 64px; }
    header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 16px; margin-bottom: 20px;
    }
    h1 { margin: 0; font-size: 1.65rem; color: var(--primary); }
    .subtitle { color: var(--muted); font-size: 0.92rem; margin-top: 4px; }
    .actions { display: flex; flex-wrap: wrap; gap: 10px; }
    .btn {
      display: inline-flex; align-items: center; gap: 6px; padding: 9px 14px;
      border-radius: 8px; border: 1px solid var(--border); background: var(--card);
      color: var(--text); font-size: 0.88rem; font-weight: 600; text-decoration: none; cursor: pointer;
    }
    .btn:hover { background: #f1f5f9; }
    .btn-primary { background: var(--primary); color: #fff; border-color: var(--primary); }
    .btn-primary:hover { background: var(--primary-hover); }
    .kpis {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 12px; margin-bottom: 20px;
    }
    .kpi {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px;
    }
    .kpi-label { font-size: 0.8rem; color: var(--muted); font-weight: 600; }
    .kpi-val { font-size: 1.6rem; font-weight: 700; margin-top: 4px; color: var(--primary); }
    .kpi-sub { font-size: 0.78rem; color: var(--green-fg); margin-top: 2px; }
    .panel {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 16px; margin-bottom: 18px;
    }
    .filters {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 12px; align-items: end;
    }
    label { display: block; font-size: 0.78rem; font-weight: 600; color: var(--muted); margin-bottom: 4px; }
    input, select, textarea {
      width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px;
      font-size: 0.88rem; background: #fff; color: var(--text);
    }
    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; }
    .tab {
      padding: 8px 14px; border-radius: 999px; border: 1px solid var(--border);
      background: var(--card); font-size: 0.85rem; font-weight: 600; cursor: pointer;
    }
    .tab.active { background: var(--primary); color: #fff; border-color: var(--primary); }
    .job-card {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 16px; margin-bottom: 12px;
      display: flex; flex-wrap: wrap; justify-content: space-between; gap: 16px;
    }
    .job-main { flex: 1 1 560px; }
    .job-side { flex: 0 0 210px; display: flex; flex-direction: column; gap: 8px; align-items: stretch; }
    .job-title { font-size: 1.08rem; font-weight: 700; margin: 0 0 4px; }
    .meta { font-size: 0.84rem; color: var(--muted); margin-bottom: 8px; }
    .badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 8px; }
    .badge {
      display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.75rem; font-weight: 600;
    }
    .b-eligible { background: var(--green-bg); color: var(--green-fg); }
    .b-unclear { background: var(--amber-bg); color: var(--amber-fg); }
    .b-ineligible { background: var(--red-bg); color: var(--red-fg); }
    .b-info { background: var(--blue-bg); color: var(--blue-fg); }
    .b-new { background: #ede9fe; color: #5b21b6; }
    .score-box {
      text-align: center; background: #f1f5f9; border-radius: 10px; padding: 8px;
    }
    .score-num { font-size: 1.35rem; font-weight: 800; color: var(--primary); }
    .skills-line { font-size: 0.83rem; color: var(--text); }
    dialog {
      border: 1px solid var(--border); border-radius: 14px; padding: 20px; max-width: 640px; width: 92%;
      box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
    }
    dialog::backdrop { background: rgba(15, 23, 42, 0.45); }
    .empty { text-align: center; padding: 36px; color: var(--muted); }
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Hyderabad AI/ML Fresher Job Agent (2026)</h1>
        <div class="subtitle" id="metaSubtitle">Loading verified jobs...</div>
      </div>
      <div class="actions">
        <button class="btn" id="openResumeBtn">Resume options</button>
        <a class="btn" href="./hyderabad_ai_jobs_tracker.xlsx" download>Download Excel (.xlsx)</a>
        <a class="btn" href="./daily_summary.md" download>Download Daily Digest (.md)</a>
      </div>
    </header>

    <section class="kpis" id="kpiRow"></section>

    <section class="panel">
      <div class="filters">
        <div>
          <label for="searchInput">Search company, role, skill, or area</label>
          <input id="searchInput" type="text" placeholder="e.g. FastAPI, RAG, Qualcomm, HITEC City..." />
        </div>
        <div>
          <label for="typeSelect">Job type</label>
          <select id="typeSelect">
            <option value="ALL">All types</option>
            <option value="Full-time">Full-time</option>
            <option value="Trainee">Trainee</option>
            <option value="Internship">Internship</option>
          </select>
        </div>
        <div>
          <label for="eligSelect">Eligibility status</label>
          <select id="eligSelect">
            <option value="ACTIVE">Eligible & Unclear (Active)</option>
            <option value="Eligible">Eligible only</option>
            <option value="Unclear">Unclear (Needs review)</option>
            <option value="Ineligible">Ineligible / Filtered out</option>
            <option value="ALL">All statuses</option>
          </select>
        </div>
        <div>
          <label for="modeSelect">Work mode</label>
          <select id="modeSelect">
            <option value="ALL">All modes</option>
            <option value="Work from Office">Work from Office</option>
            <option value="Hybrid">Hybrid</option>
            <option value="Remote">Remote</option>
            <option value="Not disclosed">Not disclosed</option>
          </select>
        </div>
        <div>
          <label for="minScoreInput">Min score: <span id="minScoreVal">0</span></label>
          <input id="minScoreInput" type="range" min="0" max="100" step="5" value="0" />
        </div>
        <div>
          <label for="sortSelect">Sort by</label>
          <select id="sortSelect">
            <option value="score">Rank score (high to low)</option>
            <option value="skills">Skills match %</option>
            <option value="company">Company A-Z</option>
          </select>
        </div>
      </div>
    </section>

    <div class="tabs">
      <button class="tab active" data-tab="all">All filtered jobs</button>
      <button class="tab" data-tab="best5">Best 5 picks</button>
      <button class="tab" data-tab="fulltime">Full-time & Trainee (Resume match)</button>
      <button class="tab" data-tab="new">New today</button>
    </div>

    <main id="jobsList"></main>
  </div>

  <dialog id="resumeDialog">
    <h3 style="margin-top:0">Resume options (browser skill matcher)</h3>
    <p style="font-size:0.86rem;color:#475569">
      Upload a <code>.txt</code>/<code>.md</code> resume or paste your skills below. Matching happens locally in your browser (zero tokens) and boosts jobs matching your resume.
    </p>
    <input type="file" id="resumeFile" accept=".txt,.md" style="margin-bottom:10px" />
    <textarea id="resumeText" rows="6" placeholder="e.g. Python, FastAPI, React, RAG, LLM APIs, NLP, MQTT, Cloud Computing..."></textarea>
    <div style="display:flex;gap:10px;justify-content:flex-end;margin-top:12px">
      <button class="btn" id="clearResumeBtn">Reset</button>
      <button class="btn" id="closeResumeBtn">Close</button>
      <button class="btn btn-primary" id="saveResumeBtn">Apply resume boost</button>
    </div>
  </dialog>

  <script>
    const STATE = { data: null, tab: "all", customSkills: [] };

    function loadSavedCustomResume() {
      const raw = localStorage.getItem("hyd_resume_skills") || "";
      if (raw) {
        document.getElementById("resumeText").value = raw;
        STATE.customSkills = extractResumeTokens(raw);
      }
    }

    function extractResumeTokens(text) {
      return text.toLowerCase().split(/[^a-z0-9+#.]+/).filter(w => w.length >= 2);
    }

    function getUserTrackerStatus(uid) {
      return localStorage.getItem("tracker_" + uid) || "Not Applied";
    }

    function setUserTrackerStatus(uid, val) {
      localStorage.setItem("tracker_" + uid, val);
    }

    function computeEffectiveScore(job) {
      if (!STATE.customSkills.length) return job.overall_rank_score;
      const hay = (job.job_role + " " + job.required_skills + " " + job.job_description).toLowerCase();
      const hits = new Set(STATE.customSkills.filter(tok => hay.includes(tok)));
      const boost = Math.min(15, hits.size * 2.5);
      return Math.min(100, +(job.overall_rank_score + boost).toFixed(1));
    }

    function render() {
      if (!STATE.data) return;
      const jobs = STATE.data.jobs || [];
      const activeEligible = jobs.filter(j => j.job_status === "Open" && j.eligibility_status === "Eligible");
      const ftLeads = jobs.filter(j => j.job_status !== "Closed" && (j.job_type === "Full-time" || j.job_type === "Trainee") && j.eligibility_status !== "Ineligible");
      const unclear = jobs.filter(j => j.job_status !== "Closed" && j.eligibility_status === "Unclear");
      const newToday = jobs.filter(j => j.is_new_today && j.job_status !== "Closed");

      document.getElementById("metaSubtitle").textContent =
        `Last updated: ${STATE.data.generated_at} · ${jobs.length} tracked roles · Zero-cost static dashboard`;

      document.getElementById("kpiRow").innerHTML = `
        <div class="kpi"><div class="kpi-label">Active eligible</div><div class="kpi-val">${activeEligible.length}</div><div class="kpi-sub">+${newToday.length} new today</div></div>
        <div class="kpi"><div class="kpi-label">Full-time & trainee leads</div><div class="kpi-val">${ftLeads.length}</div></div>
        <div class="kpi"><div class="kpi-label">Needs review (Unclear)</div><div class="kpi-val">${unclear.length}</div></div>
        <div class="kpi"><div class="kpi-label">Total tracked</div><div class="kpi-val">${jobs.length}</div></div>
      `;

      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const typeVal = document.getElementById("typeSelect").value;
      const eligVal = document.getElementById("eligSelect").value;
      const modeVal = document.getElementById("modeSelect").value;
      const minScore = Number(document.getElementById("minScoreInput").value);
      const sortBy = document.getElementById("sortSelect").value;

      let filtered = jobs.map(j => ({ ...j, effective_score: computeEffectiveScore(j) })).filter(j => {
        if (STATE.tab === "fulltime" && !(j.job_type === "Full-time" || j.job_type === "Trainee")) return false;
        if (STATE.tab === "new" && !j.is_new_today) return false;
        if (typeVal !== "ALL" && j.job_type !== typeVal) return false;
        if (modeVal !== "ALL" && j.work_mode !== modeVal) return false;
        if (eligVal === "ACTIVE" && j.eligibility_status === "Ineligible") return false;
        else if (eligVal !== "ALL" && eligVal !== "ACTIVE" && j.eligibility_status !== eligVal) return false;
        if (j.effective_score < minScore) return false;
        if (q) {
          const blob = `${j.company_name} ${j.job_role} ${j.required_skills} ${j.location} ${(j.matched_skills || []).join(" ")}`.toLowerCase();
          if (!blob.includes(q)) return false;
        }
        return true;
      });

      if (sortBy === "skills") filtered.sort((a, b) => b.skills_match_score - a.skills_match_score);
      else if (sortBy === "company") filtered.sort((a, b) => a.company_name.localeCompare(b.company_name));
      else filtered.sort((a, b) => b.effective_score - a.effective_score);

      if (STATE.tab === "best5") filtered = filtered.slice(0, 5);

      const listEl = document.getElementById("jobsList");
      if (!filtered.length) {
        listEl.innerHTML = `<div class="panel empty">No jobs match the current filters.</div>`;
        return;
      }

      listEl.innerHTML = filtered.map(j => {
        const eligClass = j.eligibility_status === "Eligible" ? "b-eligible" : (j.eligibility_status === "Unclear" ? "b-unclear" : "b-ineligible");
        const tracked = getUserTrackerStatus(j.job_uid);
        return `
          <article class="job-card">
            <div class="job-main">
              <div class="badges">
                <span class="badge ${eligClass}">${j.eligibility_status}</span>
                <span class="badge b-info">${j.job_type}</span>
                <span class="badge b-info">${j.work_mode}</span>
                ${j.is_new_today ? '<span class="badge b-new">New Today</span>' : ''}
              </div>
              <h2 class="job-title">${escapeHtml(j.company_name)} — ${escapeHtml(j.job_role)}</h2>
              <div class="meta">
                ${escapeHtml(j.location)} · Exp: ${escapeHtml(j.required_experience)} · Pay: ${escapeHtml(j.salary_stipend)} · Source: ${escapeHtml(j.source_platform)}
              </div>
              <div class="skills-line">
                <strong>Skills match:</strong> ${j.skills_match_score}% ·
                <strong>Matched:</strong> ${escapeHtml((j.matched_skills || []).join(", ") || "Core engineering")} ·
                <strong>Resume keywords:</strong> ${escapeHtml((j.resume_keywords_to_highlight || []).join(", ") || "Python, AI/ML")}
              </div>
            </div>
            <div class="job-side">
              <div class="score-box">
                <div style="font-size:0.75rem;color:#475569;font-weight:600">MATCH SCORE</div>
                <div class="score-num">${j.effective_score}/100</div>
              </div>
              <a class="btn btn-primary" href="${escapeAttr(j.official_application_link)}" target="_blank" rel="noopener noreferrer" style="justify-content:center">Apply directly ↗</a>
              <select onchange="onTrackerChange('${j.job_uid}', this.value)" aria-label="Application status">
                ${["Not Applied", "Saved", "Applied", "Interview", "Rejected"].map(opt =>
                  `<option value="${opt}" ${opt === tracked ? "selected" : ""}>${opt}</option>`
                ).join("")}
              </select>
            </div>
          </article>
        `;
      }).join("");
    }

    window.onTrackerChange = function(uid, val) {
      setUserTrackerStatus(uid, val);
    };

    function escapeHtml(s) {
      return String(s || "").replace(/[&<>"']/g, c => ({ "&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;" }[c]));
    }
    function escapeAttr(s) { return escapeHtml(s); }

    document.querySelectorAll(".tab").forEach(btn => {
      btn.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        STATE.tab = btn.dataset.tab;
        render();
      });
    });

    ["searchInput", "typeSelect", "eligSelect", "modeSelect", "sortSelect"].forEach(id => {
      document.getElementById(id).addEventListener("input", render);
      document.getElementById(id).addEventListener("change", render);
    });
    document.getElementById("minScoreInput").addEventListener("input", e => {
      document.getElementById("minScoreVal").textContent = e.target.value;
      render();
    });

    const dlg = document.getElementById("resumeDialog");
    document.getElementById("openResumeBtn").onclick = () => dlg.showModal();
    document.getElementById("closeResumeBtn").onclick = () => dlg.close();
    document.getElementById("resumeFile").onchange = async (e) => {
      const f = e.target.files[0];
      if (f) document.getElementById("resumeText").value = await f.text();
    };
    document.getElementById("saveResumeBtn").onclick = () => {
      const txt = document.getElementById("resumeText").value.trim();
      localStorage.setItem("hyd_resume_skills", txt);
      STATE.customSkills = extractResumeTokens(txt);
      dlg.close();
      render();
    };
    document.getElementById("clearResumeBtn").onclick = () => {
      localStorage.removeItem("hyd_resume_skills");
      document.getElementById("resumeText").value = "";
      STATE.customSkills = [];
      dlg.close();
      render();
    };

    loadSavedCustomResume();
    fetch("./jobs.json").then(r => r.json()).then(d => { STATE.data = d; render(); });
  </script>
</body>
</html>
"""


def build_static_site(
    jobs: list[EvaluatedJob],
    site_dir: Path | None = None,
) -> Path:
    """Export static Netlify-ready HTML, JSON, Excel tracker, and Markdown summary."""
    target_dir = site_dir or SITE_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    now_ist = datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M IST")
    payload: dict[str, Any] = {
        "generated_at": now_ist,
        "total_jobs": len(jobs),
        "jobs": [j.model_dump() for j in jobs],
    }

    (target_dir / "jobs.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (target_dir / "index.html").write_text(HTML_TEMPLATE, encoding="utf-8")

    excel_src = OUTPUT_DIR / "hyderabad_ai_jobs_tracker.xlsx"
    if excel_src.exists():
        shutil.copy2(excel_src, target_dir / "hyderabad_ai_jobs_tracker.xlsx")

    latest_md = sorted(DAILY_REPORTS_DIR.glob("summary_*.md"), reverse=True)
    if latest_md:
        shutil.copy2(latest_md[0], target_dir / "daily_summary.md")

    return target_dir
