"""Synthetic Parquet only; all tests use migrated PostgreSQL via app fixtures."""

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest
from sqlalchemy import func, select, text

from app.models.types import DataTier, Language, License, SourcePlatform, Verdict
from app.models.types import TestCoverage as Coverage
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse.inputs import WarehouseInputError, read_status_map, source_compiles
from app.warehouse.openr1 import repository, service
from app.warehouse.openr1.mapping import map_submission, read_language_map
from app.warehouse.openr1.options import OpenR1Options
from app.warehouse.openr1.serialization import file_sha256
from app.warehouse.openr1.staging import (
    OpenR1Adapter,
    discover,
    inventory,
    language_counts,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def openr1(warehouse_session, tmp_path):
    """Column names/types follow dataset cards; no network or real raw access."""
    warehouse_session.expire_on_commit = False
    raw = tmp_path / "raw"
    with duckdb.connect() as con:
        con.execute("""CREATE TABLE problems (
            id VARCHAR, aliases VARCHAR[], contest_id VARCHAR, "index" VARCHAR,
            title VARCHAR, description VARCHAR, input_format VARCHAR,
            output_format VARCHAR, examples STRUCT(input VARCHAR, output VARCHAR)[],
            note VARCHAR, rating BIGINT, time_limit DOUBLE, memory_limit DOUBLE,
            interaction_format VARCHAR)""")
        con.execute("""INSERT INTO problems VALUES
            ('1/A', ['2/A'], '1', 'A', 'First', 'Description', 'Input format',
             'Output format', [{'input': '1\n', 'output': '2\n'}], 'Note', 800, 1, 256, ''),
            ('3/B', [], '3', 'B', 'Interactive', 'Interact', '', '', [], '', NULL, 2, 128, 'protocol'),
            ('4/C', [], '4', 'C', 'Unused', 'Unused', '', '', [], '', NULL, 2, 128, '')""")
        problems = raw / "codeforces" / "data"
        problems.mkdir(parents=True)
        con.execute(
            "COPY problems TO ? (FORMAT PARQUET)",
            [str(problems / "train-00000.parquet")],
        )
        con.execute("""CREATE TABLE accepted (
            submission_id VARCHAR, source VARCHAR, "contestId" VARCHAR,
            problem_index VARCHAR, "programmingLanguage" VARCHAR, verdict VARCHAR,
            testset VARCHAR, "passedTestCount" DOUBLE, "timeConsumedMillis" DOUBLE,
            "memoryConsumedBytes" DOUBLE, "creationTimeSeconds" DOUBLE,
            problem_id VARCHAR, og_source VARCHAR)""")
        con.execute("""INSERT INTO accepted VALUES
            ('101', 'modified', '2', 'A', 'PyPy 2', 'OK', 'TESTS', 12, 15, 2048, 100, '2/A', 'print("é")'),
            ('102', 'int main(){}', '1', 'A', 'GNU C', 'OK', 'TESTS', 3, 0, 1024, NULL, '1/A', 'int main(){}'),
            ('103', 'interactive()', '3', 'B', 'Python 3', 'OK', 'TESTS', 1, 0, 1024, NULL, '3/B', 'interactive()'),
            ('104', 'fn main(){}', '1', 'A', 'Rust', 'OK', 'TESTS', 1, 0, 1024, NULL, '1/A', NULL)""")
        con.execute(
            """CREATE TABLE incorrect AS SELECT * EXCLUDE(og_source) FROM accepted WHERE false"""
        )
        con.execute("""INSERT INTO incorrect VALUES
            ('201', 'class Main{}', '1', 'A', 'Java 11', 'WRONG_ANSWER', 'TESTS', 2, 30, 4096, 200, '1/A'),
            ('202', 'broken', '1', 'A', 'C++17 (GCC 7-32)', 'COMPILATION_ERROR', 'TESTS', 0, 0, 0, NULL, '1/A')""")
        for table, subset in (
            ("accepted", "selected_accepted"),
            ("incorrect", "selected_incorrect"),
        ):
            directory = raw / "codeforces-submissions" / subset
            directory.mkdir(parents=True)
            con.execute(
                f"COPY {table} TO ? (FORMAT PARQUET)",
                [str(directory / "train-00000.parquet")],
            )
        # A malformed default file proves the loader never reads this subset.
        default = raw / "codeforces-submissions" / "data"
        default.mkdir()
        (default / "train-invalid.parquet").write_bytes(b"NOT PARQUET")
    return OpenR1Options(
        raw,
        ROOT / "seeds/language_map.csv",
        ROOT / "seeds/status_map.csv",
        tmp_path / "manifests",
        tmp_path / "spill",
        "a" * 40,
        batch_size=2,
    )


def query(session, statement):
    with repository.UnitOfWork(session):
        return session.execute(statement).all()


def test_full_mapping_aliases_reconciliation_and_rerun(openr1, warehouse_session):
    first = service.run_ingest(warehouse_session, openr1)
    assert first["status"] == "complete"
    assert (
        first["source_rows"],
        first["eligible_rows"],
        first["rejected_rows"],
        first["problem_count"],
    ) == (6, 4, 2, 1)
    assert first["code_fields"] == {"og_source": 2, "source": 2}
    assert first["rejected_by_reason"] == {
        "interactive_problem": 1,
        "out_of_scope_language": 1,
    }
    assert first["licenses"] == ["ODC-By 4.0", "CC-BY-4.0"]
    assert first["aliases"]["2/A"] == "codeforces-1A"
    assert all(group["match"] for group in first["groups"])
    assert sum(group["warehouse_rows"] for group in first["groups"]) == 4
    assert first["sha256"][str(openr1.language_map)] == file_sha256(openr1.language_map)
    assert len(first["sha256"]) == 5
    assert first["git_sha"] == "a" * 40
    assert len(inventory(openr1.raw_dir)) == 3
    problems = query(warehouse_session, select(Problem))
    problem = problems[0][0]
    assert problem.id == "codeforces-1A"
    assert problem.title == "First"
    assert problem.sourceId == "1/A"
    assert problem.sourcePlatform == SourcePlatform.CODEFORCES
    assert problem.tier == DataTier.BULK
    assert problem.testCoverage == Coverage.NONE
    assert problem.license == License.OPENR1_ODC_BY
    assert problem.sourceUrl == "https://codeforces.com/contest/1/problem/A"
    assert problem.externalDifficulty == "800"
    assert problem.constraintText == "time_limit=1.0; memory_limit=256.0"
    assert (
        problem.statement
        == "Description\n\nInput format\n\nOutput format\n\n### Input\n\n```\n1\n\n```\n\n### Output\n\n```\n2\n\n```\n\nNote"
    )
    rows = query(warehouse_session, select(Submission).order_by(Submission.id))
    a, c, java, ce = [row[0] for row in rows]
    assert a.learnerId == "codeforces:anon:101"
    assert a.sourceSubmissionId == "101"
    assert a.source == SourcePlatform.CODEFORCES
    assert a.problemId == problem.id
    assert a.originalLanguage == Language.PYTHON
    assert a.sourceLanguageRaw == "PyPy 2"
    assert a.code == 'print("é")'  # og_source is preferred over modified source.
    assert a.codeSizeBytes == len(a.code.encode("utf-8"))
    assert a.cpuTimeMs == 15 and a.memoryKb == 2 and a.sourcePassedTests == 12
    assert a.submittedAt == datetime.fromtimestamp(100, UTC)
    assert a.attemptNumber is None and a.sourceTotalTests is None
    assert (
        a.compiles is True
        and a.sourceStatus == "OK"
        and a.sourceStatusNorm == Verdict.AC
    )
    assert c.submittedAt is None and c.originalLanguage == Language.C
    assert java.compiles is True and java.sourceStatusNorm == Verdict.WA
    assert ce.compiles is False and ce.originalLanguage == Language.CPP
    assert (
        query(warehouse_session, select(func.count()).select_from(Learner))[0][0] == 4
    )
    second = service.run_ingest(warehouse_session, openr1)
    assert second["eligible_rows"] == first["eligible_rows"]
    assert query(warehouse_session, select(Submission.id).order_by(Submission.id)) == [
        (row[0].id,) for row in rows
    ]
    assert (
        query(warehouse_session, select(func.count()).select_from(Problem))[0][0] == 1
    )


def test_language_table_and_explicit_original_code(openr1):
    languages = read_language_map(openr1.language_map)
    assert languages["Python 2"] == languages["PyPy 2"] == Language.PYTHON
    assert languages["Java 21"] == Language.JAVA
    row = {
        "submission_id": "1",
        "canonical_problem_id": "codeforces-1A",
        "programmingLanguage": "Python 3",
        "verdict": "OK",
        "source": "modified",
        "original_code": "original",
    }
    statuses = read_status_map(openr1.status_map, "CODEFORCES")
    result = map_submission(row, languages, statuses)
    assert result.values["code"] == "original"
    for bad, reason in ((b"\xff", "decode_error"), ("bad\x00", "nul_in_code")):
        assert (
            reason
            in map_submission(
                {**row, "original_code": bad}, languages, statuses
            ).reasons
        )
    assert (
        "unknown_language"
        in map_submission(
            {**row, "programmingLanguage": "Mystery"}, languages, statuses
        ).reasons
    )
    assert (
        map_submission({**row, "verdict": "SKIPPED"}, languages, statuses).values[
            "compiles"
        ]
        is None
    )
    assert (
        "invalid_cpu_time"
        in map_submission(
            {**row, "timeConsumedMillis": -1}, languages, statuses
        ).reasons
    )


def test_dry_run_and_source_hash_preservation(openr1, warehouse_session):
    before = {
        path: file_sha256(path)
        for paths in discover(openr1.raw_dir).values()
        for path in paths
    }
    result = service.run_ingest(warehouse_session, replace(openr1, dry_run=True))
    assert result["status"] == "dry_run" and result["committed_rows"] == 0
    assert (
        query(warehouse_session, select(func.count()).select_from(Submission))[0][0]
        == 0
    )
    assert before == {path: file_sha256(path) for path in before}


@pytest.mark.parametrize("limit", ["MAX_SUBMISSIONS", "MAX_CODE_BYTES"])
def test_limits_preflight_before_any_write(
    openr1, warehouse_session, monkeypatch, limit
):
    monkeypatch.setattr(service, limit, 1)
    with pytest.raises(WarehouseInputError, match="D1.14"):
        service.run_ingest(warehouse_session, openr1)
    assert (
        query(warehouse_session, select(func.count()).select_from(Submission))[0][0]
        == 0
    )
    manifest = json.loads(next(openr1.manifests_dir.glob("*.json")).read_text())
    assert manifest["status"] == "failed" and manifest["committed_rows"] == 0


def test_failure_inside_batch_rolls_back_all_entities(
    openr1, warehouse_session, monkeypatch
):
    original = warehouse_session.execute

    def fail_on_submission(statement, *args, **kwargs):
        if getattr(getattr(statement, "table", None), "name", None) == "submission":
            raise RuntimeError("injected failure after learners")
        return original(statement, *args, **kwargs)

    monkeypatch.setattr(warehouse_session, "execute", fail_on_submission)
    with pytest.raises(RuntimeError, match="injected"):
        service.run_ingest(warehouse_session, openr1)
    monkeypatch.setattr(warehouse_session, "execute", original)
    for model in (Problem, Learner, Submission):
        assert (
            query(warehouse_session, select(func.count()).select_from(model))[0][0] == 0
        )


def test_later_batch_failure_preserves_prior_committed_batch(
    openr1, warehouse_session, monkeypatch
):
    original = service.insert_batch
    calls = 0

    def fail_second(session, problems, rows):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("second batch")
        return original(session, problems, rows)

    monkeypatch.setattr(service, "insert_batch", fail_second)
    with pytest.raises(RuntimeError, match="second batch"):
        service.run_ingest(warehouse_session, openr1)
    assert (
        query(warehouse_session, select(func.count()).select_from(Submission))[0][0]
        == 2
    )
    manifest = json.loads(next(openr1.manifests_dir.glob("*.json")).read_text())
    assert manifest["committed_rows"] == 2 and manifest["status"] == "failed"


def test_existing_data_never_overwritten(openr1, warehouse_session):
    service.run_ingest(warehouse_session, openr1)
    with repository.UnitOfWork(warehouse_session):
        warehouse_session.execute(
            text("UPDATE submission SET code='preserve' WHERE id='codeforces:101'")
        )
    with pytest.raises(WarehouseInputError, match="no overwrite"):
        service.run_ingest(warehouse_session, openr1)
    assert (
        query(
            warehouse_session,
            select(Submission.code).where(Submission.id == "codeforces:101"),
        )[0][0]
        == "preserve"
    )


def test_adapter_protocol_and_missing_subset(openr1):
    with duckdb.connect() as con:
        adapter = OpenR1Adapter(
            con,
            discover(openr1.raw_dir),
            read_language_map(openr1.language_map),
            read_status_map(openr1.status_map, "CODEFORCES"),
        )
        adapter.prepare_problem("codeforces-1A")
        assert adapter.ignored_language_count() == 0
        assert (
            sum(
                len(batch)
                for batch in adapter.iter_submission_batches("codeforces-1A", 2)
            )
            == 5
        )
    path = (
        openr1.raw_dir / "codeforces-submissions/selected_incorrect/train-00000.parquet"
    )
    path.unlink()
    with pytest.raises(WarehouseInputError, match="selected_incorrect"):
        discover(openr1.raw_dir)


def test_outputs_cannot_be_inside_raw(openr1, warehouse_session):
    with pytest.raises(WarehouseInputError, match="outside the raw"):
        service.run_ingest(
            warehouse_session, replace(openr1, manifests_dir=openr1.raw_dir / "output")
        )


def test_invalid_utf8_in_parquet_is_rejected_without_replacement(
    openr1, warehouse_session
):
    path = (
        openr1.raw_dir / "codeforces-submissions/selected_incorrect/train-00000.parquet"
    )
    with duckdb.connect() as con:
        con.read_parquet(str(path)).create_view("raw")
        con.execute(
            "CREATE TABLE bad AS SELECT * REPLACE (encode(source) AS source) FROM raw"
        )
        con.execute("UPDATE bad SET source=? WHERE submission_id='201'", [b"\xff\xfe"])
        con.execute("COPY bad TO ? (FORMAT PARQUET)", [str(path)])
    result = service.run_ingest(warehouse_session, openr1)
    assert result["rejected_by_reason"]["decode_error"] == 1
    assert result["eligible_rows"] == 3
    assert (
        query(
            warehouse_session,
            select(Submission.id).where(Submission.id == "codeforces:201"),
        )
        == []
    )


def test_original_code_column_counted_in_manifest(openr1, warehouse_session):
    path = (
        openr1.raw_dir / "codeforces-submissions/selected_accepted/train-00000.parquet"
    )
    with duckdb.connect() as con:
        con.read_parquet(str(path)).create_view("raw")
        con.execute(
            "CREATE TABLE changed AS SELECT * EXCLUDE(og_source), og_source AS original_code FROM raw"
        )
        con.execute("COPY changed TO ? (FORMAT PARQUET)", [str(path)])
    result = service.run_ingest(warehouse_session, openr1)
    assert result["code_fields"] == {"original_code": 2, "source": 2}
    assert (
        query(
            warehouse_session,
            select(Submission.code).where(Submission.id == "codeforces:101"),
        )[0][0]
        == 'print("é")'
    )


def test_late_preflight_identity_conflict_prevents_all_writes(
    openr1, warehouse_session
):
    with repository.UnitOfWork(warehouse_session):
        warehouse_session.add(
            Learner(
                id="codeforces:anon:202",
                source=SourcePlatform.CODENET,
                sourceUserId="existing",
            )
        )
    with pytest.raises(WarehouseInputError, match="learner differs"):
        service.run_ingest(warehouse_session, openr1)
    assert (
        query(warehouse_session, select(func.count()).select_from(Submission))[0][0]
        == 0
    )
    assert (
        query(warehouse_session, select(func.count()).select_from(Problem))[0][0] == 0
    )
    assert query(warehouse_session, select(Learner.sourceUserId))[0][0] == "existing"


def test_changed_input_after_preflight_prevents_writes(
    openr1, warehouse_session, monkeypatch
):
    original = service.hashes
    calls = 0

    def changed(options, files):
        nonlocal calls
        calls += 1
        result = original(options, files)
        if calls > 1:
            result["changed"] = "hash"
        return result

    monkeypatch.setattr(service, "hashes", changed)
    with pytest.raises(WarehouseInputError, match="changed during preflight"):
        service.run_ingest(warehouse_session, openr1)
    assert (
        query(warehouse_session, select(func.count()).select_from(Submission))[0][0]
        == 0
    )


def test_cli_precheck_and_dry_run(openr1, warehouse_session, app, monkeypatch, capsys):
    from types import SimpleNamespace

    from app.warehouse.openr1 import cli

    monkeypatch.setattr(cli, "db", SimpleNamespace(session=warehouse_session))
    runner = app.test_cli_runner()
    result = runner.invoke(
        args=["warehouse", "check-openr1", "--raw-dir", str(openr1.raw_dir)]
    )
    assert result.exit_code == 0, result.output
    assert '"problem": 0' in result.output and '"submission": 0' in result.output
    assert '"rows": 4' in result.output
    assert '"programmingLanguage": "Rust"' in result.output
    assert '"selected_incorrect"' in result.output
    result = runner.invoke(
        args=[
            "warehouse",
            "load-openr1",
            "--raw-dir",
            str(openr1.raw_dir),
            "--git-sha",
            "a" * 40,
            "--manifests-dir",
            str(openr1.manifests_dir),
            "--spill-dir",
            str(openr1.spill_dir),
            "--dry-run",
        ]
    )
    assert result.exit_code == 0, result.output
    assert "PREFLIGHT submissions=4" in result.output
    service.run_ingest(warehouse_session, openr1)
    result = runner.invoke(
        args=["warehouse", "check-openr1", "--raw-dir", str(openr1.raw_dir)]
    )
    assert result.exit_code != 0
    assert '"submission": 4' in result.output
    assert "stop PR 1" in result.output


def test_mapping_table_rejects_duplicate_and_invalid_rows(openr1, tmp_path):
    path = tmp_path / "languages.csv"
    path.write_text(
        "source,language_raw,language\nCODEFORCES,Python 2,PYTHON\nCODEFORCES,Python 2,PYTHON\n",
        encoding="utf-8",
    )
    with pytest.raises(WarehouseInputError, match="duplicate"):
        read_language_map(path)
    path.write_text("wrong\n", encoding="utf-8")
    with pytest.raises(WarehouseInputError, match="required columns"):
        read_language_map(path)


def test_fixture_acceptance_log(openr1, warehouse_session):
    """Emit reproducible evidence with the small fixture, never real raw counts."""
    result = service.run_ingest(warehouse_session, openr1)
    assert all(group["match"] for group in result["groups"])
    print(
        "FIXTURE_ONLY acceptance: source=6 eligible=4 rejected=2 problems=1 code_bytes=41"
    )
    assert result["code_bytes"] == 41


@pytest.mark.parametrize(
    "columns,preferred",
    [
        (("source", "original_code", "og_source"), "og_source"),
        (("source", "original_code"), "original_code"),
        (("source",), "source"),
    ],
)
def test_code_column_priority_from_each_file_schema(
    openr1, warehouse_session, columns, preferred
):
    path = (
        openr1.raw_dir / "codeforces-submissions/selected_accepted/train-00000.parquet"
    )
    with duckdb.connect() as con:
        con.read_parquet(str(path)).create_view("raw")
        expressions = ", ".join(f"'from {name}' AS {name}" for name in columns)
        con.execute(
            f"CREATE TABLE changed AS SELECT * EXCLUDE(source, og_source), {expressions} FROM raw"
        )
        con.execute("COPY changed TO ? (FORMAT PARQUET)", [str(path)])
    result = service.run_ingest(warehouse_session, openr1)
    expected = {preferred: 2, "source": 2} if preferred != "source" else {"source": 4}
    assert result["code_fields"] == expected
    assert (
        query(
            warehouse_session,
            select(Submission.code).where(Submission.id == "codeforces:101"),
        )[0][0]
        == f"from {preferred}"
    )


def test_null_preferred_column_does_not_fall_back_to_modified_code(
    openr1, warehouse_session
):
    path = (
        openr1.raw_dir / "codeforces-submissions/selected_accepted/train-00000.parquet"
    )
    with duckdb.connect() as con:
        con.read_parquet(str(path)).create_view("raw")
        con.execute(
            "CREATE TABLE changed AS SELECT *, 'fallback' AS original_code FROM raw"
        )
        con.execute("UPDATE changed SET og_source=NULL WHERE submission_id='101'")
        con.execute("COPY changed TO ? (FORMAT PARQUET)", [str(path)])
    result = service.run_ingest(warehouse_session, openr1)
    assert result["rejected_by_reason"]["missing_code"] == 1
    assert result["code_fields"] == {"og_source": 1, "source": 2}
    assert (
        query(
            warehouse_session,
            select(Submission.id).where(Submission.id == "codeforces:101"),
        )
        == []
    )


def test_different_code_columns_in_files_of_same_subset(openr1, warehouse_session):
    directory = openr1.raw_dir / "codeforces-submissions/selected_accepted"
    with duckdb.connect() as con:
        con.read_parquet(str(directory / "train-00000.parquet")).create_view("raw")
        con.execute(
            "CREATE TABLE extra AS SELECT * EXCLUDE(og_source) REPLACE('105' AS submission_id), 'original' AS original_code FROM raw WHERE submission_id='101'"
        )
        con.execute(
            "COPY extra TO ? (FORMAT PARQUET)", [str(directory / "train-00001.parquet")]
        )
    result = service.run_ingest(warehouse_session, openr1)
    assert result["code_fields"] == {"og_source": 2, "original_code": 1, "source": 2}
    assert (
        query(
            warehouse_session,
            select(Submission.code).where(Submission.id == "codeforces:105"),
        )[0][0]
        == "original"
    )


@pytest.mark.parametrize("dry_run", [False, True])
def test_unknown_languages_stop_entire_preflight_with_counts(
    openr1, warehouse_session, capsys, dry_run
):
    files = discover(openr1.raw_dir)
    for subset in ("selected_accepted", "selected_incorrect"):
        path = files[subset][0]
        with duckdb.connect() as con:
            con.read_parquet(str(path)).create_view("raw")
            con.execute("CREATE TABLE changed AS SELECT * FROM raw")
            con.execute(
                'UPDATE changed SET "programmingLanguage"=? WHERE submission_id=?',
                ["Mystery language", "104" if subset == "selected_accepted" else "202"],
            )
            con.execute("COPY changed TO ? (FORMAT PARQUET)", [str(path)])
    with pytest.raises(WarehouseInputError, match="unknown_language=2"):
        service.run_ingest(warehouse_session, replace(openr1, dry_run=dry_run))
    output = capsys.readouterr().out
    assert "UNKNOWN_LANGUAGES" in output and "Mystery language" in output
    manifest = json.loads(next(openr1.manifests_dir.glob("*.json")).read_text())
    assert manifest["status"] == "failed" and manifest["committed_rows"] == 0
    assert manifest["rejected_by_reason"]["unknown_language"] == 2
    assert manifest["unknown_languages"] == [
        {
            "subset": "selected_accepted",
            "programmingLanguage": "Mystery language",
            "count": 1,
        },
        {
            "subset": "selected_incorrect",
            "programmingLanguage": "Mystery language",
            "count": 1,
        },
    ]
    for model in (Problem, Learner, Submission):
        assert (
            query(warehouse_session, select(func.count()).select_from(model))[0][0] == 0
        )


def test_ignore_is_out_of_scope_not_unknown(openr1):
    languages = read_language_map(openr1.language_map)
    assert languages["Rust"] == "IGNORE"
    row = {"programmingLanguage": "Rust"}
    assert map_submission(row, languages, {}).reasons == ["out_of_scope_language"]
    assert map_submission(
        {"programmingLanguage": "Not in seed"}, languages, {}
    ).reasons == ["unknown_language"]
    assert map_submission({"programmingLanguage": None}, languages, {}).reasons == [
        "unknown_language"
    ]


def test_language_inventory_counts_all_files_and_null(
    openr1, warehouse_session, app, monkeypatch
):
    from types import SimpleNamespace

    from app.warehouse.openr1 import cli

    directory = openr1.raw_dir / "codeforces-submissions/selected_accepted"
    with duckdb.connect() as con:
        con.execute('CREATE TABLE languages ("programmingLanguage" VARCHAR)')
        con.execute(
            "INSERT INTO languages VALUES ('Rust'), ('Rust'), (NULL), ('Mystery language')"
        )
        con.execute(
            "COPY languages TO ? (FORMAT PARQUET)",
            [str(directory / "train-00001.parquet")],
        )
    counts = language_counts(openr1.raw_dir)
    actual = {
        (row["subset"], row["programmingLanguage"]): row["count"] for row in counts
    }
    assert actual == {
        ("selected_accepted", "Rust"): 3,
        ("selected_accepted", "GNU C"): 1,
        ("selected_accepted", "PyPy 2"): 1,
        ("selected_accepted", "Python 3"): 1,
        ("selected_accepted", None): 1,
        ("selected_accepted", "Mystery language"): 1,
        ("selected_incorrect", "Java 11"): 1,
        ("selected_incorrect", "C++17 (GCC 7-32)"): 1,
    }
    monkeypatch.setattr(cli, "db", SimpleNamespace(session=warehouse_session))
    result = app.test_cli_runner().invoke(
        args=["warehouse", "check-openr1", "--raw-dir", str(openr1.raw_dir)]
    )
    assert result.exit_code == 0, result.output
    report = json.loads(result.output[result.output.index("\n") + 1 :])
    assert report["languages"] == counts


@pytest.mark.parametrize("verdict", list(Verdict))
def test_compiles_uses_shared_verdict_rules(openr1, verdict):
    row = {
        "submission_id": "1",
        "canonical_problem_id": "codeforces-1A",
        "programmingLanguage": "Python 3",
        "verdict": "raw",
        "source": "pass",
    }
    result = map_submission(
        row, read_language_map(openr1.language_map), {"raw": verdict}
    )
    assert result.values["compiles"] is source_compiles(verdict)
