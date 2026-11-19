"""Finetune-specific filter steps and learner-aware reference selection."""

from bisect import insort
from dataclasses import dataclass, field
from itertools import islice
from typing import TypedDict

from app.warehouse.judge_export.models import FilterDecision, WorkingSubmission
from app.warehouse.judge_export.references_selection import (
    RankedReference,
    retain_reference,
)
from app.warehouse.judge_export.testgen_models import INPUT_MARKERS, OUTPUT_MARKERS

WRONG_VERDICTS = frozenset({"WA", "TLE", "RTE"})


class FailingTest(TypedDict):
    """Stored input and expected output of the earliest non-AC test case."""

    input: str
    expected_output: str | None


class FinetuneReference(TypedDict):
    """An accepted reference attached to a wrong submission."""

    source: str
    source_submission_id: str
    language: str
    code: str


@dataclass(order=True)
class LearnerReference:
    """A PR #52 ranked row with its Warehouse learner identity."""

    reference: RankedReference
    learner_id: str = field(compare=False)


class ReferencePool:
    """Keep only candidates needed for a top-N query excluding one learner."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.candidates: dict[str, list[LearnerReference]] = {}

    def add(
        self, item: WorkingSubmission, learner_id: str, score: float | None
    ) -> None:
        """Rank using PR #52 and retain top N overall and for each relevant exclusion."""
        problem_id = item.record.problem_id
        best = self.candidates.setdefault(problem_id, [])
        entry: list[RankedReference] = []
        retain_reference(entry, item, problem_id, score, limit=1)
        insort(best, LearnerReference(entry[0], learner_id))

        # Excluding any learner outside the overall top N leaves that list intact.
        top = best[: self.limit]
        required = {candidate.reference.rank for candidate in top}
        for learner in {candidate.learner_id for candidate in top}:
            required.update(
                candidate.reference.rank
                for candidate in islice(
                    (
                        candidate
                        for candidate in best
                        if candidate.learner_id != learner
                    ),
                    self.limit,
                )
            )
        self.candidates[problem_id] = [
            candidate for candidate in best if candidate.reference.rank in required
        ]

    def for_learner(self, problem_id: str, learner_id: str) -> list[FinetuneReference]:
        """Return up to N accepted references from other learners in rank order."""
        eligible = (
            candidate.reference.row
            for candidate in self.candidates.get(problem_id, ())
            if candidate.learner_id != learner_id
        )
        return [
            FinetuneReference(
                source=row["source"],
                source_submission_id=row["source_submission_id"],
                language=row["language"],
                code=row["code"],
            )
            for row in islice(eligible, self.limit)
        ]


class WrongVerdictFilter:
    """Retain normalized WA, TLE and RTE source verdicts."""

    name = "wrong_verdict"

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Evaluate the normalized source verdict."""
        if item.record.source_status_norm in WRONG_VERDICTS:
            return FilterDecision(keep=True)
        return FilterDecision(keep=False, reason="source_verdict_not_wrong")


class StatementCompletenessFilter:
    """Require the same case-insensitive Input and Output markers as PR #51."""

    name = "statement_completeness"

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Check the Input and Output markers independently of length."""
        statement = item.record.statement.casefold()
        if not any(marker in statement for marker in INPUT_MARKERS):
            return FilterDecision(keep=False, reason="missing_input")
        if not any(marker in statement for marker in OUTPUT_MARKERS):
            return FilterDecision(keep=False, reason="missing_output")
        return FilterDecision(keep=True)


class StatementLengthFilter:
    """Cap the character count of the verbatim statement."""

    name = "statement_length"

    def __init__(self, limit: int) -> None:
        self.limit = limit

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Reject overlong statements."""
        if len(item.record.statement) <= self.limit:
            return FilterDecision(keep=True)
        return FilterDecision(keep=False, reason="statement_too_long")


@dataclass
class FinetuneSubmission(WorkingSubmission):
    """Pipeline item carrying the learner and attached accepted references."""

    learner_id: str = ""
    references: list[FinetuneReference] = field(default_factory=list)


class HasReferenceFilter:
    """Require a surviving PR #52 accepted reference from a different learner."""

    name = "has_reference"

    def __init__(self, pool: ReferencePool) -> None:
        self.pool = pool

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Attach eligible references and reject the item when there are none."""
        if not isinstance(item, FinetuneSubmission):
            raise TypeError("HasReferenceFilter requires a FinetuneSubmission")
        item.references = self.pool.for_learner(item.record.problem_id, item.learner_id)
        if item.references:
            return FilterDecision(keep=True)
        return FilterDecision(keep=False, reason="no_eligible_reference")
