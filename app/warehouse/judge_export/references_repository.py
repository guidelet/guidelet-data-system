"""Warehouse reads for references-v1, in stable natural-key order."""

from collections.abc import Iterator

from sqlalchemy import Text, any_, bindparam, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY

from app.models.label import QualityScore
from app.models.types import ScorerType
from app.models.warehouse import Problem
from app.warehouse.judge_export.models import ProblemKey, SubmissionRecord
from app.warehouse.judge_export.repository import (
    SqlAlchemyExportRepository,
    build_batch_query,
)


class ReferencesRepository(SqlAlchemyExportRepository):
    """Read problem identities, submission batches and human score averages."""

    def read_only(self) -> None:
        """Use one consistent snapshot for scope, submissions and scores."""
        if self._enforce_read_only:
            self.session.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            )
        super().read_only()

    def list_problems(self) -> list[ProblemKey]:
        """Include problems without any submissions for coverage reporting."""
        rows = self.session.execute(
            select(Problem.id, Problem.sourcePlatform, Problem.sourceId)
        )
        return [
            ProblemKey(row.id, row.sourcePlatform.value, row.sourceId) for row in rows
        ]

    def reference_batches(
        self, problem_ids: list[str], batch_size: int
    ) -> Iterator[list[SubmissionRecord]]:
        """Stream in-scope rows using the same keyset and journal join as judge export."""
        scope = Problem.id == any_(
            bindparam("reference_problem_ids", problem_ids, type_=ARRAY(Text))
        )
        cursor = None
        while True:
            query = build_batch_query("bulk", None, batch_size, cursor).where(scope)
            rows = self.session.execute(query).all()
            if not rows:
                return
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
                    statement="",
                    has_doubled_lf_journal=row.has_doubled_lf_journal,
                    eval_sets=(),
                    eval_set_roles=(),
                    source_status_norm=row.sourceStatusNorm.value
                    if row.sourceStatusNorm
                    else None,
                )
                for row in rows
            ]
            yield batch
            if len(batch) < batch_size:
                return
            cursor = (batch[-1].source, batch[-1].source_submission_id)

    def human_scores(self, ids: list[str]) -> dict[str, float]:
        """Return the average non-null comparable HUMAN score per submission."""
        if not ids:
            return {}
        query = (
            select(QualityScore.submissionId, func.avg(QualityScore.weightedTotal))
            .where(
                QualityScore.submissionId.in_(ids),
                QualityScore.scorerType == ScorerType.HUMAN,
                QualityScore.comparable.is_(True),
                QualityScore.weightedTotal.is_not(None),
            )
            .group_by(QualityScore.submissionId)
        )
        return {
            submission_id: score for submission_id, score in self.session.execute(query)
        }
