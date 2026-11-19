"""Batched Warehouse reads for finetune-v1."""

from collections.abc import Iterator

from sqlalchemy import Text, any_, bindparam, func, select
from sqlalchemy.dialects.postgresql import ARRAY

from app.models.types import Verdict
from app.models.warehouse import Problem, Submission
from app.models.warehouse import TestCase as WarehouseTestCase
from app.models.warehouse import TestResult as WarehouseTestResult
from app.warehouse.judge_export.finetune_selection import WRONG_VERDICTS, FailingTest
from app.warehouse.judge_export.models import ProblemKey, SubmissionRecord
from app.warehouse.judge_export.references_repository import ReferencesRepository
from app.warehouse.judge_export.repository import build_batch_query


class FinetuneRepository(ReferencesRepository):
    """Extend the references read adapter with memberships and failing tests."""

    def list_problems_in_scope(
        self, mode: str, eval_set_id: str | None
    ) -> list[ProblemKey]:
        """For bulk flag resolution, list only in-scope problems with wrong submissions."""
        problems = super().list_problems_in_scope(mode, eval_set_id)
        return [
            problem
            for problem in problems
            if problem.problem_id in self.flag_problem_ids
        ]

    def configure_scope(self, problems: list[str]) -> None:
        """Resolve problems that can reach the J11 problem flags step."""
        self.problem_ids = problems
        rows = self.session.scalars(
            select(Submission.problemId)
            .distinct()
            .where(
                Submission.problemId
                == any_(bindparam("finetune_problem_ids", problems, type_=ARRAY(Text))),
                Submission.sourceStatusNorm.in_(sorted(WRONG_VERDICTS)),
            )
        )
        self.flag_problem_ids = set(rows)

    def finetune_batches(
        self, batch_size: int
    ) -> Iterator[list[tuple[SubmissionRecord, str]]]:
        """Read all submissions in scope for verdict metrics, with evaluation roles."""
        scope = Problem.id == any_(
            bindparam("finetune_problem_ids", self.problem_ids, type_=ARRAY(Text))
        )
        cursor = None
        while True:
            query = build_batch_query("bulk", None, batch_size, cursor)
            rows = self.session.execute(
                query.add_columns(Submission.learnerId).where(scope)
            ).all()
            if not rows:
                return
            memberships = self._fetch_memberships(
                [
                    row.id
                    for row in rows
                    if row.sourceStatusNorm
                    and row.sourceStatusNorm.value in WRONG_VERDICTS
                ]
            )
            batch = []
            for row in rows:
                sets = memberships.get(row.id, ())
                record = SubmissionRecord(
                    submission_id=row.id,
                    source=row.source.value,
                    source_submission_id=row.sourceSubmissionId,
                    problem_id=row.problemId,
                    problem_source_platform=row.sourcePlatform.value,
                    problem_source_id=row.sourceId,
                    language=row.originalLanguage.value,
                    code=row.code,
                    statement=row.statement or "",
                    has_doubled_lf_journal=row.has_doubled_lf_journal,
                    eval_sets=tuple(set_id for set_id, _ in sets),
                    eval_set_roles=tuple(role for _, role in sets),
                    source_status_norm=row.sourceStatusNorm.value
                    if row.sourceStatusNorm
                    else None,
                )
                batch.append((record, row.learnerId))
            yield batch
            if len(rows) < batch_size:
                return
            last, _ = batch[-1]
            cursor = (last.source, last.source_submission_id)

    def learners(self, ids: list[str]) -> dict[str, str]:
        """Read learner IDs for one accepted batch."""
        return {
            sub_id: learner
            for sub_id, learner in self.session.execute(
                select(Submission.id, Submission.learnerId).where(
                    Submission.id.in_(ids)
                )
            )
        }

    def failing_tests(self, ids: list[str]) -> dict[str, FailingTest]:
        """Read the first non-AC test case per submission in one PostgreSQL query."""
        result, case = WarehouseTestResult, WarehouseTestCase
        first_failures = (
            select(
                result.submissionId,
                result.problemId,
                func.min(result.testCaseId.collate("C")).label("test_case_id"),
            )
            .where(result.submissionId.in_(ids), result.verdict != Verdict.AC)
            .group_by(result.submissionId, result.problemId)
            .subquery()
        )
        query = select(
            first_failures.c.submissionId, case.input, case.expectedOutput
        ).join(
            case,
            (case.id == first_failures.c.test_case_id)
            & (case.problemId == first_failures.c.problemId),
        )
        return {
            sub_id: FailingTest(input=test_input, expected_output=output)
            for sub_id, test_input, output in self.session.execute(query)
        }
