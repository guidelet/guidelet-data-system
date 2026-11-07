"""Exact old-state preservation and CAL-D/4-only extension on PostgreSQL 16."""

import uuid

import pytest
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db

OLD_VALID = [
    (phase, number) for phase in ("CAL-A", "CAL-B", "CAL-C") for number in (1, 2, 3)
] + [("GOLD", None), ("SMOKE", None)]


@pytest.fixture
def old_schema(app):
    name = "cald_checks_" + uuid.uuid4().hex
    assert name.startswith("cald_checks_") and name.replace("_", "").isalnum()
    url = db.engine.url.set(database=name)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        assert (
            160000 <= int(connection.scalar(text("SHOW server_version_num"))) < 170000
        )
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    isolated = create_app({"SQLALCHEMY_DATABASE_URI": url, "TESTING": True})
    try:
        with isolated.app_context():
            upgrade(revision="d13600000002")
            with db.engine.begin() as connection:
                connection.execute(
                    text(
                        """INSERT INTO rubric_config (id,"levelCount") VALUES ('checks',4)"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO eval_set (id,role,"randomSeed","scriptGitSha",manifest) VALUES ('checks','GOLD',1,'test','{}')"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO learner (id,source,"sourceUserId") VALUES ('checks','DIRECT','checks')"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO problem (id,title,statement,tier,"sourcePlatform","sourceId",license) VALUES ('checks','Task','Task','BULK','DIRECT','checks','MIT')"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO submission (id,"learnerId","problemId",source,"sourceSubmissionId","originalLanguage",code) VALUES ('checks','checks','checks','DIRECT','checks','PYTHON','pass')"""
                    )
                )
            yield isolated
            db.session.remove()
            db.engine.dispose()
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()


def insert_record(connection, identifier, phase, measurement):
    connection.execute(
        text(
            """INSERT INTO quality_score (id,"submissionId","scorerType","scorerId","rubricConfigId",comparable) VALUES (:id,'checks','HUMAN','test','checks',false)"""
        ),
        {"id": identifier},
    )
    connection.execute(
        text(
            """INSERT INTO calibration_record (id,"qualityScoreId","evalSetId",phase,"measurementNumber") VALUES (:id,:id,'checks',:phase,:measurement)"""
        ),
        {"id": identifier, "phase": phase, "measurement": measurement},
    )


def constraint_definitions():
    with db.engine.connect() as connection:
        return dict(
            connection.execute(
                text(
                    "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid='calibration_record'::regclass AND contype='c'"
                )
            ).all()
        )


def rows():
    with db.engine.connect() as connection:
        return (
            connection.execute(
                text(
                    "SELECT (to_jsonb(c) - 'checklist')::text FROM calibration_record c ORDER BY id"
                )
            )
            .scalars()
            .all()
        )


def test_old_combinations_preserved_new_d4_only_and_downgrade_refuses(
    old_schema, capsys
):
    with db.engine.begin() as connection:
        for index, (phase, measurement) in enumerate(OLD_VALID):
            insert_record(connection, f"old-{index}", phase, measurement)
    before = rows()
    assert len(before) == 11
    upgrade()
    check()
    assert rows() == before
    with db.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM calibration_record WHERE checklist IS NOT NULL")) == 0
    output = capsys.readouterr().out
    assert "CALD_CONSTRAINT_ROWS before=11" in output
    assert "CALD_CONSTRAINT_ROWS after=11 unchanged=True" in output
    print(
        "CALD_CONSTRAINT_ROWS VERIFIED before=11 after=11; all old row contents unchanged"
    )
    with db.engine.begin() as connection:
        for index, (phase, measurement) in enumerate(OLD_VALID):
            insert_record(connection, f"still-valid-{index}", phase, measurement)
        insert_record(connection, "new-d4", "CAL-D", 4)
    invalid = [
        ("CAL-C", 4),
        ("CAL-D", 3),
        ("CAL-D", 5),
        ("CAL-A", 4),
        ("CAL-B", 4),
        ("CAL-A", None),
        ("CAL-D", None),
        ("GOLD", 4),
        ("SMOKE", 1),
        ("CAL-C", 5),
        ("BAD", 4),
        ("CAL-A", 0),
    ]
    with db.engine.begin() as connection:
        for index, (phase, measurement) in enumerate(invalid):
            with pytest.raises(IntegrityError), connection.begin_nested():
                insert_record(connection, f"invalid-{index}", phase, measurement)
    retained = rows()
    assert len(retained) == 23
    with pytest.raises(SystemExit):
        downgrade(revision="d13600000002")
    db.session.rollback()
    assert rows() == retained


def test_downgrade_restores_exact_three_old_checks_without_losing_rows(old_schema):
    before_definitions = constraint_definitions()
    assert len(before_definitions) == 3
    with db.engine.begin() as connection:
        for index, (phase, measurement) in enumerate(OLD_VALID):
            insert_record(connection, f"old-{index}", phase, measurement)
    before = rows()
    upgrade()
    downgrade(revision="d13600000002")
    assert constraint_definitions() == before_definitions
    assert rows() == before
    with db.engine.begin() as connection:
        with pytest.raises(IntegrityError), connection.begin_nested():
            insert_record(connection, "not-allowed-d4", "CAL-D", 4)
