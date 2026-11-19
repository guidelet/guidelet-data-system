"""Pydantic boundary schemas and domain helpers for testgen CodeNet export."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.warehouse.judge_export.models import ExportValidationError

CODENET_PREFIX = "codenet-"
CODENET_ID_RE = re.compile(r"^p\d{5}$")
MIN_STATEMENT_CHARS = 80
MAX_STATEMENT_CHARS = 2_000_000
MAX_CODENET_PROBLEMS = 12
INPUT_MARKERS = ("input", "đầu vào", "dữ liệu vào")
OUTPUT_MARKERS = ("output", "đầu ra", "kết quả")
TRIAL_QUOTAS: tuple[tuple[str, int], ...] = (("L1", 2), ("L2", 1), ("L3", 2))
TESTGEN_NOTE = (
    "CodeNet chỉ có ví dụ trong đề, không có test chính thức → 12 đề thuộc diện sinh test theo J5."
)
TESTGEN_CSV_COLUMNS = (
    "problem_id",
    "warehouse_problem_id",
    "course",
    "level_so_bo",
    "time_limit",
    "memory_limit",
    "ac_count",
    "wa_count",
    "submissions_after_j11",
    "trial",
)


def strip_codenet_prefix(warehouse_problem_id: str) -> str:
    """Strip ``codenet-`` prefix and validate ``^p\\d{5}$`` for testgen requests."""
    if not warehouse_problem_id.startswith(CODENET_PREFIX):
        raise ExportValidationError(
            f"Expected CodeNet Problem.id starting with {CODENET_PREFIX!r}, "
            f"got {warehouse_problem_id!r}"
        )
    short_id = warehouse_problem_id.removeprefix(CODENET_PREFIX)
    if CODENET_ID_RE.fullmatch(short_id) is None:
        raise ExportValidationError(
            f"Invalid stripped CodeNet problem_id {short_id!r} from "
            f"{warehouse_problem_id!r} (expected ^p\\d{{5}}$)"
        )
    return short_id


def validate_testgen_statement(problem_id: str, statement: str) -> None:
    """Validate verbatim ``Problem.statement`` against testgen length and I/O checks."""
    normalized = statement.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(normalized) < MIN_STATEMENT_CHARS:
        raise ExportValidationError(
            f"Problem {problem_id}: statement has {len(normalized)} stripped chars "
            f"(< {MIN_STATEMENT_CHARS})"
        )
    if len(normalized) > MAX_STATEMENT_CHARS:
        raise ExportValidationError(
            f"Problem {problem_id}: statement exceeds {MAX_STATEMENT_CHARS} characters"
        )
    lowered = normalized.casefold()
    if not any(marker in lowered for marker in INPUT_MARKERS):
        raise ExportValidationError(
            f"Problem {problem_id}: statement must contain an Input section"
        )
    if not any(marker in lowered for marker in OUTPUT_MARKERS):
        raise ExportValidationError(
            f"Problem {problem_id}: statement must contain an Output section"
        )


class TestgenProblemItem(BaseModel):
    """Single problem entry inside ``CreateBatchRequest.problems``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    problem_id: str = Field(pattern=r"^p\d{5}$")
    statement: str

    @model_validator(mode="after")
    def _check_statement_constraints(self) -> TestgenProblemItem:
        validate_testgen_statement(self.problem_id, self.statement)
        return self


class TestgenBatchPayload(BaseModel):
    """Exact ``POST /v1/batches`` body exported without ``options``."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    problems: list[TestgenProblemItem] = Field(min_length=1, max_length=100)

    @field_validator("problems")
    @classmethod
    def _unique_problem_ids(
        cls, items: list[TestgenProblemItem]
    ) -> list[TestgenProblemItem]:
        seen: set[str] = set()
        for item in items:
            if item.problem_id in seen:
                raise ValueError(f"Duplicate problem_id in batch: {item.problem_id!r}")
            seen.add(item.problem_id)
        return items


@dataclass(frozen=True)
class SelectedProblemMeta:
    """Metadata row read from ``seeds/selected_problems.csv``."""

    problem_id: str
    course: str
    level_so_bo: str


@dataclass(frozen=True)
class CodenetLimits:
    """Raw ``time_limit`` (ms) and ``memory_limit`` (KB) read from ``problem_list.parquet``."""

    problem_id: str
    time_limit: str
    memory_limit: str


@dataclass(frozen=True)
class TestgenExportOptions:
    """Typed CLI/service options for ``export-testgen-codenet``."""

    __test__ = False

    out_dir: Path
    codenet_problem_list: Path
    problem_flags: Path | None = None
    openr1_raw: Path | None = None
    selected_problems: Path = (
        Path(__file__).resolve().parents[3] / "seeds" / "selected_problems.csv"
    )
    batch_size: int = 1000
    git_sha: str | None = None
