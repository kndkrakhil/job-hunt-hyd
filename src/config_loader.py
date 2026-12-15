"""Configuration loader for candidate profile, target companies, and ranking weights."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = ROOT_DIR / "config"
DATA_DIR = ROOT_DIR / "data"
OUTPUT_DIR = ROOT_DIR / "output"
DAILY_REPORTS_DIR = OUTPUT_DIR / "daily_reports"


def load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_candidate_profile(path: Path | None = None) -> dict[str, Any]:
    return load_yaml(path or (CONFIG_DIR / "candidate_profile.yaml"))


def load_companies_config(path: Path | None = None) -> dict[str, Any]:
    return load_yaml(path or (CONFIG_DIR / "companies.yaml"))


def ensure_runtime_dirs() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    DAILY_REPORTS_DIR.mkdir(parents=True, exist_ok=True)

