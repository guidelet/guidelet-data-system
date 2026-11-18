"""Warehouse candidate queries and evaluation-set persistence."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.eval import EvalSet
from app.models.types import SourcePlatform
from app.models.warehouse import Submission
from app.warehouse.doubled_newlines import inspect_doubled_lf


def candidate_rows(session: Session, problem_ids: list[str] | None) -> list:
    chain = (
        select(
            Submission.learnerId,
            Submission.problemId,
            func.max(Submission.attemptNumber).label("chain_length"),
        )
        .where(Submission.source == SourcePlatform.CODENET)
        .group_by(Submission.learnerId, Submission.problemId)
        .subquery()
    )
    query = (
        select(
            Submission.id,
            Submission.problemId,
            Submission.originalLanguage,
            Submission.sourceStatusNorm,
            Submission.codeSizeBytes,
            Submission.attemptNumber,
            chain.c.chain_length,
            Submission.code,
        )
        .join(
            chain,
            (chain.c.learnerId == Submission.learnerId)
            & (chain.c.problemId == Submission.problemId),
        )
        .where(Submission.source == SourcePlatform.CODENET)
    )
    if problem_ids is not None:
        query = query.where(Submission.problemId.in_(problem_ids))

    rows = session.execute(query).all()
    return [row for row in rows if not inspect_doubled_lf(row.code).selection_excluded]


def existing_sets(session: Session, identifiers: list[str]) -> list[str]:
    return list(session.scalars(select(EvalSet.id).where(EvalSet.id.in_(identifiers))))
