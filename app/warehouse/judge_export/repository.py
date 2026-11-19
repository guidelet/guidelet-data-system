"""Parameterized, batched SQLAlchemy repository for read-only judge bundle export."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator

from sqlalchemy import Select, Text, and_, cast, or_, select, text
from sqlalchemy.orm import Session

from app.models.eval import EvalSet, EvalSetMember
from app.models.normalization import NormalizationJournal
from app.models.warehouse import Problem, Submission
from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.judge_export.models import ProblemKey, SubmissionRecord


def build_batch_query(
    mode: str,
    eval_set_id: str | None,
    batch_size: int,
    cursor: tuple[str, str] | None = None,
) -> Select:
    """Build keyset-paginated query ordered by `(source, sourceSubmissionId)` with C collation."""
    source_col = cast(Submission.source, Text).collate("C")
    sub_id_col = Submission.sourceSubmissionId.collate("C")
    statement = (
        select(
            Submission.id,
            Submission.source,
            Submission.sourceSubmissionId,
            Submission.problemId,
            Submission.originalLanguage,
            Submission.sourceStatusNorm,
            Submission.code,
            Problem.statement,
            Problem.sourcePlatform,
            Problem.sourceId,
            NormalizationJournal.submissionId.is_not(None).label(
                "has_doubled_lf_journal"
            ),
        )
        .join(Problem, Problem.id == Submission.problemId)
        .outerjoin(
            NormalizationJournal,
            (NormalizationJournal.submissionId == Submission.id)
            & (NormalizationJournal.rule == DOUBLED_LF_RULE),
        )
    )
    if mode == "measure":
        statement = statement.join(
            EvalSetMember, EvalSetMember.submissionId == Submission.id
        ).where(EvalSetMember.evalSetId == eval_set_id)
    if cursor is not None:
        statement = statement.where(
            or_(
                source_col > cursor[0],
                and_(source_col == cursor[0], sub_id_col > cursor[1]),
            )
        )
    return statement.order_by(source_col, sub_id_col).limit(batch_size)


class SqlAlchemyExportRepository:
    """Read-only repository backed by a caller-owned SQLAlchemy Session."""

    def __init__(self, session: Session, *, enforce_read_only: bool = True) -> None:
        self.session = session
        self._enforce_read_only = enforce_read_only

    def read_only(self) -> None:
        """Enforce PostgreSQL READ ONLY transaction when `enforce_read_only` is enabled."""
        if not self._enforce_read_only:
            return
        self.session.execute(text("SET TRANSACTION READ ONLY"))
        if self.session.scalar(text("SHOW transaction_read_only")) != "on":
            raise RuntimeError("Failed to enable PostgreSQL READ ONLY transaction")

    def eval_set_exists(self, eval_set_id: str) -> bool:
        """Return True iff `eval_set_id` exists in `eval_set`."""
        return (
            self.session.scalar(
                select(EvalSet.id).where(EvalSet.id == eval_set_id)
            )
            is not None
        )

    def list_problems_in_scope(
        self, mode: str, eval_set_id: str | None
    ) -> list[ProblemKey]:
        """Return distinct problems referenced by submissions in scope without reading code."""
        statement = (
            select(Problem.id, Problem.sourcePlatform, Problem.sourceId)
            .distinct()
            .join(Submission, Submission.problemId == Problem.id)
        )
        if mode == "measure":
            statement = statement.join(
                EvalSetMember, EvalSetMember.submissionId == Submission.id
            ).where(EvalSetMember.evalSetId == eval_set_id)
        rows = self.session.execute(statement.order_by(Problem.id)).all()
        return [
            ProblemKey(
                problem_id=row.id,
                source_platform=row.sourcePlatform.value,
                source_id=row.sourceId,
            )
            for row in rows
        ]

    def iter_submission_batches(
        self, mode: str, eval_set_id: str | None, batch_size: int
    ) -> Iterator[list[SubmissionRecord]]:
        """Stream submissions in bounded batches ordered by `(source, source_submission_id)`."""
        cursor: tuple[str, str] | None = None
        while True:
            statement = build_batch_query(mode, eval_set_id, batch_size, cursor)
            rows = self.session.execute(statement).all()
            if not rows:
                break
            batch_ids = [row.id for row in rows]
            memberships = self._fetch_memberships(batch_ids)
            batch = [
                SubmissionRecord(
                    submission_id=row.id,
                    source=row.source.value,
                    source_submission_id=row.sourceSubmissionId,
                    problem_id=row.problemId,
                    problem_source_platform=row.sourcePlatform.value,
                    problem_source_id=row.sourceId,
                    language=row.originalLanguage.value,
                    code=row.code,
                    statement=row.statement or "",
                    has_doubled_lf_journal=bool(row.has_doubled_lf_journal),
                    eval_sets=tuple(
                        item[0] for item in memberships.get(row.id, ())
                    ),
                    eval_set_roles=tuple(
                        item[1] for item in memberships.get(row.id, ())
                    ),
                    source_status_norm=(
                        row.sourceStatusNorm.value
                        if row.sourceStatusNorm is not None
                        else None
                    ),
                )
                for row in rows
            ]
            yield batch
            if len(rows) < batch_size:
                break
            last = batch[-1]
            cursor = (last.source, last.source_submission_id)

    def _fetch_memberships(
        self, submission_ids: list[str]
    ) -> dict[str, list[tuple[str, str]]]:
        if not submission_ids:
            return {}
        memberships: dict[str, list[tuple[str, str]]] = defaultdict(list)
        rows = self.session.execute(
            select(EvalSet.id, EvalSetMember.submissionId, EvalSet.role)
            .join(EvalSet, EvalSet.id == EvalSetMember.evalSetId)
            .where(EvalSetMember.submissionId.in_(submission_ids))
            .order_by(EvalSetMember.submissionId, EvalSet.id)
        ).all()
        for eval_set_id, submission_id, role in rows:
            memberships[submission_id].append((eval_set_id, role.value))
        return memberships
