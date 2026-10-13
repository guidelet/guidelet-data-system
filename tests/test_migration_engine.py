from alembic.config import Config
from alembic.script import ScriptDirectory
from flask_migrate import upgrade
from sqlalchemy import text

from app.extensions import db


def test_alembic_upgrade_uses_db_engine_on_postgresql(app, monkeypatch):
    def reject_legacy_get_engine(*args, **kwargs):
        raise AssertionError("Alembic must use db.engine, not db.get_engine().")

    with app.app_context():
        assert app.config["TESTING"] is True

        engine = db.engine
        assert engine.dialect.name == "postgresql"

        database_name = engine.url.database
        assert database_name is not None
        assert database_name.endswith("_test")

        monkeypatch.setattr(db, "get_engine", reject_legacy_get_engine)

        upgrade()

        config = Config("migrations/alembic.ini")
        config.set_main_option("script_location", "migrations")
        expected_heads = ScriptDirectory.from_config(config).get_heads()

        with engine.connect() as connection:
            actual_database = connection.execute(
                text("SELECT current_database()")
            ).scalar_one()
            actual_heads = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()

        assert actual_database == database_name
        assert sorted(actual_heads) == sorted(expected_heads)