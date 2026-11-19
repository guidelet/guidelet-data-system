"""Select and rank accepted Warehouse solutions for retrieval."""

from bisect import insort
from dataclasses import dataclass, field
from typing import TypedDict

from app.warehouse.judge_export.filters import (
    CodeHashDedupFilter,
    DoubledLfFilter,
    FilterPipeline,
    LanguageFilter,
    NonEmptyLineLimitFilter,
)
from app.warehouse.judge_export.models import (
    ExportValidationError,
    FilterDecision,
    ProblemKey,
    WorkingSubmission,
)
from app.warehouse.judge_export.ports import FilterStep

RANKING = (
    "Submissions with a non-null comparable HUMAN weightedTotal first, by mean "
    "weightedTotal descending; ties and unscored submissions by (source, source_submission_id)."
)
WAREHOUSE_SOURCES = frozenset({"CODENET", "CODEFORCES"})


class ReferenceRow(TypedDict):
    """Exactly the six fields in references-v1."""

    problem_id: str
    source: str
    source_submission_id: str
    language: str
    code: str
    quality_tier: None


class AcceptedOnlyFilter:
    """Keep only submissions bearing a normalized source verdict of AC."""

    name = "accepted_only"

    def evaluate(self, item: WorkingSubmission) -> FilterDecision:
        """Return the acceptance decision for an unmodified pipeline item."""
        if item.record.source_status_norm == "AC":
            return FilterDecision(keep=True)
        return FilterDecision(keep=False, reason="source_verdict_not_ac")


def reference_pipeline() -> FilterPipeline:
    """Build the retrieval filters.

    J11.2 targets judging compatibility, which retrieval does not require.
    J11.6 protects judge evaluation submissions. Retrieval instead excludes
    eval-hint-v1 by problem and deliberately allows eval-codegen-v1 references.
    """
    steps: tuple[FilterStep, ...] = (
        AcceptedOnlyFilter(),
        DoubledLfFilter(),
        LanguageFilter(),
        NonEmptyLineLimitFilter(),
        CodeHashDedupFilter(),
    )
    return FilterPipeline(steps)


@dataclass
class ReferenceScope:
    """Resolved output IDs and audit lists for both snapshots."""

    output_ids: dict[str, str]
    codegen: dict[str, str]
    unmatched_codegen: list[str]
    unmatched_hint: list[str]
    excluded: dict[str, str]


def resolve_scope(
    problems: list[ProblemKey], codegen: list[str], hint: list[str]
) -> ReferenceScope:
    """Resolve snapshot IDs exactly and exclude hint problems before filtering."""
    identities = {problem.problem_id: problem.problem_id for problem in problems}
    requested_ids = set(codegen) | set(hint)
    for problem in problems:
        if (
            problem.source_platform in WAREHOUSE_SOURCES
            and problem.source_id in requested_ids
        ):
            existing = identities.setdefault(problem.source_id, problem.problem_id)
            if existing != problem.problem_id:
                raise ExportValidationError(
                    f"Ambiguous problem identifier: {problem.source_id!r}"
                )

    def match(ids: list[str]) -> tuple[dict[str, str], list[str]]:
        found: dict[str, str] = {}
        missing = []
        for external_id in ids:
            problem_id = identities.get(external_id)
            if problem_id is None:
                missing.append(external_id)
            elif problem_id in found:
                raise ExportValidationError(
                    f"Multiple IDs resolve to problem {problem_id!r}"
                )
            else:
                found[problem_id] = external_id
        return found, sorted(missing)

    codegen_matches, unmatched_codegen = match(codegen)
    excluded, unmatched_hint = match(hint)
    output_ids = {
        p.problem_id: p.problem_id
        for p in problems
        if p.source_platform in WAREHOUSE_SOURCES
    }
    output_ids.update(codegen_matches)
    for problem_id in excluded:
        output_ids.pop(problem_id, None)
    return ReferenceScope(
        output_ids, codegen_matches, unmatched_codegen, unmatched_hint, excluded
    )


@dataclass(order=True)
class RankedReference:
    """Sort by score presence, descending score, then natural submission key."""

    rank: tuple[bool, float, str, str]
    row: ReferenceRow = field(compare=False)


def retain_reference(
    best: list[RankedReference],
    item: WorkingSubmission,
    problem_id: str,
    score: float | None,
    limit: int,
) -> None:
    """Insert a candidate and retain at most the first limit rows."""
    record = item.record
    rank = (
        score is None,
        -score if score is not None else 0.0,
        record.source,
        record.source_submission_id,
    )
    if len(best) == limit and rank >= best[-1].rank:
        return
    row = ReferenceRow(
        problem_id=problem_id,
        source=record.source,
        source_submission_id=record.source_submission_id,
        language=record.language,
        code=item.code,
        quality_tier=None,
    )
    insort(best, RankedReference(rank, row))
    if len(best) > limit:
        best.pop()
