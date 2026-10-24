"""PostgreSQL identity and reconciliation queries for warehouse ingestion."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Row, and_, func, or_, select
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.models.types import SourcePlatform
from app.models.warehouse import Learner, Problem, Submission


def identity_conflicts(session: Session, values: list[dict[str, Any]]) -> set[str]:
    """Check both primary and natural keys before any batch is written."""
    conflicts = set()
    if not values:
        return conflicts

    learners = {
        row["learnerId"]: row["learnerId"].removeprefix("codenet:")
        for row in values
    }
    submissions = {row["id"]: row for row in values}
    source_ids = [row["sourceSubmissionId"] for row in values]

    with UnitOfWork(session):
        existing_learners = session.execute(
            select(
                Learner.id,
                Learner.source,
                Learner.sourceUserId,
            ).where(or_(
                Learner.id.in_(list(learners)),
                and_(
                    Learner.source == SourcePlatform.CODENET,
                    Learner.sourceUserId.in_(list(learners.values())),
                ),
            ))
        ).all()
        existing_submissions = session.execute(
            select(
                Submission.id,
                Submission.source,
                Submission.sourceSubmissionId,
                Submission.learnerId,
                Submission.problemId,
            ).where(or_(
                Submission.id.in_(list(submissions)),
                and_(
                    Submission.source == SourcePlatform.CODENET,
                    Submission.sourceSubmissionId.in_(source_ids),
                ),
            ))
        ).all()

    bad_learners = set()
    for existing in existing_learners:
        expected_id = "codenet:" + existing.sourceUserId
        if (
            existing.source != SourcePlatform.CODENET
            or existing.id != expected_id
            or (
                existing.id in learners
                and existing.sourceUserId != learners[existing.id]
            )
        ):
            if existing.id in learners:
                bad_learners.add(existing.id)
            if expected_id in learners:
                bad_learners.add(expected_id)

    for row in values:
        if row["learnerId"] in bad_learners:
            conflicts.add(row["id"])

    for existing in existing_submissions:
        candidates = {
            existing.id,
            "codenet:" + existing.sourceSubmissionId,
        }
        for candidate in candidates.intersection(submissions):
            expected = submissions[candidate]
            if (
                existing.id != expected["id"]
                or existing.source != expected["source"]
                or existing.sourceSubmissionId
                != expected["sourceSubmissionId"]
                or existing.learnerId != expected["learnerId"]
                or existing.problemId != expected["problemId"]
            ):
                conflicts.add(candidate)
    return conflicts

def problem_identities(session: Session, problem: dict[str, Any], problem_id: str) -> list[Row]:
    with UnitOfWork(session):
        existing = session.execute(
            select(
                Problem.id,
                Problem.sourcePlatform,
                Problem.sourceId,
            ).where(or_(
                Problem.id == problem["id"],
                and_(
                    Problem.sourcePlatform == SourcePlatform.CODENET,
                    Problem.sourceId == problem_id,
                ),
            ))
        ).all()
    return existing


def submission_counts(session: Session, record: dict[str, Any]) -> list[Row]:
    with UnitOfWork(session):
        rows = session.execute(
            select(
                Submission.originalLanguage,
                Submission.sourceStatus,
                func.count().label("row_count"),
            ).where(
                Submission.source == SourcePlatform.CODENET,
                Submission.problemId
                == "codenet-" + record["problem_id"],
            ).group_by(
                Submission.originalLanguage,
                Submission.sourceStatus,
            )
        ).all()

    return rows


