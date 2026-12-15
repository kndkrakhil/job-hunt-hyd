"""Zero-token local resume parser (PDF, DOCX, TXT/MD) & full-time query generator."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from docx import Document

from src.config_loader import DATA_DIR, ensure_runtime_dirs
from src.extractors import extract_skills

RESUME_STATE_PATH = DATA_DIR / "resume_profile.json"


def parse_resume_bytes(filename: str, raw_bytes: bytes) -> str:
    """Extract clean plain text from PDF, DOCX, TXT, or MD bytes locally."""
    lower = filename.lower()
    if lower.endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(p.strip() for p in pages if p.strip()).strip()
    if lower.endswith(".docx"):
        doc = Document(io.BytesIO(raw_bytes))
        parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(cell.text.strip() for cell in row.cells if cell.text.strip())
                if row_text:
                    parts.append(row_text)
        return "\n".join(parts).strip()
    return raw_bytes.decode("utf-8", errors="ignore").strip()


def build_fulltime_queries_from_resume(resume_text: str, skills: list[str]) -> list[str]:
    """Generate targeted full-time fresher search queries based on resume skills & projects."""
    lower = resume_text.lower()
    skill_set = {s.lower() for s in skills}
    queries: list[str] = [
        "Junior AI Engineer Full Time",
        "Generative AI Engineer Fresher",
        "Graduate Engineer Trainee AI ML",
        "Associate Software Engineer Python",
    ]

    if any(k in lower or k in skill_set for k in ("rag", "llm", "generative ai", "nlp")):
        queries.append("LLM RAG Engineer Fresher")
    if "fastapi" in lower or "fastapi" in skill_set or "rest api" in lower:
        queries.append("Python FastAPI Backend Developer Fresher")
    if "react" in lower or "react" in skill_set:
        queries.append("Python React Full Stack Developer Fresher")
    if any(k in lower or k in skill_set for k in ("ai automation", "agentic", "langchain")):
        queries.append("AI Automation Agentic Developer")
    if any(k in lower or k in skill_set for k in ("computer vision", "data annotation", "opencv")):
        queries.append("Computer Vision Engineer Fresher")
    if any(k in lower or k in skill_set for k in ("iot", "mqtt", "cloud computing")):
        queries.append("Python Cloud IoT Engineer Fresher")

    # Deduplicate preserving order
    seen: set[str] = set()
    unique: list[str] = []
    for q in queries:
        if q.lower() not in seen:
            seen.add(q.lower())
            unique.append(q)
    return unique[:8]


def save_active_resume(filename: str, resume_text: str) -> dict[str, Any]:
    """Persist parsed resume text, extracted skills, and full-time queries to data/resume_profile.json."""
    ensure_runtime_dirs()
    skills = extract_skills(resume_text)
    queries = build_fulltime_queries_from_resume(resume_text, skills)
    payload = {
        "filename": filename,
        "resume_text": resume_text,
        "extracted_skills": skills,
        "fulltime_queries": queries,
    }
    RESUME_STATE_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def load_active_resume() -> dict[str, Any] | None:
    """Load persisted custom resume if one has been uploaded/saved."""
    if not RESUME_STATE_PATH.exists():
        return None
    try:
        data = json.loads(RESUME_STATE_PATH.read_text(encoding="utf-8"))
        if data.get("resume_text"):
            return data
    except Exception:
        return None
    return None


def clear_active_resume() -> None:
    if RESUME_STATE_PATH.exists():
        RESUME_STATE_PATH.unlink()

