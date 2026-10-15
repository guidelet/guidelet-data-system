"""Check the pinned DuckDB runtime with the PostgreSQL test fixture."""

from pathlib import Path

import duckdb
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text

from app.extensions import db


def test_duckdb_version_and_parquet_round_trip(app, tmp_path):
    assert duckdb.__version__ == "1.5.6"

    migrations = Path(__file__).resolve().parents[1] / "migrations"
    config = Config()
    config.set_main_option("script_location", str(migrations))
    expected_heads = set(
        ScriptDirectory.from_config(config).get_heads()
    )
    assert expected_heads

    with app.app_context():
        assert db.engine.dialect.name == "postgresql"
        with db.engine.connect() as connection:
            assert connection.scalar(text("SELECT 1")) == 1
            actual_heads = set(
                connection.scalars(
                    text("SELECT version_num FROM alembic_version")
                ).all()
            )
            assert actual_heads == expected_heads

    parquet_path = tmp_path / "duckdb_dependency.parquet"
    with duckdb.connect(":memory:") as connection:
        connection.execute(
            "COPY (SELECT 1 AS value) TO ? (FORMAT PARQUET)",
            [str(parquet_path)],
        )
        rows = connection.execute(
            "SELECT value FROM read_parquet(?)",
            [str(parquet_path)],
        ).fetchall()

    assert rows == [(1,)]