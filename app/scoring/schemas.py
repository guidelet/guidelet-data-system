"""Typed view data passed from scoring services to templates."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.eval import EvalSet
    from app.models.warehouse import Problem, Submission


@dataclass(frozen=True)
class SetSummary:
    eval_set: EvalSet
    count: int
    completed: int
    submitted: bool
    archived: bool = False


@dataclass(frozen=True)
class SubmissionSummary:
    number: int
    submission: Submission
    completed: bool
    submitted: bool
    round: int | None = None


@dataclass(frozen=True)
class ScoreSubject:
    submission: Submission
    problem: Problem


@dataclass(frozen=True)
class RubricContext:
    current_config_id: str
    record_config_id: str

    @property
    def is_legacy(self) -> bool:
        return self.record_config_id != self.current_config_id


@dataclass(frozen=True)
class ScoringNavigation:
    position: int
    total: int
    completed: int
    previous_id: str | None
    next_id: str | None
    next_unscored_id: str | None


@dataclass(frozen=True)
class IndentationFinding:
    line: int
    kind: str
    message: str


@dataclass(frozen=True)
class IndentationHints:
    by_line: dict[int, str]

    @property
    def count(self) -> int:
        return sum(line > 0 for line in self.by_line)


@dataclass(frozen=True)
class AuditLine:
    line: int
    text: str


@dataclass(frozen=True)
class AuditedSubmission:
    submission_id: str
    language: str
    finding_count: int
    affected_lines: int
    findings: tuple[IndentationFinding, ...]
    examples: tuple[AuditLine, ...]


@dataclass(frozen=True)
class EncodingCheck:
    submission_id: str
    found: bool
    language: str | None
    comment_scan_supported: bool
    question_mark_runs: int | None
    replacement_chars: int | None
    examples: tuple[AuditLine, ...]


@dataclass(frozen=True)
class IndentationAudit:
    eval_set_id: str
    total_submissions: int
    affected_submissions: int
    by_language: dict[str, dict[str, int]]
    by_kind: dict[str, int]
    structure_diagnostics: int
    submissions: tuple[AuditedSubmission, ...]
    top10: tuple[AuditedSubmission, ...]
    encoding_checks: tuple[EncodingCheck, ...]
