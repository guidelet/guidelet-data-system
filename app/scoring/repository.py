"""Queries and persistence for scoring; no web or service dependencies."""

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from app.labeling.mixed_repository import members_for_round
from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import CriterionScore, EvidenceLine, QualityScore
from app.models.seed import RubricConfig, RubricWeight
from app.models.types import ScorerType
from app.models.warehouse import Problem, Submission


class ScoringRepository:
    def verified_symbols(self, problem_id):
        from app.models.problem_symbols import ProblemSymbolLookup
        return self.session.scalar(select(ProblemSymbolLookup).where(ProblemSymbolLookup.problem_id == problem_id, ProblemSymbolLookup.verified.is_(True)))

    def __init__(self, session: Session) -> None:
        self.session = session

    def read_only(self) -> None:
        """Must be the first SQL in the caller-owned audit transaction."""
        self.session.execute(text("SET TRANSACTION READ ONLY"))

    def eval_set(self, identifier: str) -> EvalSet | None:
        return self.session.get(EvalSet, identifier)

    def member(self, eval_set_id: str, submission_id: str) -> EvalSetMember | None:
        return self.session.get(EvalSetMember, (eval_set_id, submission_id))

    def submission(self, identifier: str) -> Submission | None:
        return self.session.get(Submission, identifier)

    def problem(self, identifier: str) -> Problem | None:
        return self.session.get(Problem, identifier)

    def sets(self) -> list[EvalSet]:
        return list(self.session.scalars(select(EvalSet).order_by(EvalSet.id)))

    def member_count(self, identifier: str) -> int:
        return self.session.scalar(select(func.count()).select_from(EvalSetMember).where(
            EvalSetMember.evalSetId == identifier
        ))

    def member_ids(self, identifier: str) -> list[str]:
        return list(self.session.scalars(select(EvalSetMember.submissionId).where(
            EvalSetMember.evalSetId == identifier
        )))

    def member_ids_for_round(self, identifier, number):
        return [member.submissionId for member in members_for_round(self.session, identifier, number)]

    def submissions(self, identifiers: list[str]) -> list[Submission]:
        return list(self.session.scalars(select(Submission).where(
            Submission.id.in_(identifiers)
        )))

    def records(self, eval_set_id: str, rater_id: str) -> list[tuple[CalibrationRecord, QualityScore]]:
        return self.session.execute(
            select(CalibrationRecord, QualityScore)
            .join(QualityScore, CalibrationRecord.qualityScoreId == QualityScore.id)
            .where(CalibrationRecord.evalSetId == eval_set_id,
                   QualityScore.scorerId == rater_id,
                   QualityScore.scorerType == ScorerType.HUMAN)
            .order_by(CalibrationRecord.id)
            .execution_options(populate_existing=True)
        ).all()

    def previous_experience(self, rater: str) -> str:
        return self.session.scalar(
            select(CalibrationRecord.raterExperience)
            .join(QualityScore, CalibrationRecord.qualityScoreId == QualityScore.id)
            .where(QualityScore.scorerId == rater,
                   CalibrationRecord.raterExperience.is_not(None))
            .order_by(QualityScore.scoredAt.desc(), CalibrationRecord.id.desc())
            .limit(1)
        ) or ""

    def criteria(self, quality_id: str) -> list[CriterionScore]:
        return list(self.session.scalars(select(CriterionScore).where(
            CriterionScore.qualityScoreId == quality_id
        )))

    def evidence_lines(self, quality_id: str, criterion: str) -> list[int]:
        return list(self.session.scalars(select(EvidenceLine.lineNumber).where(
            EvidenceLine.qualityScoreId == quality_id,
            EvidenceLine.criterionId == criterion,
        ).order_by(EvidenceLine.lineNumber)))

    def evidence(self, quality_id: str) -> list[tuple[str, int]]:
        return self.session.execute(select(EvidenceLine.criterionId, EvidenceLine.lineNumber)
                                    .where(EvidenceLine.qualityScoreId == quality_id)).all()

    def lock(self, eval_set_id: str, rater_id: str) -> None:
        self.session.execute(text(
            "SELECT pg_advisory_xact_lock(hashtextextended(:scoring_key, 0))"
        ), {"scoring_key": f"scoring:{eval_set_id}:{rater_id}"})

    def rubric(self, version: str) -> tuple[RubricConfig | None, dict[str, float]]:
        config = self.session.get(RubricConfig, version)
        weights = dict(self.session.execute(select(RubricWeight.criterionId, RubricWeight.weight)
                                            .where(RubricWeight.rubricConfigId == version)).all())
        return config, weights

    def clear_scores(self, quality_id: str) -> None:
        for model in (EvidenceLine, CriterionScore):
            self.session.execute(delete(model).where(model.qualityScoreId == quality_id))

    def next_identifier(self, sequence: object) -> int:
        return self.session.scalar(sequence.next_value())
