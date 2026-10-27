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


def test_seed_v12_has_same_weights_and_preserves_previous_versions(db_session):
    with Session(bind=db_session.connection(), join_transaction_mode="create_savepoint") as session:
        load_seed(session, SEEDS)
        with session.begin():
            previous = _snapshot(session)
            config = session.get(RubricConfig, "v1.2")
            assert config.levelCount == 4
            assert config.confidenceThreshold is None and config.gateThreshold is None
            assert config.notes == "v1.1-merged + làm rõ ranh giới đặt tên B2/B3 (phương án A), chốt 27/10/2026"
            weights = dict(session.execute(select(RubricWeight.criterionId, RubricWeight.weight).where(RubricWeight.rubricConfigId == "v1.2")).all())
            assert weights == EXPECTED_WEIGHTS
        load_seed(session, SEEDS)
        with session.begin():
            assert _snapshot(session) == previous
            assert dict(session.execute(select(RubricWeight.criterionId, RubricWeight.weight).where(RubricWeight.rubricConfigId == "v1.2")).all()) == weights
