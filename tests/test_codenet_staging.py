"""Read small Parquet fixtures alongside the PostgreSQL test database."""

from datetime import UTC, datetime

import duckdb
import pytest
from sqlalchemy import text

from app.warehouse.codenet_staging import CodenetStaging
from app.extensions import db


@pytest.fixture
def staging(app, tmp_path):
    with db.engine.connect() as connection:
        assert connection.dialect.name == "postgresql"
        assert connection.scalar(
            text("SELECT count(*) FROM alembic_version")
        ) == 1

    (tmp_path / "submissions").mkdir()
    (tmp_path / "code").mkdir()

    with duckdb.connect(":memory:") as connection:
        connection.execute(
            """
            CREATE TABLE metadata (
                submission_id VARCHAR,
                problem_id VARCHAR,
                user_id VARCHAR,
                date VARCHAR,
                language VARCHAR,
                original_language VARCHAR,
                filename_ext VARCHAR,
                status VARCHAR,
                cpu_time VARCHAR,
                memory VARCHAR,
                code_size VARCHAR,
                accuracy VARCHAR
            )
            """
        )
        connection.executemany(
            "INSERT INTO metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "s00001", "p02418", "u00001", "100", "Rust",
                    "Rust", "rs", "Accepted", "1", "2", "3", "1/1",
                ),
                (
                    "s00002", "p02418", "u00001", "200", "C++",
                    "C++14", "cpp", "Compile Error",
                    "bad", "4", "bad", "",
                ),
                (
                    "s00003", "p02418", "u00001", "200", "Python",
                    "Python3", "py", "Accepted", "0", "5", "0", "1/1",
                ),
                (
                    "s00004", "p02418", "u00001", "bad", "C",
                    "C", "c", "Accepted", "6", "bad", "7", "1/1",
                ),
                (
                    "s00005", "p02418", "u00001", "300", "Java",
                    "Java", "java", "Wrong Answer", "8", "9", "10", "0/1",
                ),
                (
                    "s00006", "p00001", "u00001", "50", "C",
                    "C", "c", "Accepted", "1", "2", "3", "1/1",
                ),
            ],
        )
        connection.execute(
            """
            CREATE TABLE code (
                submission_id VARCHAR,
                problem_id VARCHAR,
                language_dir VARCHAR,
                filename_ext VARCHAR,
                size_bytes BIGINT,
                code VARCHAR,
                decode_errors INTEGER,
                code_raw BLOB
            )
            """
        )
        connection.executemany(
            "INSERT INTO code VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("s00002", "p02418", "C++", "cpp", 3, "abc", 0, None),
                ("s00003", "p02418", "Python", "py", 3, "xyz", 1, None),
                ("s00004", "p02418", "C", "c", 0, "", 0, None),
                ("s00005", "p00001", "Java", "java", 3, "abc", 0, None),
            ],
        )
        connection.execute(
            "COPY metadata TO ? (FORMAT PARQUET)",
            [str(tmp_path / "submissions" / "part-00000.parquet")],
        )
        connection.execute(
            "COPY code TO ? (FORMAT PARQUET)",
            [str(tmp_path / "code" / "part-00000.parquet")],
        )

        reader = CodenetStaging(connection, tmp_path)
        reader.prepare_problem("p02418")
        yield reader


def test_batches_and_attempt_history(staging):
    batches = list(staging.iter_submission_batches("p02418", 2))

    assert [len(batch) for batch in batches] == [2, 2]
    rows = {
        row["submission_id"]: row
        for batch in batches
        for row in batch
    }
    assert set(rows) == {"s00002", "s00003", "s00004", "s00005"}
    assert staging.ignored_language_count() == 1
    assert rows["s00002"]["attempt_number"] == 2
    assert rows["s00003"]["attempt_number"] == 3
    assert rows["s00004"]["attempt_number"] is None
    assert rows["s00005"]["attempt_number"] == 4
    assert rows["s00002"]["submitted_at"] == datetime.fromtimestamp(
        200, UTC
    )
    assert rows["s00004"]["submitted_at"] is None


def test_raw_values_code_join_and_integer_conversion(staging):
    rows = {
        row["submission_id"]: row
        for batch in staging.iter_submission_batches("p02418", 1)
        for row in batch
    }

    assert rows["s00002"]["status"] == "Compile Error"
    assert rows["s00002"]["original_language"] == "C++14"
    assert rows["s00002"]["cpu_time"] == "bad"
    assert rows["s00002"]["cpu_time_ms"] is None
    assert rows["s00002"]["code_size"] == "bad"
    assert rows["s00002"]["code_size_bytes"] is None
    assert rows["s00003"]["code_size_bytes"] == 0
    assert rows["s00003"]["code"] == "xyz"
    assert rows["s00003"]["decode_errors"] == 1
    assert rows["s00004"]["code"] == ""
    assert rows["s00004"]["memory_kb"] is None
    assert rows["s00005"]["code_count"] == 0
    assert rows["s00005"]["code"] is None


def test_invalid_batch_size_is_rejected(staging):
    with pytest.raises(ValueError, match="batch_size"):
        list(staging.iter_submission_batches("p02418", 0))