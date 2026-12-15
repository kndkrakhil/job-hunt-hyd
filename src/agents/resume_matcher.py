"""Agent 3: Resume Matcher — TF-IDF + skill overlap scoring and 40/25/20/15 ranking (zero paid tokens)."""

from __future__ import annotations

import re
from typing import Any

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.models import EligibilityStatus, EvaluatedJob, RawJobPosting


# Synonym groups so candidate skills match standard JD phrasing
SKILL_SYNONYMS: dict[str, list[str]] = {
    "Python": ["python"],
    "C": [" c ", "c programming", "c/c++"],
    "Artificial Intelligence": ["artificial intelligence", "ai ", " ai"],
    "Machine Learning": ["machine learning", "ml ", " ml", "scikit-learn", "mlops"],
    "NLP": ["nlp", "natural language processing", "text mining", "spacy", "nltk"],
    "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented", "vector database", "embeddings"],
    "Data Annotation": ["data annotation", "image annotation", "labeling", "bounding box", "segmentation"],
    "Computer Vision": ["computer vision", "opencv", "object detection", "image segmentation"],
    "LLM APIs": ["llm", "large language model", "openai", "gemini", "claude", "hugging face", "transformers"],
    "Prompt Engineering": ["prompt engineering", "prompting", "few-shot", "system prompt"],
    "AI Automation": ["ai automation", "workflow automation", "agentic", "langchain", "langgraph"],
    "FastAPI": ["fastapi"],
    "REST APIs": ["rest api", "restful", "api development", "apis"],
    "React": ["react", "reactjs", "react.js"],
    "JavaScript": ["javascript", "js", "es6", "typescript"],
    "Supabase": ["supabase", "postgres", "postgresql"],
    "Cloud Computing": ["cloud computing", "aws", "azure", "gcp", "cloud"],
    "MQTT": ["mqtt", "iot", "industrial iot"],
    "Git": ["git", "version control"],
    "GitHub": ["github"],
    "Figma": ["figma", "ui/ux"],
}


class ResumeMatcherAgent:
    """Scores and ranks job postings against the 2026 ECE candidate's skills and projects."""

    def __init__(
        self,
        candidate_cfg: dict[str, Any],
        companies_cfg: dict[str, Any],
        custom_resume: dict[str, Any] | None = None,
    ) -> None:
        self.candidate_cfg = candidate_cfg
        self.custom_resume = custom_resume
        self.top_mncs = {c.lower() for c in companies_cfg.get("top_mncs", [])}
        weights = candidate_cfg.get("ranking_weights", {})
        self.w_skills = float(weights.get("skills_resume_match", 0.40))
        self.w_elig = float(weights.get("fresher_eligibility", 0.25))
        self.w_rep = float(weights.get("company_reputation", 0.20))
        self.w_growth = float(weights.get("salary_career_growth", 0.15))

        self.candidate_skills = self._flatten_skills()
        self.resume_corpus = self._build_resume_corpus()

    def _flatten_skills(self) -> list[str]:
        skills_cfg = self.candidate_cfg.get("skills", {})
        flat: list[str] = []
        for group in skills_cfg.values():
            if isinstance(group, list):
                for s in group:
                    if s not in flat:
                        flat.append(s)
        if self.custom_resume:
            for s in self.custom_resume.get("extracted_skills", []):
                if s not in flat:
                    flat.append(s)
        return flat

    def _build_resume_corpus(self) -> str:
        parts = list(self.candidate_skills)
        parts.extend(self.candidate_cfg.get("target_roles", []))
        for proj in self.candidate_cfg.get("projects", []):
            parts.append(str(proj.get("title", "")))
            parts.append(str(proj.get("summary", "")))
            parts.extend(str(k) for k in proj.get("keywords", []))
        if self.custom_resume and self.custom_resume.get("resume_text"):
            parts.append(str(self.custom_resume["resume_text"]))
        return " ".join(parts)

    def rescore_evaluated_job(self, job: EvaluatedJob) -> EvaluatedJob:
        """Re-score an already-stored EvaluatedJob against the active resume without re-fetching."""
        raw = RawJobPosting(
            company_name=job.company_name,
            job_role=job.job_role,
            job_type=job.job_type,
            location=job.location,
            work_mode=job.work_mode,
            required_experience=job.required_experience,
            graduation_eligibility=job.graduation_eligibility,
            required_skills=[s.strip() for s in job.required_skills.split(",") if s.strip() and s.strip() != "Not disclosed"],
            salary_stipend=job.salary_stipend,
            posting_date=job.posting_date,
            application_deadline=job.application_deadline,
            job_description=job.job_description,
            official_application_link=job.official_application_link,
            job_status=job.job_status,
            source_link=job.source_link,
            date_verified=job.date_verified,
            external_job_id=job.external_job_id,
            source_platform=job.source_platform,
            company_tier=job.company_tier if job.company_tier in ("mnc", "product", "startup", "other") else "other",  # type: ignore[arg-type]
        )
        rescored = self.evaluate_and_rank(
            raw,
            job.eligibility_status,
            job.fresher_eligibility_score,
            job.eligibility_reasons,
        )
        rescored.job_uid = job.job_uid
        rescored.first_seen_at = job.first_seen_at
        rescored.last_seen_at = job.last_seen_at
        rescored.is_new_today = job.is_new_today
        rescored.user_status = job.user_status
        return rescored

    def evaluate_and_rank(
        self,
        job: RawJobPosting,
        eligibility_status: EligibilityStatus,
        fresher_eligibility_score: float,
        eligibility_reasons: list[str],
    ) -> EvaluatedJob:
        """Compute 4-factor match score and return a fully scored EvaluatedJob."""
        jd_text = f"{job.job_role}\n{' '.join(job.required_skills)}\n{job.job_description}".strip()
        lower_jd = f" {jd_text.lower()} "

        # 1. Skills & Resume match (0-100)
        matched_skills: list[str] = []
        for skill in self.candidate_skills:
            aliases = SKILL_SYNONYMS.get(skill, [skill.lower()])
            if any(alias in lower_jd for alias in aliases):
                matched_skills.append(skill)

        missing_skills = [s for s in job.required_skills if s not in matched_skills]

        tfidf_sim = self._tfidf_similarity(self.resume_corpus, jd_text)
        # Normalize cosine similarity (typical strong JD overlap is 0.12 - 0.45)
        tfidf_score = min(100.0, (tfidf_sim / 0.35) * 100.0)
        skill_overlap_score = min(100.0, (len(matched_skills) / max(1, min(6, len(job.required_skills) or 4))) * 100.0)
        skills_match_score = round(0.55 * skill_overlap_score + 0.45 * tfidf_score, 1)

        # 2. Company reputation (0-100)
        company_lower = job.company_name.lower()
        if company_lower in self.top_mncs or job.company_tier == "mnc":
            reputation_score = 100.0
        elif job.company_tier == "product":
            reputation_score = 80.0
        else:
            reputation_score = 65.0

        # 3. Salary & career growth (0-100)
        growth_score = 55.0
        if job.salary_stipend not in ("Not disclosed", "Unpaid", ""):
            growth_score += 20.0
        if job.job_type in ("Full-time", "Trainee"):
            growth_score += 15.0
        elif job.job_type == "Internship":
            growth_score += 8.0
        if any(
            k in job.job_role.lower()
            for k in ("ai", "ml", "generative", "genai", "llm", "rag", "nlp", "agentic")
        ):
            growth_score += 10.0
        growth_score = min(100.0, growth_score)

        # Weighted final score
        overall = (
            self.w_skills * skills_match_score
            + self.w_elig * fresher_eligibility_score
            + self.w_rep * reputation_score
            + self.w_growth * growth_score
        )
        # Ensure Ineligible jobs always rank below Eligible/Unclear
        if eligibility_status == "Ineligible":
            overall = min(overall, 24.9)

        keywords_to_highlight = self._suggest_resume_highlights(matched_skills, lower_jd)

        return EvaluatedJob(
            job_uid=job.job_uid,
            company_name=job.company_name,
            job_role=job.job_role,
            job_type=job.job_type,
            location=job.location,
            work_mode=job.work_mode,
            required_experience=job.required_experience,
            graduation_eligibility=job.graduation_eligibility,
            required_skills=", ".join(job.required_skills) if job.required_skills else "Not disclosed",
            salary_stipend=job.salary_stipend,
            posting_date=job.posting_date,
            application_deadline=job.application_deadline,
            job_description=job.job_description or "Not disclosed",
            official_application_link=job.official_application_link,
            job_status=job.job_status,
            eligibility_status=eligibility_status,
            source_link=job.source_link,
            date_verified=job.date_verified,
            external_job_id=job.external_job_id,
            source_platform=job.source_platform,
            company_tier=job.company_tier,
            eligibility_reasons=eligibility_reasons,
            skills_match_score=round(skills_match_score, 1),
            fresher_eligibility_score=round(fresher_eligibility_score, 1),
            company_reputation_score=round(reputation_score, 1),
            salary_growth_score=round(growth_score, 1),
            overall_rank_score=round(overall, 1),
            matched_skills=matched_skills,
            missing_skills=missing_skills[:8],
            resume_keywords_to_highlight=keywords_to_highlight,
        )

    @staticmethod
    def _tfidf_similarity(text_a: str, text_b: str) -> float:
        if not text_a.strip() or not text_b.strip():
            return 0.0
        try:
            vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 2))
            matrix = vec.fit_transform([text_a, text_b])
            return float(cosine_similarity(matrix[0:1], matrix[1:2])[0][0])
        except ValueError:
            return 0.0

    def _suggest_resume_highlights(self, matched_skills: list[str], lower_jd: str) -> list[str]:
        highlights = list(matched_skills[:6])
        for proj in self.candidate_cfg.get("projects", []):
            title = str(proj.get("title", ""))
            kws = [str(k).lower() for k in proj.get("keywords", [])]
            if any(re.search(rf"\b{re.escape(k)}\b", lower_jd) for k in kws):
                highlights.append(f"Project: {title}")
        return highlights[:8]

