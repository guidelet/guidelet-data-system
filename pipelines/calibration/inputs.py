from __future__ import annotations

import csv
import hashlib
import io
from pathlib import Path

from pipelines.calibration.schemas import (
    COLUMNS,
    CRITERIA,
    LEVELS,
    NA_REASON,
)


class InputError(ValueError):
    """One or more input violations."""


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
                f"{label}: hai dòng cùng sửa {target}: {successors[target]}, {rid}"
            )
        else:
            successors[target] = rid

    completed = set()
    for start in records:
        current = start
        visited = set()
        while current in successors and current not in completed:
            if current in visited:
                errors.append(f"{label}: chuỗi vòng correctionOf: {sorted(visited)}")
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
            if row[f"{criterion}_level"] in {"1", "2"} and is_blank(
                row[f"{criterion}_evidence"]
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
