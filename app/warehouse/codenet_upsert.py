"""Transactional CodeNet upserts into the existing warehouse schema."""

from typing import Any

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.models.types import DataTier, SourcePlatform
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse.normalization import prepare_ingest

# Problem source fields may be refreshed by ingestion.
# Assigned fields, including tier and optimalTime*, are insert-only here.
PROBLEM_SOURCE_FIELDS = frozenset({
    "title",
    "statement",
    "sourcePlatform",
    "sourceId",
    "sourceUrl",
    "license",
    "externalDifficulty",
    "constraintText",
})


def upsert_batch(
    session: Session,
    problem: dict[str, Any],
    submissions: list[dict[str, Any]],
) -> None:
    """Commit one batch, or roll back every write in that batch."""
    unexpected = set(problem) - PROBLEM_SOURCE_FIELDS - {"id"}
    if unexpected:
        raise ValueError(
            f"Unexpected Problem fields: {sorted(unexpected)}"
        )
    if (
        problem["sourcePlatform"] != SourcePlatform.CODENET
        or problem["id"] != "codenet-" + problem["sourceId"]
    ):
        raise ValueError("Problem natural key does not match its id")

    learners = {}
    for row in submissions:
        if (
            row["source"] != SourcePlatform.CODENET
            or row["id"] != "codenet:" + row["sourceSubmissionId"]
            or row["problemId"] != problem["id"]
            or not row["learnerId"].startswith("codenet:")
        ):
            raise ValueError(
                f"Submission natural key mismatch: {row['id']}"
            )
        learners[row["learnerId"]] = {
            "id": row["learnerId"],
            "source": SourcePlatform.CODENET,
            "sourceUserId": row["learnerId"].removeprefix("codenet:"),
        }

    with UnitOfWork(session):
        session.execute(text("LOCK TABLE submission, normalization_journal IN SHARE ROW EXCLUSIVE MODE"))
        submissions, journals = prepare_ingest(session, submissions)
        existing_problem = session.execute(
            select(
                Problem.sourcePlatform,
                Problem.sourceId,
            ).where(Problem.id == problem["id"])
        ).one_or_none()
        if existing_problem is not None and (
            existing_problem.sourcePlatform != problem["sourcePlatform"]
            or existing_problem.sourceId != problem["sourceId"]
        ):
            raise ValueError(
                f"Existing Problem natural key mismatch: {problem['id']}"
            )

        if learners:
            existing_learners = session.execute(
                select(
                    Learner.id,
                    Learner.source,
                    Learner.sourceUserId,
                ).where(Learner.id.in_(learners))
            )
            for existing in existing_learners:
                expected = learners[existing.id]
                if (
                    existing.source != expected["source"]
                    or existing.sourceUserId != expected["sourceUserId"]
                ):
                    raise ValueError(
                        f"Existing Learner natural key mismatch: {existing.id}"
                    )

        if submissions:
            expected_submissions = {
                row["id"]: row for row in submissions
            }
            if len(expected_submissions) != len(submissions):
                raise ValueError("Duplicate Submission ids in batch")

            existing_submissions = session.execute(
                select(
                    Submission.id,
                    Submission.source,
                    Submission.sourceSubmissionId,
                    Submission.problemId,
                    Submission.learnerId,
                ).where(Submission.id.in_(expected_submissions))
            )
            for existing in existing_submissions:
                expected = expected_submissions[existing.id]
                if (
                    existing.source != expected["source"]
                    or existing.sourceSubmissionId
                    != expected["sourceSubmissionId"]
                    or existing.problemId != expected["problemId"]
                    or existing.learnerId != expected["learnerId"]
                ):
                    raise ValueError(
                        "Existing Submission identity mismatch: "
                        f"{existing.id}"
                    )

        problem_insert = insert(Problem).values(
            **problem,
            tier=DataTier.BULK,
        )
        session.execute(
            problem_insert.on_conflict_do_update(
                index_elements=[Problem.id],
                set_={
                    name: problem_insert.excluded[name]
                    for name in PROBLEM_SOURCE_FIELDS
                    if name in problem
                },
            )
        )

        if learners:
            session.execute(
                insert(Learner)
                .values(list(learners.values()))
                .on_conflict_do_nothing(index_elements=[Learner.id])
            )

        if submissions:
            submission_insert = insert(Submission).values(submissions)
            immutable = {
                "id",
                "source",
                "sourceSubmissionId",
                "learnerId",
                "problemId",
            }
            session.execute(
                submission_insert.on_conflict_do_update(
                    index_elements=[Submission.id],
                    set_={
                        name: submission_insert.excluded[name]
                        for name in submissions[0]
                        if name not in immutable
                    },
                )
            )
            session.add_all(journals)
            session.flush()
