"""Boundary schemas, domain entities and exceptions for judge bundle export."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator

BUNDLE_VERSION = "judge-bundle-v1"
CAL_C_V1_EVAL_SET_ID = "CAL-C-v1"
CAL_C_V1_EXPECTED_ROWS = 40
MAX_NON_EMPTY_LINES = 400
ALLOWED_SOURCES = frozenset({"CODENET", "CODEFORCES"})
ALLOWED_BULK_LANGUAGES = frozenset({"CPP", "JAVA", "PYTHON"})
ALLOWED_MEASURE_LANGUAGES = frozenset({"C", "CPP", "JAVA", "PYTHON"})


class ExportError(ValueError):
    """Base error for judge bundle export failures."""


class ExportConfigError(ExportError):
    """Invalid CLI options, output path, or provenance configuration."""


class FlagSourceError(ExportError):
    """Missing, invalid, incomplete, or conflicting problem flag source."""


class ExportValidationError(ExportError):
    """Dataset or bundle contract validation failure."""


class TemplateCandidateItem(BaseModel):
    """One template candidate line range produced from the exported code."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    start: int = Field(ge=1)
    end: int = Field(ge=1)
    reason: str = Field(min_length=1)

    @field_validator("end")
    @classmethod
    def _validate_range(cls, value: int, info: ValidationInfo) -> int:
        start = info.data.get("start")
        if start is not None and value < start:
            raise ValueError(f"end ({value}) must be >= start ({start})")
        return value


class JudgeBundleItem(BaseModel):
    """Validated JSONL row schema for judge-bundle-v1."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle_version: Literal["judge-bundle-v1"] = BUNDLE_VERSION
    source: Literal["CODENET", "CODEFORCES"]
    source_submission_id: str = Field(min_length=1)
    problem_id: str = Field(min_length=1)
    language: Literal["C", "CPP", "JAVA", "PYTHON"]
    code: str
    code_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    statement: str
    template_candidates: list[TemplateCandidateItem]
    eval_sets: list[str]


class RejectedRow(BaseModel):
    """Audit record written to `<out>.rejected.jsonl` on first rejection step."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    source: str
    source_submission_id: str
    problem_id: str
    step: str
    reason: str
    kept_natural_key: tuple[str, str] | None = None


class ProblemFlags(BaseModel):
    """Resolved boolean problem exclusion flags required by J11 step 2."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    problem_id: str = Field(min_length=1)
    source_platform: str = Field(min_length=1)
    source_problem_id: str = Field(min_length=1)
    interactive: bool
    file_io: bool
    generated_checker: bool
    flag_source: str = Field(min_length=1)


class FlagFileDigest(BaseModel):
    """File path and SHA-256 checksum recorded in the export manifest."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FlagCoverageReport(BaseModel):
    """Summary of raw/explicit flag inputs and per-flag coverage across scope."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    openr1_raw_dir: str | None = None
    openr1_files: list[FlagFileDigest] = Field(default_factory=list)
    problem_flags_file: FlagFileDigest | None = None
    problems_in_scope: int = 0
    by_flag: dict[str, dict[str, int]] = Field(default_factory=dict)
    by_source: dict[str, dict[str, int]] = Field(default_factory=dict)


@dataclass(frozen=True)
class ProblemKey:
    """Problem identity pair used to join external flag metadata."""

    problem_id: str
    source_platform: str
    source_id: str


@dataclass(frozen=True)
class SubmissionRecord:
    """One streamed submission row joined with problem metadata and set roles."""

    submission_id: str
    source: str
    source_submission_id: str
    problem_id: str
    problem_source_platform: str
    problem_source_id: str
    language: str
    code: str
    statement: str
    has_doubled_lf_journal: bool
    eval_sets: tuple[str, ...]
    eval_set_roles: tuple[str, ...]
    source_status_norm: str | None = None


@dataclass
class WorkingSubmission:
    """Mutable pipeline carrier holding transformed code and hash."""

    record: SubmissionRecord
    code: str
    code_hash: str
    repaired_doubled_lf: bool = False


@dataclass(frozen=True)
class FilterDecision:
    """Decision returned by a single FilterStep."""

    keep: bool
    reason: str | None = None
    kept_natural_key: tuple[str, str] | None = None


@dataclass(frozen=True)
class ExportOptions:
    """Typed CLI/service options for judge bundle export."""

    mode: Literal["measure", "bulk"]
    out: Path
    eval_set: str | None = None
    limit: int | None = None
    batch_size: int = 1000
    git_sha: str | None = None
    openr1_raw: Path | None = None
    problem_flags: Path | None = None
