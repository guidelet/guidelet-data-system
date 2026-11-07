from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

from pipelines.calibration.checklist_report import extended_descriptives
from pipelines.calibration.inputs import InputError, is_blank, prepare_inputs
from pipelines.calibration.metrics import (
    confusion_matrix,
    criterion_result,
    describe,
    paired_levels,
    weighted_kappa,
)
from pipelines.calibration.rendering import render_markdown
from pipelines.calibration.schemas import (
    BOOTSTRAP_ITERATIONS,
    CRITERIA,
    LEVELS,
    THRESHOLD,
    CalibrationOptions,
)


def build_report(args: CalibrationOptions) -> dict:
    a, b, sources = prepare_inputs(Path(args.rater_a), Path(args.rater_b), args.phase)
    requested = sorted({sid for sid in args.exclude.split(",") if not is_blank(sid)})
    excluded = sorted(set(requested) & a.keys())
    absent = sorted(set(requested) - a.keys())
    ids = sorted(a.keys() - set(excluded))

    first = next(iter(a.values()))
    main = {
        criterion: criterion_result(
            paired_levels(a, b, ids, criterion), criterion, args.seed
        )
        for criterion in CRITERIA
    }

    na_matrix = np.zeros((2, 2), dtype=np.int64)
    for sid in ids:
        state_a = int(a[sid]["B1_level"] in LEVELS)
        state_b = int(b[sid]["B1_level"] in LEVELS)
        na_matrix[state_a, state_b] += 1

    languages = _language_results(a, b, ids, main)

    return {
        "parameters": {
            "sources": sources,
            "phase": args.phase,
            "seed": args.seed,
            "rubricVersion": first["rubricVersion"],
            "measurementNumber": first["measurementNumber"],
            "exclude_requested": requested,
            "excluded_ids": excluded,
            "excluded_count": len(excluded),
            "exclude_not_found": absent,
            "n_before_exclusion": len(a),
            "n_after_exclusion": len(ids),
            "bootstrap_iterations": BOOTSTRAP_ITERATIONS,
            "decision_threshold": THRESHOLD,
        },
        "main": main,
        "b1_applicability": {
            "labels": ["N/A", "Có điểm"],
            "n": len(ids),
            "matrix": na_matrix.tolist(),
            "agreement_pct": (
                float(100 * np.trace(na_matrix) / len(ids)) if ids else None
            ),
            "decision_threshold": None,
        },
        "languages": languages,
        **extended_descriptives(a, b, ids),
    }


def run(args: CalibrationOptions) -> int:
    out = Path(args.out)
    try:
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise InputError(f"--out phải chưa tồn tại hoặc là thư mục rỗng: {out}")
        report = build_report(args)
        json_text = (
            json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        )
        markdown = render_markdown(report)
        out.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also prevents overwriting a concurrently created file.
        for name, content in (("report.json", json_text), ("report.md", markdown)):
            with (out / name).open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
    except (InputError, OSError, ValueError) as exc:
        print(f"VI PHẠM / LỖI:\n{exc}", file=sys.stderr)
        return 1
    print(f"Đã ghi {out / 'report.md'} và {out / 'report.json'}")
    return 0


def _language_results(a: dict, b: dict, ids: list[str], main: dict) -> list[dict]:
    languages = []
    for language in sorted({a[sid]["language"] for sid in ids}):
        group_ids = [sid for sid in ids if a[sid]["language"] == language]
        criteria = {}
        for criterion in CRITERIA:
            pairs = paired_levels(a, b, group_ids, criterion)
            result = describe(pairs)
            overall_pct = main[criterion]["exact_pct"]
            group_pct = result["exact_pct"]
            result.update(
                {
                    "linear_kappa": (
                        weighted_kappa(confusion_matrix(pairs))
                        if len(pairs) >= 20
                        else None
                    ),
                    "kappa_reason": (
                        "n < 20: không báo kappa"
                        if len(pairs) < 20
                        else "Kỳ vọng bất đồng bằng 0"
                        if weighted_kappa(confusion_matrix(pairs)) is None
                        else None
                    ),
                    "warning": (
                        overall_pct is not None
                        and group_pct is not None
                        and overall_pct - group_pct > 15
                    ),
                }
            )
            criteria[criterion] = result
        languages.append(
            {
                "language": language,
                "n_submissions": len(group_ids),
                "criteria": criteria,
            }
        )
    return languages
