from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.seed import RubricConfig, RubricWeight
from app.seeding.seed_loader import load_seed

SEEDS = Path(__file__).resolve().parents[2] / "seeds"
EXPECTED_WEIGHTS = {
    "B1": 1.5,
    "B2": 1.0,
    "B3": 0.5,
    "B4": 1.0,
}
EXPECTED_NOTES = (
    "v1.0 + quy tắc biên R1–R10 (D2a.29–D2a.31), "
    "khóa 14/10/2026 14:32 +07"
)


def _snapshot(session):
    configs = session.execute(
        select(
            RubricConfig.id,
            RubricConfig.confidenceThreshold,
            RubricConfig.gateThreshold,
            RubricConfig.levelCount,
            RubricConfig.notes,
        )
        .where(RubricConfig.id.in_(("v1.0", "v1.1")))
        .order_by(RubricConfig.id)
    ).all()
    weights = session.execute(
        select(
            RubricWeight.rubricConfigId,
            RubricWeight.criterionId,
            RubricWeight.weight,
        )
        .where(RubricWeight.rubricConfigId.in_(("v1.0", "v1.1")))
        .order_by(
            RubricWeight.rubricConfigId,
            RubricWeight.criterionId,
        )
    ).all()
    return configs, weights


def test_seed_v11_preserves_v10_and_is_idempotent(db_session):
    # Reuse the PostgreSQL fixture's transaction. Loader commits release
    # only their savepoints; the fixture still rolls back all test writes.
    with Session(
        bind=db_session.connection(),
        join_transaction_mode="create_savepoint",
    ) as session:
        load_seed(session, SEEDS)

        with session.begin():
            first = _snapshot(session)
            configs, weights = first
            assert configs == [
                (
                    "v1.0",
                    None,
                    None,
                    4,
                    "Trọng số theo 02 mục B.2d; ngưỡng chưa chốt (D2a)",
                ),
                ("v1.1", None, None, 4, EXPECTED_NOTES),
            ]
            for version in ("v1.0", "v1.1"):
                actual = {
                    criterion: weight
                    for rubric, criterion, weight in weights
                    if rubric == version
                }
                assert actual == EXPECTED_WEIGHTS

        load_seed(session, SEEDS)

        with session.begin():
            assert _snapshot(session) == first