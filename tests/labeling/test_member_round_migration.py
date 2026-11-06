"""Nullable round column: old rows NULL, accepted 1/2, rejected 0/3."""

import uuid

import pytest
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app import create_app
from app.extensions import db


@pytest.fixture
def legacy_round_schema(app):
    name = "round_schema_" + uuid.uuid4().hex
    assert name.startswith("round_schema_") and name.replace("_", "").isalnum()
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
            upgrade(revision="d13600000003")
            with db.engine.begin() as connection:
                connection.execute(
                    text(
                        """INSERT INTO eval_set(id,role,"randomSeed","scriptGitSha",manifest) VALUES ('round','GOLD',1,'test','{}')"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO learner(id,source,"sourceUserId") VALUES ('round','DIRECT','round')"""
                    )
                )
                connection.execute(
                    text(
                        """INSERT INTO problem(id,title,statement,tier,"sourcePlatform","sourceId",license) VALUES ('round','Task','Task','BULK','DIRECT','round','MIT')"""
                    )
                )
                for index in range(5):
                    connection.execute(
                        text(
                            """INSERT INTO submission(id,"learnerId","problemId",source,"sourceSubmissionId","originalLanguage",code) VALUES (:id,'round','round','DIRECT',:id,'PYTHON','pass')"""
                        ),
                        {"id": f"round-{index}"},
                    )
                connection.execute(
                    text(
                        """INSERT INTO eval_set_member("evalSetId","submissionId","langGroup","statusGroup","codeSizeTercile","errorPosition") VALUES ('round','round-0','PYTHON','AC',1,'UNSTABLE')"""
                    )
                )
            yield
            db.session.remove()
            db.engine.dispose()
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()


def old_rows():
    with db.engine.connect() as connection:
        return (
            connection.execute(
                text(
                    "SELECT to_jsonb(m)-'round' FROM eval_set_member m ORDER BY \"submissionId\""
                )
            )
            .scalars()
            .all()
        )


def test_member_round_values_no_backfill_and_in_use_downgrade_refused(
    legacy_round_schema,
):
    before = old_rows()
    upgrade()
    check()
    assert old_rows() == before
    with db.engine.begin() as connection:
        assert (
            connection.scalar(
                text('SELECT count(*) FROM eval_set_member WHERE "round" IS NOT NULL')
            )
            == 0
        )
        for index, value in enumerate((None, 1, 2), start=1):
            connection.execute(
                text(
                    """INSERT INTO eval_set_member("evalSetId","submissionId","langGroup","statusGroup","codeSizeTercile","errorPosition","round") VALUES ('round',:id,'PYTHON','AC',1,'UNSTABLE',:value)"""
                ),
                {"id": f"round-{index}", "value": value},
            )
        for value in (0, 3):
            with pytest.raises(IntegrityError), connection.begin_nested():
                connection.execute(
                    text(
                        """INSERT INTO eval_set_member("evalSetId","submissionId","langGroup","statusGroup","codeSizeTercile","errorPosition","round") VALUES ('round','round-4','PYTHON','AC',1,'UNSTABLE',:value)"""
                    ),
                    {"value": value},
                )
    with pytest.raises(SystemExit):
        downgrade(revision="d13600000003")
    db.session.rollback()
    with db.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM eval_set_member")) == 4
        assert (
            connection.scalar(
                text('SELECT count(*) FROM eval_set_member WHERE "round" IS NOT NULL')
            )
            == 2
        )
    print(
        "MEMBER_ROUND old rows unchanged and NULL; NULL/1/2 accepted; 0/3 rejected; downgrade in-use refused"
    )


def test_unused_round_downgrade_is_clean_without_altering_old_rows(legacy_round_schema):
    before = old_rows()
    upgrade()
    downgrade(revision="d13600000003")
    with db.engine.connect() as connection:
        assert "round" not in {
            column["name"]
            for column in inspect(connection).get_columns("eval_set_member")
        }
    assert old_rows() == before
