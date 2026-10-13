"""Check the pinned DuckDB runtime with the PostgreSQL test fixture."""

import duckdb
from sqlalchemy import text

from app.extensions import db


def test_duckdb_version_and_parquet_round_trip(app, tmp_path):
    assert duckdb.__version__ == "1.5.6"

    with app.app_context():
        assert db.engine.dialect.name == "postgresql"
        with db.engine.connect() as connection:
            assert connection.scalar(text("SELECT 1")) == 1
            assert connection.scalar(
                text("SELECT version_num FROM alembic_version")
            ) == "af9a6ca01001"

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