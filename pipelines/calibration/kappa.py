"""Paired calibration agreement from CSV files; no database access.

Run:
    python -m pipelines.calibration.kappa \
        --rater-a hau_CAL-0.csv --rater-b khoi_CAL-0.csv \
        --phase V1 --out calibration-report

Exit codes: 0 = report written; 1 = input or output error.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import sys
from pathlib import Path

import numpy as np

COLUMNS = (
    "recordId", "sourceSubmissionId", "problemId", "language", "evalSet",
    "phase", "measurementNumber", "raterId", "raterExperience",
    "rubricVersion", "B1_level", "B1_naReason", "B2_level", "B3_level",
    "B4_naReason", "B1_evidence", "B2_evidence", "B3_evidence",
    "rationale", "freeNotes", "questionsAsked", "uncoveredNotes",
    "correctionOf", "scoredAt",
)
CRITERIA = ("B1", "B2", "B3")
NA_REASON = "NOT_APPLICABLE_BY_RUBRIC"
LEVELS = {"1", "2", "3", "4"}
BOOTSTRAP_ITERATIONS = 1000
THRESHOLD = 0.70


class InputError(ValueError):
    """One or more input violations."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rater-a", required=True)
    parser.add_argument("--rater-b", required=True)
    parser.add_argument("--phase", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--exclude", default="")
    parser.add_argument("--seed", type=int, default=20261013)
    return parser.parse_args(argv)


def is_blank(value: str) -> bool:
    return not value.strip()


def read_phase(path: Path, phase: str) -> tuple[list[dict], str]:
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    fields = reader.fieldnames or []
    missing = sorted(set(COLUMNS) - set(fields))
    duplicates = sorted({name for name in fields if fields.count(name) > 1})
    errors = []
    if missing:
        errors.append(f"{path}: thiếu cột: {missing}")
    if duplicates:
        errors.append(f"{path}: tên cột trùng: {duplicates}")
    if errors:
        raise InputError("\n".join(errors))

    rows = []
    for line, row in enumerate(reader, start=2):
        if None in row or any(row[name] is None for name in COLUMNS):
            errors.append(f"{path}: dòng {line}: số ô không khớp tiêu đề")
            continue
        if row["phase"] == phase:
            rows.append(row)
    if not rows:
        errors.append(f"{path}: không có dòng phase={phase!r}")
    if errors:
        raise InputError("\n".join(errors))
    return rows, digest


def resolve_corrections(rows: list[dict], label: str) -> list[dict]:
    errors = []
    records = {}
    for row in rows:
        rid = row["recordId"]
        if is_blank(rid):
            errors.append(f"{label}: recordId rỗng")
        elif rid in records:
            errors.append(f"{label}: recordId trùng: {rid}")
        else:
            records[rid] = row
    if errors:
        raise InputError("\n".join(errors))

    successors = {}
    for rid, row in records.items():
        target = row["correctionOf"]
        if is_blank(target):
            continue
        if target not in records:
            errors.append(
                f"{label}: {rid}: correctionOf trỏ tới recordId "
                f"không tồn tại trong phase: {target}"
            )
        elif target in successors:
            errors.append(
                f"{label}: hai dòng cùng sửa {target}: "
                f"{successors[target]}, {rid}"
            )
        else:
            successors[target] = rid

    completed = set()
    for start in records:
        current = start
        visited = set()
        while current in successors and current not in completed:
            if current in visited:
                errors.append(
                    f"{label}: chuỗi vòng correctionOf: {sorted(visited)}"
                )
                break
            visited.add(current)
            current = successors[current]
        completed.update(visited)

    if errors:
        raise InputError("\n".join(errors))
    return [row for rid, row in records.items() if rid not in successors]


def validate_rows(rows: list[dict], label: str) -> dict[str, dict]:
    errors = []
    indexed = {}
    for row in rows:
        sid = row["sourceSubmissionId"]
        prefix = f"{label}: recordId={row['recordId']}, bài={sid!r}"
        if is_blank(sid):
            errors.append(f"{prefix}: sourceSubmissionId rỗng")
        elif sid in indexed:
            errors.append(f"{prefix}: sourceSubmissionId trùng sau sửa lỗi")
        else:
            indexed[sid] = row

        if is_blank(row["language"]):
            errors.append(f"{prefix}: language rỗng")

        b1 = row["B1_level"]
        reason = row["B1_naReason"]
        scored = b1 in LEVELS and is_blank(reason)
        not_applicable = is_blank(b1) and reason == NA_REASON
        if not (scored or not_applicable):
            errors.append(f"{prefix}: cặp B1_level/B1_naReason không hợp lệ")

        for criterion in ("B2", "B3"):
            if row[f"{criterion}_level"] not in LEVELS:
                errors.append(f"{prefix}: {criterion}_level phải thuộc 1..4")

        for criterion in CRITERIA:
            if (
                row[f"{criterion}_level"] in {"1", "2"}
                and is_blank(row[f"{criterion}_evidence"])
            ):
                errors.append(f"{prefix}: {criterion} mức 1–2 thiếu evidence")

    for name in ("rubricVersion", "measurementNumber"):
        values = {row[name] for row in rows}
        if name == "rubricVersion":
            if len(values) != 1 or any(is_blank(value) for value in values):
                errors.append(f"{label}: {name} phải duy nhất và không rỗng")
        elif len(values) != 1:
            errors.append(f"{label}: {name} phải duy nhất (được phép rỗng)")

    if errors:
        raise InputError("\n".join(errors))
    return indexed


def prepare_inputs(
    path_a: Path, path_b: Path, phase: str
) -> tuple[dict, dict, list[str]]:
    indexed = []
    sources = []
    errors = []
    for label, path in (("rater-a", path_a), ("rater-b", path_b)):
        try:
            rows, digest = read_phase(path, phase)
            active = resolve_corrections(rows, label)
            indexed.append(validate_rows(active, label))
            sources.append({"path": str(path), "sha256": digest})
        except (InputError, OSError, UnicodeError, csv.Error) as exc:
            errors.append(str(exc))
    if errors:
        raise InputError("\n".join(errors))

    a, b = indexed
    only_a = sorted(a.keys() - b.keys())
    only_b = sorted(b.keys() - a.keys())
    if only_a:
        errors.append(f"Chỉ có ở rater-a: {only_a}")
    if only_b:
        errors.append(f"Chỉ có ở rater-b: {only_b}")

    for name in ("rubricVersion", "measurementNumber"):
        value_a = next(iter(a.values()))[name]
        value_b = next(iter(b.values()))[name]
        if value_a != value_b:
            errors.append(f"Hai file khác {name}: {value_a!r} / {value_b!r}")

    for sid in sorted(a.keys() & b.keys()):
        if a[sid]["language"] != b[sid]["language"]:
            errors.append(
                f"Bài {sid}: language khác nhau: "
                f"{a[sid]['language']!r} / {b[sid]['language']!r}"
            )
    if errors:
        raise InputError("\n".join(errors))
    return a, b, sources


def confusion_matrix(pairs: np.ndarray) -> np.ndarray:
    matrix = np.zeros((4, 4), dtype=np.int64)
    if len(pairs):
        np.add.at(matrix, (pairs[:, 0] - 1, pairs[:, 1] - 1), 1)
    return matrix


def weighted_kappa(matrix: np.ndarray, quadratic: bool = False) -> float | None:
    n = int(matrix.sum())
    if not n:
        return None
    distances = np.abs(np.arange(4)[:, None] - np.arange(4)[None, :]) / 3
    weights = distances**2 if quadratic else distances
    expected = np.outer(matrix.sum(axis=1), matrix.sum(axis=0)) / n
    expected_disagreement = float((weights * expected).sum())
    if expected_disagreement == 0:
        return None
    observed_disagreement = float((weights * matrix).sum())
    return 1.0 - observed_disagreement / expected_disagreement


def bootstrap_ci(pairs: np.ndarray, seed: int) -> dict:
    rng = np.random.default_rng(seed)
    estimates = []
    n = len(pairs)
    if n:
        for _ in range(BOOTSTRAP_ITERATIONS):
            sample = pairs[rng.integers(0, n, size=n)]
            estimate = weighted_kappa(confusion_matrix(sample))
            if estimate is not None:
                estimates.append(estimate)
    interval = (
        np.percentile(estimates, [2.5, 97.5]).tolist()
        if estimates else None
    )
    return {
        "iterations": BOOTSTRAP_ITERATIONS,
        "valid": len(estimates),
        "discarded": BOOTSTRAP_ITERATIONS - len(estimates),
        "interval": interval,
    }


def paired_levels(a: dict, b: dict, ids: list[str], criterion: str) -> np.ndarray:
    key = f"{criterion}_level"
    pairs = [
        (int(a[sid][key]), int(b[sid][key]))
        for sid in ids
        if a[sid][key] in LEVELS and b[sid][key] in LEVELS
    ]
    return np.asarray(pairs, dtype=np.int64).reshape(-1, 2)


def describe(pairs: np.ndarray) -> dict:
    matrix = confusion_matrix(pairs)
    n = len(pairs)
    differences = np.abs(pairs[:, 0] - pairs[:, 1])
    return {
        "n": n,
        "exact_pct": float(100 * np.mean(differences == 0)) if n else None,
        "within_one_pct": float(100 * np.mean(differences <= 1)) if n else None,
        "matrix": matrix.tolist(),
    }


def criterion_result(pairs: np.ndarray, criterion: str, seed: int) -> dict:
    result = describe(pairs)
    matrix = confusion_matrix(pairs)
    reason = None
    if criterion == "B1" and len(pairs) < 20:
        reason = "B1 có dưới 20 bài cả hai cùng cho điểm"
    elif not len(pairs):
        reason = "Không có bài hợp lệ"
    elif weighted_kappa(matrix) is None:
        reason = "Kỳ vọng bất đồng bằng 0"

    linear = None if reason else weighted_kappa(matrix)
    quadratic = None if reason else weighted_kappa(matrix, quadratic=True)
    result.update({
        "linear_kappa": linear,
        "quadratic_kappa": quadratic,
        "undefined_reason": reason,
        "bootstrap": bootstrap_ci(pairs, seed),
        "decision": (
            "KHÔNG XÁC ĐỊNH" if linear is None
            else "ĐẠT" if linear >= THRESHOLD else "CHƯA ĐẠT"
        ),
    })
    # B1 dưới 20 bài không được báo CI của kappa lần đo này.
    if criterion == "B1" and len(pairs) < 20:
        result["bootstrap"]["interval"] = None
    return result


def build_report(args: argparse.Namespace) -> dict:
    a, b, sources = prepare_inputs(
        Path(args.rater_a), Path(args.rater_b), args.phase
    )
    requested = sorted({
        sid for sid in args.exclude.split(",") if not is_blank(sid)
    })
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

    languages = []
    for language in sorted({a[sid]["language"] for sid in ids}):
        group_ids = [sid for sid in ids if a[sid]["language"] == language]
        criteria = {}
        for criterion in CRITERIA:
            pairs = paired_levels(a, b, group_ids, criterion)
            result = describe(pairs)
            overall_pct = main[criterion]["exact_pct"]
            group_pct = result["exact_pct"]
            result.update({
                "linear_kappa": (
                    weighted_kappa(confusion_matrix(pairs))
                    if len(pairs) >= 20 else None
                ),
                "kappa_reason": (
                    "n < 20: không báo kappa"
                    if len(pairs) < 20
                    else "Kỳ vọng bất đồng bằng 0"
                    if weighted_kappa(confusion_matrix(pairs)) is None
                    else None
                ),
                "warning": (
                    overall_pct is not None and group_pct is not None
                    and overall_pct - group_pct > 15
                ),
            })
            criteria[criterion] = result
        languages.append({
            "language": language,
            "n_submissions": len(group_ids),
            "criteria": criteria,
        })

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
    }


def md_value(value) -> str:
    if value is None:
        return "không xác định"
    if isinstance(value, float):
        return repr(value)
    return str(value).replace("|", r"\|").replace("\n", " ")


def md_table(headers: list[str], rows: list[list]) -> str:
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    lines.extend(
        "| " + " | ".join(md_value(value) for value in row) + " |"
        for row in rows
    )
    return "\n".join(lines)


def matrix_table(matrix: list[list], labels: list[str]) -> str:
    return md_table(
        ["rater-a / rater-b", *labels],
        [[label, *row] for label, row in zip(labels, matrix, strict=True)],
    )


def render_markdown(report: dict) -> str:
    parameters = report["parameters"]
    sections = ["# Báo cáo đồng thuận", "## Tham số"]
    sections.append(md_table(
        ["Tham số", "Giá trị"],
        [
            [key, json.dumps(value, ensure_ascii=False)]
            for key, value in parameters.items()
        ],
    ))
    sections.extend([
        "## Chỉ số chính",
        "Quyết định dùng kappa tuyến tính toàn tập ≥ 0,70; "
        "không dùng cận dưới CI. Nhãn cố định: 1, 2, 3, 4.",
        md_table(
            ["Tiêu chí", "n", "Kappa tuyến tính", "CI 95%", "Kết luận", "Lý do"],
            [
                [
                    criterion, result["n"], result["linear_kappa"],
                    result["bootstrap"]["interval"], result["decision"],
                    result["undefined_reason"] or "",
                ]
                for criterion, result in report["main"].items()
            ],
        ),
        "## Chỉ số phụ",
        md_table(
            [
                "Tiêu chí", "Kappa bậc hai", "% trùng", "% lệch ≤ 1",
                "Bootstrap hợp lệ", "Bootstrap bỏ",
            ],
            [
                [
                    criterion, result["quadratic_kappa"],
                    result["exact_pct"], result["within_one_pct"],
                    result["bootstrap"]["valid"],
                    result["bootstrap"]["discarded"],
                ]
                for criterion, result in report["main"].items()
            ],
        ),
        "Bootstrap: 1.000 mẫu có hoàn lại theo bài, giữ cặp người chấm; "
        "CI phân vị 2,5–97,5. Bỏ mẫu có kỳ vọng bất đồng bằng 0. "
        "B1 chỉ dùng bài cả hai cùng cho điểm; dưới 20 bài không báo kappa/CI.",
        "## B1: N/A hay có điểm",
    ])
    applicability = report["b1_applicability"]
    sections.append(
        f"n = {applicability['n']}; "
        f"% trùng = {md_value(applicability['agreement_pct'])}. "
        "Không áp ngưỡng đạt."
    )
    sections.append(matrix_table(
        applicability["matrix"], applicability["labels"]
    ))
    sections.append("## Ma trận toàn tập")
    for criterion, result in report["main"].items():
        sections.extend([
            f"### {criterion}",
            matrix_table(result["matrix"], ["1", "2", "3", "4"]),
        ])

    sections.extend([
        "## Theo ngôn ngữ",
        "Giữ nguyên giá trị language. Số bài dưới đây tính sau loại. "
        "Các kappa theo ngôn ngữ chỉ mô tả, không áp ngưỡng. "
        "Cờ bật khi % trùng thấp hơn toàn tập cùng tiêu chí hơn 15 điểm phần trăm.",
        md_table(
            ["language", "Số bài"],
            [[group["language"], group["n_submissions"]]
             for group in report["languages"]],
        ),
    ])
    for group in report["languages"]:
        sections.append(f"### {md_value(group['language'])}")
        sections.append(md_table(
            [
                "Tiêu chí", "n", "% trùng", "% lệch ≤ 1",
                "Kappa tuyến tính", "Cờ", "Lý do",
            ],
            [
                [
                    criterion, result["n"], result["exact_pct"],
                    result["within_one_pct"], result["linear_kappa"],
                    "CẢNH BÁO" if result["warning"] else "",
                    result["kappa_reason"] or "",
                ]
                for criterion, result in group["criteria"].items()
            ],
        ))
        for criterion, result in group["criteria"].items():
            sections.extend([
                f"#### {criterion}",
                matrix_table(result["matrix"], ["1", "2", "3", "4"]),
            ])
    return "\n\n".join(sections) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    out = Path(args.out)
    try:
        if out.exists() and (not out.is_dir() or any(out.iterdir())):
            raise InputError(f"--out phải chưa tồn tại hoặc là thư mục rỗng: {out}")
        report = build_report(args)
        json_text = json.dumps(
            report, ensure_ascii=False, indent=2, allow_nan=False
        ) + "\n"
        markdown = render_markdown(report)
        out.mkdir(parents=True, exist_ok=True)
        # Exclusive creation also prevents overwriting a concurrently created file.
        for name, content in (
            ("report.json", json_text), ("report.md", markdown)
        ):
            with (out / name).open("x", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
    except (InputError, OSError, ValueError) as exc:
        print(f"VI PHẠM / LỖI:\n{exc}", file=sys.stderr)
        return 1
    print(f"Đã ghi {out / 'report.md'} và {out / 'report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())