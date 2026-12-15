"""CLI script to rebuild the static Netlify dashboard from the latest SQLite tracker."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.static_site import build_static_site
from src.storage import JobStorage


def main() -> int:
    jobs = JobStorage().load_all_jobs()
    out_dir = build_static_site(jobs)
    print(f"Built static Netlify site ({len(jobs)} jobs) at {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
