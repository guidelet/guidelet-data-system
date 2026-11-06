"""CALD upgrade/downgrade on an isolated PostgreSQL 16 database."""

import uuid

import pytest
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import create_engine, text

from app import create_app
from app.extensions import db


def test_cald_additive_migration_empty_database(app):
    name = "cald_schema_" + uuid.uuid4().hex
    assert name.startswith("cald_schema_") and name.replace("_", "").isalnum()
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
            upgrade()
            check()
            downgrade(revision="d13600000001")
            labels = db.session.scalars(
                text(
                    "SELECT enumlabel FROM pg_enum JOIN pg_type ON pg_type.oid=enumtypid WHERE typname='eval_set_role_enum' ORDER BY enumsortorder"
                )
            ).all()
            assert labels == ["GOLD", "CAL0", "CALA", "CALB", "CALC"]
            db.session.rollback()
            upgrade()
            check()
            db.session.execute(
                text("""INSERT INTO eval_set (id,role,"randomSeed","scriptGitSha",manifest)
            VALUES ('test-gold','GOLD',1,'test','{}')""")
            )
            db.session.execute(
                text("""INSERT INTO eval_set (id,role,"parentSetId","randomSeed","scriptGitSha",manifest)
            VALUES ('test-d','CALD','test-gold',1,'test','{}')""")
            )
            db.session.commit()
            with pytest.raises(SystemExit):
                downgrade(revision="d13600000001")
            db.session.rollback()
            assert (
                db.session.scalar(
                    text("SELECT count(*) FROM eval_set WHERE role::text='CALD'")
                )
                == 1
            )
            db.session.remove()
            db.engine.dispose()
        print(
            "EMPTY_DB CALD PostgreSQL16 upgrade/check/downgrade/upgrade/check PASS; in-use downgrade refused"
        )
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()
