"""Exercise the complete CLI with local Parquet and real PostgreSQL."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import duckdb
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.extensions import db
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse import loader as warehouse_loader

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def warehouse_cli(app, monkeypatch, tmp_path):
    with db.engine.connect() as connection:
        transaction = connection.begin()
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
            transaction.rollback()


def make_staging(
    directory, unknown_count=0, missing_statement=False,
    second_problem=False, empty_problem=False,
):
    staging = directory / "codenet"
    (staging / "submissions").mkdir(parents=True)
    (staging / "code").mkdir()
    problems = directory / "problems.csv"
    selected = ["p02418"]
    if second_problem:
        selected.append("p00001")
    if empty_problem:
        selected.append("p00002")
    problems.write_text(
        "problem_id\n" + "\n".join(selected) + "\n",
        encoding="utf-8",
    )

    with duckdb.connect(":memory:") as connection:
        connection.execute(
            """
            CREATE TABLE metadata (
                submission_id VARCHAR, problem_id VARCHAR,
                user_id VARCHAR, date VARCHAR, language VARCHAR,
                original_language VARCHAR, filename_ext VARCHAR,
                status VARCHAR, cpu_time VARCHAR, memory VARCHAR,
                code_size VARCHAR, accuracy VARCHAR
            )
            """
        )
        rows = [
            (
                f"s{index:05d}", "p02418", "u00001",
                str(100 + index), "C++", "C++14", "cpp",
                "unknown" if index < unknown_count
                else "Compile Error" if index == 99
                else "Accepted",
                "bad" if index == 99 else "1",
                "2", "3", "" if index == 99 else "1/1",
            )
            for index in range(100)
        ]
        rows.append((
            "s-rust", "p02418", "u00001", "50",
            "Rust", "Rust", "rs", "Accepted", "1", "2", "3", "1/1",
        ))
        if second_problem:
            rows.extend([
                (
                    f"s-second-{index}", "p00001", "u00002",
                    str(100 + index), "C", "C", "c",
                    "Accepted", "1", "2", "3", "1/1",
                )
                for index in range(2)
            ])
        if empty_problem:
            rows.append((
                "s-empty-rust", "p00002", "u00003", "100",
                "Rust", "Rust", "rs", "Accepted", "1", "2", "3", "1/1",
            ))
        connection.executemany(
            "INSERT INTO metadata VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        connection.execute(
            """
            CREATE TABLE code (
                submission_id VARCHAR, problem_id VARCHAR,
                language_dir VARCHAR, filename_ext VARCHAR,
                size_bytes BIGINT, code VARCHAR,
                decode_errors INTEGER, code_raw BLOB
            )
            """
        )
        code_rows = [
            (
                f"s{index:05d}", "p02418", "C++", "cpp",
                24, "int main() { return 0; }", 0, None,
            )
            for index in range(100)
        ]
        if second_problem:
            code_rows.extend([
                (
                    f"s-second-{index}", "p00001", "C", "c",
                    24, "int main() { return 0; }", 0, None,
                )
                for index in range(2)
            ])
        connection.executemany(
            "INSERT INTO code VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            code_rows,
        )
        connection.execute(
            """
            CREATE TABLE problem_list (
                id VARCHAR, name VARCHAR, dataset VARCHAR,
                time_limit VARCHAR, memory_limit VARCHAR,
                rating VARCHAR, tags VARCHAR, complexity VARCHAR
            )
            """
        )
        connection.executemany(
            "INSERT INTO problem_list VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    problem_id, "Rotation", "AIZU",
                    "1", "65536", "1", None, None,
                )
                for problem_id in selected
            ],
        )
        connection.execute(
            """
            CREATE TABLE descriptions (
                problem_id VARCHAR, size_bytes BIGINT,
                html VARCHAR, decode_errors INTEGER
            )
            """
        )
        description_rows = [
            (
                problem_id, 21, "<p>Rotate a string</p>", 0,
            )
            for problem_id in selected
            if not (
                problem_id == "p02418" and missing_statement
            )
        ]
        if description_rows:
            connection.executemany(
                "INSERT INTO descriptions VALUES (?, ?, ?, ?)",
                description_rows,
            )
        for table, path in (
            ("metadata", staging / "submissions" / "part-00000.parquet"),
            ("code", staging / "code" / "part-00000.parquet"),
            ("problem_list", staging / "problem_list.parquet"),
            ("descriptions", staging / "descriptions.parquet"),
        ):
            connection.execute(
                f"COPY {table} TO ? (FORMAT PARQUET)",
                [str(path)],
            )
    return problems


def invoke(runner, directory, problems, name, dry_run=False):
    arguments = [
        "warehouse", "load-codenet",
        "--problems", str(problems),
        "--status-map", str(ROOT / "seeds" / "status_map.csv"),
        "--manifests-dir", str(directory / name),
        "--spill-dir", str(directory / "spill"),
        "--batch-size", "20",
    ]
    if dry_run:
        arguments.append("--dry-run")
    return runner.invoke(args=arguments)


def read_manifest(directory):
    paths = list(directory.glob("warehouse_codenet_*.json"))
    assert len(paths) == 1
    return json.loads(paths[0].read_text(encoding="utf-8"))


def snapshot(session):
    with session.begin():
        return {
            model.__tablename__: session.execute(
                select(model.__table__).order_by(model.id)
            ).all()
            for model in (Problem, Learner, Submission)
        }


def test_cli_load_twice_and_reconcile(warehouse_cli):
    runner, session, directory = warehouse_cli
    problems = make_staging(directory, unknown_count=1)

    first = invoke(runner, directory, problems, "first")
    assert first.exit_code == 0, first.output
    before = snapshot(session)
    assert len(before["submission"]) == 99

    second = invoke(runner, directory, problems, "second")
    assert second.exit_code == 0, second.output
    assert snapshot(session) == before

    manifest = read_manifest(directory / "second")
    assert manifest["status"] == "complete"
    assert manifest["git_sha"] == "a" * 40
    assert manifest["parameters"]["memory_limit"] == "512MB"
    assert manifest["parameters"]["threads"] == 1
    assert manifest["parameters"]["batch_size"] == 20

    hashes = manifest["sha256"]
    assert set(hashes) == {"status_map.csv", "problems_csv"}
    assert hashes["problems_csv"]["path"] == str(problems)
    assert hashes["problems_csv"]["sha256"] == hashlib.sha256(
        problems.read_bytes()
    ).hexdigest()
    assert hashes["status_map.csv"]["sha256"] == hashlib.sha256(
        (ROOT / "seeds" / "status_map.csv").read_bytes()
    ).hexdigest()
    assert "selected_problems" not in manifest["parameters"]

    record = manifest["problems"][0]
    assert record["ignored_language_rows"] == 1
    assert record["reconciliation_match"] is True
    assert record["source_accounting_match"] is True
    assert record["cast_failures"]["cpu_time"] == 1
    assert record["source_rows"] == 100
    assert record["eligible_rows"] == 99
    assert record["rejected_rows"] == 1
    assert sum(g["loaded_rows"] for g in record["counts"]) == 99

    with session.begin():
        ce = session.get(Submission, "codenet:s00099")
        assert ce.compiles is False
        assert ce.cpuTimeMs is None
        assert ce.attemptNumber == 101

    rejected_path = Path(manifest["rejected_file"])
    rejected = [
        json.loads(line)
        for line in rejected_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(rejected) == 1
    assert rejected[0]["sourceSubmissionId"] == "s00000"
    assert rejected[0]["raw"]["status"] == "unknown"


def test_cli_dry_run_does_not_write(warehouse_cli):
    runner, session, directory = warehouse_cli
    problems = make_staging(directory)
    before = snapshot(session)

    result = invoke(
        runner, directory, problems, "dry_run", dry_run=True
    )

    assert result.exit_code == 0, result.output
    assert snapshot(session) == before
    manifest = read_manifest(directory / "dry_run")
    assert manifest["status"] == "dry_run"
    record = manifest["problems"][0]
    assert record["reconciliation_match"] is None
    assert record["eligible_rows"] == 100
    assert sum(g["loaded_rows"] for g in record["counts"]) == 0


@pytest.mark.parametrize(
    ("unknown_count", "missing_statement", "expected_reason"),
    [
        (2, False, "unknown_status"),
        (0, True, "missing_statement"),
    ],
)
def test_blocked_problem_has_no_warehouse_writes(
    warehouse_cli, unknown_count, missing_statement, expected_reason
):
    runner, session, directory = warehouse_cli
    problems = make_staging(
        directory,
        unknown_count=unknown_count,
        missing_statement=missing_statement,
    )
    before = snapshot(session)

    result = invoke(runner, directory, problems, "blocked")

    assert result.exit_code != 0
    assert snapshot(session) == before
    manifest = read_manifest(directory / "blocked")
    assert manifest["status"] == "partial"
    record = manifest["problems"][0]
    assert record["status"] == "blocked"
    assert expected_reason in record["rejection_reasons"]
    assert sum(g["loaded_rows"] for g in record["counts"]) == 0


@pytest.mark.parametrize(
    ("limit_name", "limit_value", "message"),
    [
        ("MAX_SUBMISSIONS", 99, "submissions exceed"),
        ("MAX_CODE_BYTES", 1, "code bytes exceed"),
    ],
)
def test_d1_14_limits_fail_before_database_writes(
    warehouse_cli, monkeypatch, limit_name, limit_value, message
):
    runner, session, directory = warehouse_cli
    problems = make_staging(directory)
    before = snapshot(session)
    monkeypatch.setattr(warehouse_loader, limit_name, limit_value)

    result = invoke(runner, directory, problems, "limit")

    assert result.exit_code != 0
    assert "D1.14" in result.output
    assert message in result.output
    assert snapshot(session) == before
    manifest = read_manifest(directory / "limit")
    assert manifest["status"] == "failed"
    assert message in manifest["error"]
    assert manifest["finished_at"] is not None
    assert all(
        group["loaded_rows"] == 0
        for record in manifest["problems"]
        for group in record["counts"]
    )


def test_one_blocked_problem_does_not_block_another(warehouse_cli):
    runner, session, directory = warehouse_cli
    problems = make_staging(
        directory,
        unknown_count=2,
        second_problem=True,
    )

    result = invoke(runner, directory, problems, "mixed")

    assert result.exit_code != 0
    manifest = read_manifest(directory / "mixed")
    assert manifest["status"] == "partial"
    records = {
        record["problem_id"]: record
        for record in manifest["problems"]
    }
    assert records["p02418"]["status"] == "blocked"
    assert records["p00001"]["status"] == "loaded"
    assert records["p00001"]["reconciliation_match"] is True
    assert sum(
        group["loaded_rows"]
        for group in records["p00001"]["counts"]
    ) == 2

    with session.begin():
        assert session.get(Problem, "codenet-p02418") is None
        assert session.get(Problem, "codenet-p00001") is not None
        submissions = session.execute(
            select(Submission.id, Submission.problemId)
        ).all()
    assert len(submissions) == 2
    assert all(
        row.problemId == "codenet-p00001"
        for row in submissions
    )


def test_empty_problem_is_skipped_without_creating_problem(
    warehouse_cli,
):
    runner, session, directory = warehouse_cli
    problems = make_staging(directory, empty_problem=True)

    result = invoke(runner, directory, problems, "empty")

    assert result.exit_code == 0, result.output
    manifest = read_manifest(directory / "empty")
    records = {
        record["problem_id"]: record
        for record in manifest["problems"]
    }
    record = records["p00002"]
    assert record["status"] == "skipped_no_eligible_rows"
    assert record["source_rows"] == 0
    assert record["eligible_rows"] == 0
    assert record["ignored_language_rows"] == 1
    assert record["skip_reason"] == "no_eligible_rows"

    with session.begin():
        assert session.get(Problem, "codenet-p00002") is None
        assert session.get(Learner, "codenet:u00003") is None
        assert session.get(Problem, "codenet-p02418") is not None


def test_invalid_sha_stops_before_outputs_or_writes(
    warehouse_cli, monkeypatch
):
    runner, session, directory = warehouse_cli
    problems = make_staging(directory)
    before = snapshot(session)
    monkeypatch.setenv("INGEST_GIT_SHA", "short")

    result = invoke(runner, directory, problems, "invalid_sha")

    assert result.exit_code != 0
    assert "INGEST_GIT_SHA" in result.output
    assert not (directory / "invalid_sha").exists()
    assert snapshot(session) == before
