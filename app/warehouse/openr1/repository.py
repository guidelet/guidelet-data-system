"""Identity validation and insert-only PostgreSQL batch persistence."""

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.dialects.postgresql import insert

from app.common.uow import UnitOfWork
from app.models.types import DataTier, SourcePlatform
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse.inputs import WarehouseInputError
from app.warehouse.normalization import prepare_ingest


def source_counts(session):
    with UnitOfWork(session):
        return {
            "problem": session.scalar(
                select(func.count())
                .select_from(Problem)
                .where(Problem.sourcePlatform == SourcePlatform.CODEFORCES)
            ),
            "submission": session.scalar(
                select(func.count())
                .select_from(Submission)
                .where(Submission.source == SourcePlatform.CODEFORCES)
            ),
        }


def validate_identities(session, problems, submissions):
    """Check primary and natural keys before the first insert; do not overwrite."""
    with UnitOfWork(session):
        submissions, _ = prepare_ingest(session, submissions)
        _validate(session, Problem, problems, "sourcePlatform", "sourceId")
        _validate(session, Submission, submissions, "source", "sourceSubmissionId")
        learners = [
            {
                "id": row["learnerId"],
                "source": SourcePlatform.CODEFORCES,
                "sourceUserId": f"anon:{row['sourceSubmissionId']}",
            }
            for row in submissions
        ]
        _validate(session, Learner, learners, "source", "sourceUserId")


def _validate(session, model, values, platform_field, natural_field):
    if not values:
        return
    expected = {row["id"]: row for row in values}
    by_natural = {row[natural_field]: row for row in values}
    existing = session.scalars(
        select(model).where(
            or_(
                model.id.in_(expected),
                and_(
                    getattr(model, platform_field) == SourcePlatform.CODEFORCES,
                    getattr(model, natural_field).in_(by_natural),
                ),
            )
        )
    )
    for row in existing:
        wanted = expected.get(row.id)
        if wanted is None or any(
            getattr(row, key) != value for key, value in wanted.items()
        ):
            raise WarehouseInputError(
                f"Existing {model.__tablename__} differs: {row.id}; no overwrite permitted"
            )


def insert_batch(session, problems, submissions):
    """Each batch is atomic; an error rolls back its problems, learners and code."""
    with UnitOfWork(session):
        session.execute(text("LOCK TABLE submission, normalization_journal IN SHARE ROW EXCLUSIVE MODE"))
        submissions, journals = prepare_ingest(session, submissions)
        _validate(session, Problem, problems, "sourcePlatform", "sourceId")
        _validate(session, Submission, submissions, "source", "sourceSubmissionId")
        learners = [
            {
                "id": row["learnerId"],
                "source": SourcePlatform.CODEFORCES,
                "sourceUserId": f"anon:{row['sourceSubmissionId']}",
            }
            for row in submissions
        ]
        _validate(session, Learner, learners, "source", "sourceUserId")
        for problem in problems:
            session.execute(
                insert(Problem)
                .values(**problem, tier=DataTier.BULK)
                .on_conflict_do_nothing(index_elements=[Problem.id])
            )
        if learners:
            session.execute(
                insert(Learner)
                .values(learners)
                .on_conflict_do_nothing(index_elements=[Learner.id])
            )
        if submissions:
            session.execute(
                insert(Submission)
                .values(submissions)
                .on_conflict_do_nothing(index_elements=[Submission.id])
            )
            session.add_all(journals)
            session.flush()


def reconcile(session, groups):
    with UnitOfWork(session):
        for group in groups:
            group["warehouse_rows"] = 0
            identifiers = group["submission_ids"]
            for offset in range(0, len(identifiers), 5000):
                rows = session.execute(
                    select(
                        Submission.originalLanguage, Submission.sourceStatusNorm
                    ).where(
                        Submission.id.in_(identifiers[offset : offset + 5000]),
                        Submission.source == SourcePlatform.CODEFORCES,
                    )
                ).all()
                group["warehouse_rows"] += sum(
                    row.originalLanguage.value == group["language"]
                    and row.sourceStatusNorm.value == group["verdict"]
                    for row in rows
                )
            group["match"] = group["warehouse_rows"] == group["eligible_rows"]
