"""Ports separating export orchestration from DB and external flag readers."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Protocol

from app.warehouse.judge_export.models import (
    FilterDecision,
    FlagCoverageReport,
    ProblemFlags,
    ProblemKey,
    SubmissionRecord,
    WorkingSubmission,
)


class FilterStep(Protocol):
    """Single named step in the sequential export filter pipeline."""

    name: str

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Return keep/reject decision and optional mutation on `item`."""


class ProblemFlagProvider(Protocol):
    """Port that resolves step-2 exclusion flags for all problems in scope."""

    def resolve(
        self, problems: Sequence[ProblemKey]
    ) -> tuple[dict[str, ProblemFlags], FlagCoverageReport]:
        """Resolve flags for every problem or raise FlagSourceError if incomplete."""


class ExportRepository(Protocol):
    """Read-only database port streaming submissions in stable natural-key order."""

    def read_only(self) -> None:
        """Enforce a server-side READ ONLY transaction when backed by SQL."""

    def eval_set_exists(self, eval_set_id: str) -> bool:
        """Return whether `eval_set_id` exists in `eval_set`."""

    def list_problems_in_scope(
        self, mode: str, eval_set_id: str | None
    ) -> list[ProblemKey]:
        """Return distinct problems referenced by submissions in export scope."""

    def iter_submission_batches(
        self, mode: str, eval_set_id: str | None, batch_size: int
    ) -> Iterator[list[SubmissionRecord]]:
        """Yield batches ordered strictly by `(source, source_submission_id)`."""
