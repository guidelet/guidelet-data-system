"""Exercise the enum upgrade/check/downgrade on a brand-new PostgreSQL 16 DB."""

import uuid

import pytest
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import create_engine, text

from app import create_app
from app.extensions import db


def test_openr1_enum_migration_on_empty_postgresql16(app):
    database = "openr1_schema_" + uuid.uuid4().hex
    assert database.startswith("openr1_schema_") and database.replace("_", "").isalnum()
    url = db.engine.url.set(database=database)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        version = int(connection.scalar(text("SHOW server_version_num")))
        assert 160000 <= version < 170000
        connection.execute(text(f'CREATE DATABASE "{database}"'))
    isolated = create_app({"SQLALCHEMY_DATABASE_URI": url, "TESTING": True})
    try:
        with isolated.app_context():
            upgrade()
            check()
            assert db.session.scalar(text("SELECT count(*) FROM problem")) == 0
            db.session.rollback()
            downgrade(revision="b0a100000002")
            labels = db.session.scalars(
                text(
                    "SELECT enumlabel FROM pg_enum JOIN pg_type ON pg_type.oid=enumtypid WHERE typname='license_enum' ORDER BY enumsortorder"
                )
            ).all()
            assert labels == ["MIT", "UNSTATED", "CODEFORCES_TOS", "CODENET"]
            db.session.rollback()
            upgrade()
            check()
            db.session.execute(
                text("""INSERT INTO problem
                (id, title, statement, tier, "sourcePlatform", "sourceId", license)
                VALUES ('codeforces-1A', 'Fixture', 'Fixture', 'BULK', 'CODEFORCES', '1/A', 'OPENR1_ODC_BY')""")
            )
            db.session.commit()
            with pytest.raises(SystemExit) as refused:
                downgrade(revision="b0a100000002")
            assert refused.value.code == 1
            db.session.rollback()
            assert (
                db.session.scalar(
                    text(
                        "SELECT count(*) FROM problem WHERE license::text='OPENR1_ODC_BY'"
                    )
                )
                == 1
            )
            db.session.remove()
            db.engine.dispose()
        print(
            "EMPTY_DB PostgreSQL 16: upgrade -> check -> downgrade -> upgrade -> check PASS; downgrade with data refused without deletion"
        )
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{database}"'))
        admin.dispose()
