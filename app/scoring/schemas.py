"""Typed view data passed from scoring services to templates."""

from dataclasses import dataclass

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
