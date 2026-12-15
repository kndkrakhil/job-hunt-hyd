"""Deterministic HTML & text extractors for job postings (zero LLM tokens)."""

from __future__ import annotations

import html
import re
from bs4 import BeautifulSoup

from src.models import JobType, WorkMode


KNOWN_SKILLS = [
    "Python",
    "C",
    "C++",
    "Java",
    "JavaScript",
    "TypeScript",
    "FastAPI",
    "Flask",
    "Django",
    "React",
    "Node.js",
    "REST APIs",
    "REST API",
    "GraphQL",
    "Artificial Intelligence",
    "Machine Learning",
    "Deep Learning",
    "NLP",
    "Natural Language Processing",
    "RAG",
    "Retrieval Augmented Generation",
    "Generative AI",
    "GenAI",
    "LLM",
    "LLMs",
    "Prompt Engineering",
    "Agentic AI",
    "LangChain",
    "LangGraph",
    "AI Automation",
    "Computer Vision",
    "Data Annotation",
    "PyTorch",
    "TensorFlow",
    "Scikit-learn",
    "Pandas",
    "NumPy",
    "SQL",
    "PostgreSQL",
    "Supabase",
    "MongoDB",
    "Docker",
    "Kubernetes",
    "AWS",
    "Azure",
    "GCP",
    "Cloud Computing",
    "MQTT",
    "IoT",
    "Industrial IoT",
    "Git",
    "GitHub",
    "Figma",
    "Transformers",
    "Hugging Face",
    "Vector Database",
    "Embeddings",
]

CLOSED_MARKERS = [
    "no longer accepting applications",
    "this job is no longer available",
    "position has been filled",
    "job has been closed",
    "posting has expired",
    "this requisition is closed",
    "page not found",
    "sorry, we couldn't find that job",
    "the job you are looking for is no longer open",
]

AI_ROLE_KEYWORDS = [
    "ai",
    "ml",
    "machine learning",
    "deep learning",
    "generative",
    "genai",
    "llm",
    "nlp",
    "rag",
    "agentic",
    "automation",
    "artificial intelligence",
    "python",
    "data scien",
    "computer vision",
    "annotation",
    "graduate engineer",
    "software engineer",
    "research assistant",
    "research intern",
    "sde",
    "backend",
    "full stack",
    "fullstack",
    "associate",
    "developer",
    "cloud",
    "iot",
    "robotics",
    "autonomous",
]


def html_to_clean_text(raw_html: str) -> str:
    """Convert HTML (including escaped HTML entities) to normalized plain text."""
    if not raw_html:
        return ""
    unescaped = html.unescape(raw_html)
    soup = BeautifulSoup(unescaped, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def is_target_role_title(title: str) -> bool:
    """Check whether a job title aligns with target AI/ML/GenAI/Python/Fresher roles."""
    lower = f" {title.lower()} "
    if any(
        bad in lower
        for bad in (
            "principal",
            "staff ",
            "director",
            "vp ",
            "vice president",
            "manager",
            "architect",
            "lead ",
            "senior ",
            "sr.",
            "sr ",
            "iii",
            "iv ",
            "head of",
            "account executive",
            "sales ",
            "recruiter",
            "hr ",
        )
    ):
        return False
    for kw in AI_ROLE_KEYWORDS:
        if len(kw) <= 4:
            if re.search(rf"\b{re.escape(kw)}\b", lower):
                return True
        elif kw in lower:
            return True
    return False


def detect_closed_posting(text: str) -> bool:
    lower = text.lower()
    return any(marker in lower for marker in CLOSED_MARKERS)


def infer_job_type(title: str, text: str) -> JobType:
    combined = f"{title} {text[:800]}".lower()
    if any(k in combined for k in ("intern", "internship", "summer intern", "winter intern")):
        return "Internship"
    if any(k in combined for k in ("graduate engineer trainee", "trainee", "apprentice", "get ")):
        return "Trainee"
    return "Full-time"


def infer_work_mode(location: str, text: str) -> WorkMode:
    combined = f"{location} {text[:1200]}".lower()
    if "hybrid" in combined:
        return "Hybrid"
    if any(k in combined for k in ("remote", "work from home", "wfh")):
        return "Remote"
    if any(k in combined for k in ("on-site", "onsite", "work from office", "in-office", "in office")):
        return "Work from Office"
    return "Not disclosed"


def extract_experience(text: str, title: str = "") -> str:
    combined = f"{title}\n{text}"
    patterns = [
        r"(\d+\s*(?:\+|to|-|–)\s*\d*\s*years?(?:\s+of\s+experience)?)",
        r"(\d+\+\s*years?(?:\s+of\s+experience)?)",
        r"(0\s*[-–to]+\s*[12]\s*years?)",
        r"(fresher[s]?|entry[\s-]level|new grad(?:uate)?|0\s*years?)",
    ]
    for pat in patterns:
        match = re.search(pat, combined, flags=re.IGNORECASE)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip()
    return "Not disclosed"


def extract_graduation_eligibility(text: str) -> str:
    lower = text.lower()
    snippets: list[str] = []
    for pat in [
        r"(b\.?\s*tech|b\.?\s*e\.?|bachelor(?:'s)?|graduate|m\.?\s*tech|mca|ece|cse)[^.\n]{0,90}",
        r"(2025|2026|2027|2028)\s*(?:batch|pass\s*out|graduate|graduating)[^.\n]{0,60}",
        r"(currently enrolled|pursuing a degree|returning to school|active student)[^.\n]{0,60}",
    ]:
        for m in re.finditer(pat, lower, flags=re.IGNORECASE):
            cleaned = re.sub(r"\s+", " ", m.group(0)).strip(" .,-;:")
            if cleaned and cleaned not in snippets:
                snippets.append(cleaned)
            if len(snippets) >= 2:
                break
    return " | ".join(snippets) if snippets else "Not disclosed"


def extract_salary_stipend(text: str) -> str:
    patterns = [
        r"(?:₹|INR|Rs\.?)\s*\d[\d,]*(?:\.\d+)?\s*(?:LPA|lpa|lakhs?|K|k|per month|/month|pm|p\.m\.)?(?:\s*[-–to]+\s*(?:₹|INR|Rs\.?)?\s*\d[\d,]*(?:\.\d+)?\s*(?:LPA|lpa|lakhs?|K|k|per month|/month|pm|p\.m\.)?)?",
        r"\$\s*\d[\d,]*(?:k|K)?(?:\s*[-–to]+\s*\$?\d[\d,]*(?:k|K)?)?(?:\s*/\s*(?:year|yr|month|hr|hour))?",
        r"(?:stipend|salary|compensation|ctc)\s*[:\-]\s*([^\n.;]{3,60})",
    ]
    for pat in patterns:
        match = re.search(pat, text, flags=re.IGNORECASE)
        if match:
            val = re.sub(r"\s+", " ", match.group(0)).strip()
            if any(ch.isdigit() for ch in val):
                return val[:80]
    if re.search(r"\bunpaid\b", text, flags=re.IGNORECASE):
        return "Unpaid"
    return "Not disclosed"


def extract_deadline(text: str) -> str:
    pat = r"(?:application deadline|apply by|last date(?: to apply)?|closing date)\s*[:\-]?\s*([A-Za-z0-9,\s/-]{4,35})"
    match = re.search(pat, text, flags=re.IGNORECASE)
    if match:
        return re.sub(r"\s+", " ", match.group(1)).strip(" .")
    return "Not disclosed"


def extract_skills(text: str) -> list[str]:
    found: list[str] = []
    lower = text.lower()
    for skill in KNOWN_SKILLS:
        # Word-boundary matching for short tokens like C, AI, ML, NLP, RAG
        escaped = re.escape(skill.lower())
        if len(skill) <= 3:
            pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9+])"
        else:
            pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
        if re.search(pattern, lower):
            if skill not in found:
                found.append(skill)
    return found

