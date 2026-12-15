"""Daily CLI entrypoint for the 9:00 AM IST Hyderabad AI/ML Fresher Job Search Agent."""

from __future__ import annotations

import argparse
import json
import sys

from src.pipeline import JobSearchPipeline


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the 3-agent Hyderabad 2026 AI/ML job discovery & verification pipeline."
    )
    parser.add_argument(
        "--no-linkedin",
        action="store_true",
        help="Skip LinkedIn public guest job search.",
    )
    parser.add_argument(
        "--no-ddg",
        action="store_true",
        help="Skip DuckDuckGo ATS discovery search.",
    )
    parser.add_argument(
        "--no-reverify",
        action="store_true",
        help="Skip re-verifying previously saved open job links.",
    )
    parser.add_argument(
        "--fulltime-only",
        action="store_true",
        help="Discover and track Full-time and Trainee roles based on your resume.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output run summary as JSON.",
    )
    args = parser.parse_args()

    pipeline = JobSearchPipeline()
    result = pipeline.run(
        include_linkedin=not args.no_linkedin,
        include_ddg=not args.no_ddg,
        reverify_existing=not args.no_reverify,
        fulltime_only=args.fulltime_only,
        progress_cb=None if args.json else lambda msg: print(f"[*] {msg}"),
    )

    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print("\n=== Daily Job Discovery Summary ===")
        print(f"Run Time:          {result['run_at']}")
        print(f"Sources Checked:   {result['sources_checked']} (Succeeded: {result['sources_succeeded']})")
        print(f"Jobs Discovered:   {result['discovered_count']}")
        print(f"New Today:         {result['new_today']}")
        print(f"Eligible & Open:   {result['eligible_open']}")
        print(f"Closed Detected:   {result['closed_today']}")
        print(f"Excel Tracker:     {result['excel_path']}")
        print(f"Daily Summary MD:  {result['summary_path']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

