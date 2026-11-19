"""Read-only metadata loaders for CodeNet problem limits and selected course levels."""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb

from app.warehouse.judge_export.flag_sources import file_sha256
from app.warehouse.judge_export.models import (
    ExportConfigError,
    ExportValidationError,
    FlagFileDigest,
)
from app.warehouse.judge_export.testgen_models import (
    CodenetLimits,
    SelectedProblemMeta,
)

REQUIRED_SELECTED_COLUMNS = ("problem_id", "course", "level_so_bo")
REQUIRED_LIMIT_COLUMNS = ("id", "time_limit", "memory_limit")


def load_selected_problems(
    path: Path,
) -> tuple[dict[str, SelectedProblemMeta], FlagFileDigest]:
    """Read ``seeds/selected_problems.csv`` and compute its SHA-256 checksum."""
    if not path.is_file():
        raise ExportConfigError(f"Missing selected_problems CSV: {path}")
    result: dict[str, SelectedProblemMeta] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not set(REQUIRED_SELECTED_COLUMNS).issubset(
            reader.fieldnames
        ):
            raise ExportValidationError(
                f"{path}: required columns are {', '.join(REQUIRED_SELECTED_COLUMNS)}"
            )
        for line_number, row in enumerate(reader, start=2):
            pid = (row.get("problem_id") or "").strip()
            course = (row.get("course") or "").strip()
            level = (row.get("level_so_bo") or "").strip()
            if not pid or not course or not level:
                raise ExportValidationError(
                    f"{path}:{line_number}: problem_id, course, and level_so_bo are required"
                )
            if pid in result:
                raise ExportValidationError(
                    f"{path}:{line_number}: duplicate problem_id {pid!r}"
                )
            result[pid] = SelectedProblemMeta(
                problem_id=pid,
                course=course,
                level_so_bo=level,
            )
    if not result:
        raise ExportValidationError(f"{path}: selected_problems CSV is empty")
    return result, FlagFileDigest(path=str(path), sha256=file_sha256(path))


def _stringify_limit(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def load_codenet_problem_list(
    path: Path,
) -> tuple[dict[str, CodenetLimits], FlagFileDigest]:
    """Read ``time_limit`` and ``memory_limit`` from ``problem_list.parquet`` read-only."""
    if not path.is_file():
        raise ExportConfigError(f"Missing CodeNet problem_list Parquet: {path}")
    digest = FlagFileDigest(path=str(path), sha256=file_sha256(path))
    limits: dict[str, CodenetLimits] = {}
    with duckdb.connect(
        ":memory:", config={"threads": 1, "memory_limit": "512MB"}
    ) as connection:
        relation = connection.read_parquet(str(path), hive_partitioning=False)
        missing = set(REQUIRED_LIMIT_COLUMNS) - set(relation.columns)
        if missing:
            raise ExportValidationError(
                f"{path}: missing required columns {sorted(missing)}"
            )
        cursor = relation.project("id, time_limit, memory_limit").execute()
        while batch := cursor.fetchmany(2000):
            for raw_id, raw_time, raw_memory in batch:
                pid = _stringify_limit(raw_id)
                if not pid:
                    raise ExportValidationError(f"{path}: row has empty id")
                if pid in limits:
                    raise ExportValidationError(
                        f"{path}: duplicate problem id {pid!r}"
                    )
                limits[pid] = CodenetLimits(
                    problem_id=pid,
                    time_limit=_stringify_limit(raw_time),
                    memory_limit=_stringify_limit(raw_memory),
                )
    return limits, digest
