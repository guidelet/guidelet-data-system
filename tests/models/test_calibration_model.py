from uuid import uuid4

import pytest
from flask_migrate import downgrade, upgrade
from sqlalchemy import create_engine, insert, inspect, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db
from app.models.calibration import (
    CalibrationRecord,
    calibration_record_id_seq,
    quality_score_id_seq,
)


@pytest.mark.parametrize(
    ("phase", "measurement", "constraint"),
    [
        ("UNKNOWN", None, "ck_calibration_record_phase"),
        ("CAL-A", None, "ck_calibration_record_phase_measurement"),
        ("GOLD", 1, "ck_calibration_record_phase_measurement"),
        ("CAL-B", 0, "ck_calibration_record_measurement_number"),
        ("CAL-C", 4, "ck_calibration_record_measurement_number"),
        ("SMOKE", 1, "ck_calibration_record_phase_measurement"),
    ],
)
def test_calibration_checks(db_session, phase, measurement, constraint):
    # PostgreSQL checks the row's CHECK constraints before FK triggers.
    # Missing parent IDs must therefore never mask the expected CHECK.
    with pytest.raises(IntegrityError) as caught:
        with db_session.begin_nested():
            db_session.execute(
                insert(CalibrationRecord).values(
                    id=f"invalid-{uuid4().hex}",
                    qualityScoreId="missing-quality-score",
                    evalSetId="missing-eval-set",
                    phase=phase,
                    measurementNumber=measurement,
                )
            )

    assert caught.value.orig.sqlstate == "23514"
    assert caught.value.orig.diag.constraint_name == constraint


def test_calibration_schema(app):
    inspector = inspect(db.engine)
    columns = {
        column["name"]: column
        for column in inspector.get_columns("calibration_record")
    }
    assert set(columns) == {
        "id",
        "qualityScoreId",
        "evalSetId",
        "phase",
        "measurementNumber",
        "raterExperience",
        "freeNotes",
        "questionsAsked",
        "uncoveredNotes",
        "correctionOfId",
        "submittedAt",
        "createdAt",
        "checklist",
    }
    required = {
        "id",
        "qualityScoreId",
        "evalSetId",
        "phase",
        "createdAt",
    }
    assert {
        name for name, column in columns.items()
        if not column["nullable"]
    } == required
    assert columns["createdAt"]["default"] == "now()"
    assert columns["checklist"]["nullable"] is True
    assert str(columns["checklist"]["type"]) == "JSONB"
    assert columns["checklist"]["default"] is None
    assert columns["submittedAt"]["type"].timezone is True
    assert columns["createdAt"]["type"].timezone is True

    foreign_keys = {
        tuple(item["constrained_columns"]): (
            item["referred_table"],
            tuple(item["referred_columns"]),
            item["options"]["ondelete"],
        )
        for item in inspector.get_foreign_keys("calibration_record")
    }
    assert foreign_keys == {
        ("qualityScoreId",): ("quality_score", ("id",), "CASCADE"),
        ("evalSetId",): ("eval_set", ("id",), "RESTRICT"),
        ("correctionOfId",): (
            "calibration_record",
            ("id",),
            "RESTRICT",
        ),
    }
    assert {
        tuple(item["column_names"])
        for item in inspector.get_unique_constraints("calibration_record")
    } == {
        ("qualityScoreId",),
        ("correctionOfId",),
    }
    assert any(
        item["column_names"] == ["evalSetId"]
        and not item["unique"]
        for item in inspector.get_indexes("calibration_record")
    )


@pytest.mark.parametrize(
    "sequence",
    [quality_score_id_seq, calibration_record_id_seq],
)
def test_scoring_sequence_does_not_reuse_rolled_back_value(
    db_session, sequence
):
    savepoint = db_session.begin_nested()
    first = db_session.scalar(sequence.next_value())
    savepoint.rollback()

    second = db_session.scalar(sequence.next_value())
    assert second > first


def _assert_calibration_objects(engine, *, present):
    inspector = inspect(engine)
    assert inspector.has_table("calibration_record") == present
    assert inspector.has_sequence("quality_score_id_seq") == present
    assert inspector.has_sequence("calibration_record_id_seq") == present


def test_calibration_migration_upgrade_and_downgrade(app):
    # Use a fresh PostgreSQL database so existing public sequences cannot
    # affect Sequence.create(checkfirst=True). Never downgrade the app DB.
    base_url = db.engine.url
    database_name = f"test_calibration_{uuid4().hex}"
    temporary_url = base_url.set(database=database_name)
    admin_engine = create_engine(
        base_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
    )
    created = False
    temporary_engine = None

    try:
        with admin_engine.connect() as connection:
            connection.execute(
                text(f'CREATE DATABASE "{database_name}"')
            )
        created = True

        temporary_app = create_app({
            "SQLALCHEMY_DATABASE_URI": temporary_url.render_as_string(
                hide_password=False
            ),
            "TESTING": True,
        })

        with temporary_app.app_context():
            temporary_engine = db.engine
            try:
                assert inspect(temporary_engine).get_table_names() == []

                upgrade()
                _assert_calibration_objects(
                    temporary_engine, present=True
                )

                downgrade(revision="af9a6ca01001")
                _assert_calibration_objects(
                    temporary_engine, present=False
                )
                with temporary_engine.connect() as connection:
                    assert connection.scalar(
                        text("SELECT version_num FROM alembic_version")
                    ) == "af9a6ca01001"
                assert inspect(temporary_engine).has_table("quality_score")
                assert inspect(temporary_engine).has_table("eval_set")

                upgrade()
                _assert_calibration_objects(
                    temporary_engine, present=True
                )
                result = temporary_app.test_cli_runner().invoke(
                    args=["db", "check"]
                )
                assert result.exit_code == 0, result.output
            finally:
                db.session.remove()
                temporary_engine.dispose()
    finally:
        if temporary_engine is not None:
            temporary_engine.dispose()
        try:
            if created:
                with admin_engine.connect() as connection:
                    connection.execute(
                        text(
                            f'DROP DATABASE "{database_name}" WITH (FORCE)'
                        )
                    )
        finally:
            admin_engine.dispose()
