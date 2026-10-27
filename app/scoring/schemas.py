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


@dataclass(frozen=True)
class SubmissionSummary:
    number: int
    submission: Submission
    completed: bool
    submitted: bool


@dataclass(frozen=True)
class ScoreSubject:
    submission: Submission
    problem: Problem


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
