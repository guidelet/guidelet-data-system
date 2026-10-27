from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.extensions import db
from app.warehouse import loader as warehouse_loader
from app.warehouse.codenet_staging import CodenetStaging

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def warehouse_session(app, transaction_connection):
    connection = transaction_connection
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



@pytest.fixture
def warehouse_cli(app, monkeypatch, tmp_path, transaction_connection):
    connection = transaction_connection
    connection.execute(text(
        "TRUNCATE problem, learner, submission CASCADE"
    ))
    session = Session(
        bind=connection,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(
        warehouse_loader, "db",
        SimpleNamespace(session=session, select=select),
    )
    monkeypatch.setenv("INGEST_GIT_SHA", "a" * 40)
    monkeypatch.setenv("STAGING_DIR", str(tmp_path))
    try:
        yield app.test_cli_runner(), session, tmp_path
    finally:
        session.close()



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

