"""Read-only open-r1 EDA: M1-M5, without PostgreSQL or executing submissions.

Outputs:
    summary.json, report.md, rating_hist.csv, tags.csv, language_map.csv,
    funnel.csv, title_overlap.csv.

Example:
    python eda.py /srv/guidelet/lake/raw/open-r1/2026-10-15 \
        -o /srv/guidelet/reports/openr1-eda \
        --codenet-problems /srv/guidelet/staging/codenet/problem_list.parquet \
        --git-sha <40-hex-sha> --threads 1 --memory-limit 1GB \
        --temp-directory /srv/guidelet/tmp/openr1-eda

Exit codes: 0 = completed; 1 = invalid input or execution failure.
Only aggregate values, problem IDs and titles are exported.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Support the established direct-file invocation as well as python -m.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipelines.openr1.analysis import run
from pipelines.openr1.options import AnalysisOptions


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_dir", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    parser.add_argument("--codenet-problems", required=True, type=Path)
    parser.add_argument("--git-sha", required=True)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--memory-limit", default="1GB")
    parser.add_argument("--temp-directory", type=Path)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return run(AnalysisOptions(**vars(parse_args(argv))))


if __name__ == "__main__":
    raise SystemExit(main())
