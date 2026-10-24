"""Verify batch upserts on the Alembic-built PostgreSQL test database."""

from copy import deepcopy

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.warehouse.codenet_mapping import map_submission
from app.warehouse.codenet_upsert import upsert_batch
from app.extensions import db
from app.models.types import DataTier, License, SourcePlatform, Verdict
from app.models.warehouse import Learner, Problem, Submission


@pytest.fixture
def warehouse_session(app):
    with db.engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(
            "TRUNCATE problem, learner, submission CASCADE"
        ))
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


def problem_source():
    return {
        "id": "codenet-p02418",
        "title": "Original title",
        "statement": "<p>Original statement</p>",
        "sourcePlatform": SourcePlatform.CODENET,
        "sourceId": "p02418",
        "sourceUrl": None,
        "license": License.CODENET,
        "externalDifficulty": "1",
        "constraintText": "time_limit=1; memory_limit=65536",
    }


def submission_source():
    result = map_submission(
        {
            "submission_id": "s-upsert-test",
            "problem_id": "p02418",
            "user_id": "u-upsert-test",
            "language": "C++",
            "original_language": "C++14",
            "status": "Accepted",
            "accuracy": "1/1",
            "cpu_time": "1",
            "memory": "2",
            "code_size": "3",
            "cpu_time_ms": 1,
            "memory_kb": 2,
            "code_size_bytes": 3,
            "metadata_count": 1,
            "code_count": 1,
            "code": "int main() { return 0; }",
            "decode_errors": 0,
            "submitted_at": None,
            "attempt_number": None,
        },
        {"Accepted": Verdict.AC},
    )
    assert result.reasons == []
    return result.values


def snapshot(session):
    with session.begin():
        return {
            model.__tablename__: session.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in (Problem, Learner, Submission)
        }


def test_repeated_batch_preserves_ids_and_values(warehouse_session):
    problem = problem_source()
    submission = submission_source()

    upsert_batch(warehouse_session, problem, [submission])
    before = snapshot(warehouse_session)
    upsert_batch(warehouse_session, problem, [submission])

    assert snapshot(warehouse_session) == before
    assert len(before["problem"]) == 1
    assert len(before["learner"]) == 1
    assert len(before["submission"]) == 1


def test_source_refresh_preserves_assigned_fields(warehouse_session):
    problem = problem_source()
    submission = submission_source()
    upsert_batch(warehouse_session, problem, [submission])

    with warehouse_session.begin():
        stored = warehouse_session.get(Problem, problem["id"])
        stored.tier = DataTier.REFERENCE
        stored.constraintLevel = 4
        stored.perfDiscriminates = True
        stored.specialJudge = True
        stored.inputSpec = {"assigned": True}

    updated = deepcopy(problem)
    updated["title"] = "Updated source title"
    updated["statement"] = "<p>Updated statement</p>"
    submission["attemptNumber"] = 3
    upsert_batch(warehouse_session, updated, [submission])

    with warehouse_session.begin():
        stored = warehouse_session.get(Problem, problem["id"])
        assert stored.title == "Updated source title"
        assert stored.statement == "<p>Updated statement</p>"
        assert stored.tier == DataTier.REFERENCE
        assert stored.constraintLevel == 4
        assert stored.perfDiscriminates is True
        assert stored.specialJudge is True
        assert stored.inputSpec == {"assigned": True}
        assert stored.optimalTimeRaw is None
        assert stored.optimalTimeKind is None
        assert warehouse_session.get(
            Submission, submission["id"]
        ).attemptNumber == 3


def test_failed_batch_rolls_back_all_its_writes(warehouse_session):
    before = snapshot(warehouse_session)
    invalid = submission_source()
    invalid["sourceTotalTests"] = 0

    with pytest.raises(IntegrityError):
        upsert_batch(
            warehouse_session,
            problem_source(),
            [invalid],
        )

    assert snapshot(warehouse_session) == before


def test_failed_later_batch_preserves_previous_batch(warehouse_session):
    problem = problem_source()
    upsert_batch(warehouse_session, problem, [submission_source()])
    before = snapshot(warehouse_session)

    invalid = submission_source()
    invalid["id"] = "codenet:s-invalid-upsert-test"
    invalid["sourceSubmissionId"] = "s-invalid-upsert-test"
    invalid["sourceTotalTests"] = 0
    updated = deepcopy(problem)
    updated["title"] = "Must roll back"

    with pytest.raises(IntegrityError):
        upsert_batch(warehouse_session, updated, [invalid])

    assert snapshot(warehouse_session) == before