"""Build the immutable C-RL snapshot directly from CodeNet staging."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Support the established direct-file invocation as well as python -m.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipelines.codenet.options import SnapshotOptions
from pipelines.codenet.snapshot import run


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--staging-dir", type=Path, default=Path("/srv/guidelet/staging/codenet")
    )
    parser.add_argument(
        "--output-dir", type=Path, default=Path("/srv/guidelet/snapshots/rl/v1")
    )
    parser.add_argument("--seeds-dir", type=Path, default=Path("./seeds"))
    parser.add_argument("--temp-directory", type=Path, required=True)
    parser.add_argument("--git-sha", required=True)
    parser.add_argument("--limit-problems", type=int)
    parser.add_argument("--memory-limit", default="512MB")
    return parser.parse_args(argv)


def main() -> int:
    return run(SnapshotOptions(**vars(parse_args())))


if __name__ == "__main__":
    raise SystemExit(main())
