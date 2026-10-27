"""Paired calibration agreement from CSV files; no database access.

Run:
    python -m pipelines.calibration.kappa \
        --rater-a hau_CAL-0.csv --rater-b khoi_CAL-0.csv \
        --phase V1 --out calibration-report

Exit codes: 0 = report written; 1 = input or output error.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Support the established direct-file invocation as well as python -m.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipelines.calibration.report import run
from pipelines.calibration.schemas import CalibrationOptions


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rater-a", required=True)
    parser.add_argument("--rater-b", required=True)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--exclude", default="")
    parser.add_argument("--seed", type=int, default=20261013)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return run(CalibrationOptions(**vars(parse_args(argv))))


if __name__ == "__main__":
    raise SystemExit(main())
