"""Validate authoritative inputs for CodeNet warehouse ingestion."""

import csv
import re
from pathlib import Path

from app.models.types import Verdict

COMPILED_VERDICTS = frozenset({
    Verdict.AC,
    Verdict.WA,
    Verdict.RTE,
    Verdict.OLE,
    Verdict.TLE,
    Verdict.MLE,
})


class WarehouseInputError(ValueError):
    """An ingest input cannot be used without changing its contents."""


def validate_git_sha(value: str | None) -> str:
    """Require the full image commit SHA before any ingest writes."""
    if value is None or re.fullmatch(r"[0-9a-fA-F]{40}", value) is None:
        raise WarehouseInputError(
            "INGEST_GIT_SHA must contain exactly 40 hexadecimal characters"
        )
    return value


def read_problem_ids(path: Path) -> list[str]:
    """Read any problem selection CSV using its problem_id column."""
    problems = []
    seen = set()

    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames is None or "problem_id" not in reader.fieldnames:
            raise WarehouseInputError(
                f"{path}: missing problem_id column"
            )

        errors = []
        for line_number, row in enumerate(reader, start=2):
            problem_id = row.get("problem_id")
            if not problem_id or not problem_id.strip():
                errors.append(f"line {line_number}: empty problem_id")
            elif problem_id != problem_id.strip():
                errors.append(
                    f"line {line_number}: whitespace in problem_id "
                    f"{problem_id!r}"
                )
            elif problem_id in seen:
                errors.append(
                    f"line {line_number}: duplicate problem_id "
                    f"{problem_id!r}"
                )
            else:
                seen.add(problem_id)
                problems.append(problem_id)

    if errors:
        raise WarehouseInputError(f"{path}:\n" + "\n".join(errors))
    if not problems:
        raise WarehouseInputError(f"{path}: no problems selected")
    return problems


def read_status_map(path: Path, source: str = "CODENET") -> dict[str, Verdict]:
    """Read one source's mappings; preserve raw status strings exactly."""
    mappings = {}
    errors = []

    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        required = {"source", "status_raw", "verdict"}
        if reader.fieldnames is None or not required.issubset(
            reader.fieldnames
        ):
            raise WarehouseInputError(
                f"{path}: required columns are source,status_raw,verdict"
            )

        for line_number, row in enumerate(reader, start=2):
            if row.get("source") != source:
                continue

            raw_status = row.get("status_raw")
            if not raw_status or not raw_status.strip():
                errors.append(f"line {line_number}: empty status_raw")
                continue
            if raw_status in mappings:
                errors.append(
                    f"line {line_number}: duplicate {source} status "
                    f"{raw_status!r}"
                )
                continue

            try:
                verdict = Verdict(row.get("verdict"))
            except ValueError:
                errors.append(
                    f"line {line_number}: invalid verdict "
                    f"{row.get('verdict')!r}"
                )
                continue

            mappings[raw_status] = verdict

    if errors:
        raise WarehouseInputError(f"{path}:\n" + "\n".join(errors))
    if not mappings:
        raise WarehouseInputError(f"{path}: no {source} status mappings")
    return mappings


def source_compiles(verdict: Verdict) -> bool | None:
    """Infer compilation only from the approved source verdict groups."""
    if verdict == Verdict.CE:
        return False
    if verdict in COMPILED_VERDICTS:
        return True
    return None
