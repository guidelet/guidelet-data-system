"""PostgreSQL 16 integration tests for export-testgen-codenet CLI."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import duckdb
import pytest
from sqlalchemy import delete, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.extensions import db
from app.models import (
    EvalSet,
    EvalSetMember,
    Learner,
    Problem,
    Submission,
)
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    SourcePlatform,
    Verdict,
)
from app.warehouse.judge_export import (
    TestgenExportOptions,
    run_testgen_codenet_export,
)
from app.warehouse.judge_export.repository import SqlAlchemyExportRepository

SELECTED_PROBLEMS_CSV = Path(__file__).resolve().parents[2] / "seeds" / "selected_problems.csv"

TWELVE_IDS = (
    "p02393",
    "p02396",
    "p02398",
    "p02401",
    "p02408",
    "p02412",
    "p02417",
    "p02418",
    "p02257",
    "p02258",
    "p02268",
    "p02269",
)


def _valid_statement(pid: str) -> str:
    return (
        f"<h1>{pid}</h1>\n"
        f"<p>Solve CodeNet AOJ problem {pid} accurately.</p>\n"
        "<h2>Input</h2><p>Standard input integers.</p>\n"
        "<h2>Output</h2><p>Print the computed result.</p>\n"
    )


def _write_codenet_parquet(path: Path) -> Path:
    with duckdb.connect(":memory:") as con:
        con.execute(
            "CREATE TABLE problem_list (id VARCHAR, time_limit VARCHAR, memory_limit VARCHAR)"
        )
        con.executemany(
            "INSERT INTO problem_list VALUES (?, ?, ?)",
            [(pid, str(1000 + idx), "131072") for idx, pid in enumerate(TWELVE_IDS)],
        )
        con.execute("COPY problem_list TO ? (FORMAT PARQUET)", [str(path)])
    return path


def _write_flags_csv(path: Path, *, include_cf: bool = False) -> Path:
    lines = ["problem_id,interactive,file_io,generated_checker"]
    for pid in TWELVE_IDS:
        lines.append(f"codenet-{pid},false,false,false")
    if include_cf:
        lines.append("codeforces-1A,false,false,false")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def testgen_session(app, transaction_connection):
    connection = transaction_connection
    connection.execute(text("TRUNCATE eval_set, problem, learner, submission CASCADE"))
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()


def test_db_testgen_codenet_export_j11_and_post_j11_counts(testgen_session, tmp_path):
    s = testgen_session
    parquet_path = _write_codenet_parquet(tmp_path / "problem_list.parquet")
    flags_path = _write_flags_csv(tmp_path / "flags.csv", include_cf=True)

    with s.begin():
        s.add_all(
            [
                Problem(
                    id=f"codenet-{pid}",
                    title=f"Title {pid}",
                    statement=_valid_statement(pid),
                    sourcePlatform=SourcePlatform.CODENET,
                    sourceId=pid,
                    license=License.CODENET,
                    tier=DataTier.BULK,
                )
                for pid in TWELVE_IDS
            ]
        )
        s.add(
            Problem(
                id="codeforces-1A",
                title="CF Problem",
                statement=_valid_statement("1A"),
                sourcePlatform=SourcePlatform.CODEFORCES,
                sourceId="1/A",
                license=License.OPENR1_ODC_BY,
                tier=DataTier.BULK,
            )
        )
        s.add_all(
            [
                Learner(id="l-cn", source=SourcePlatform.CODENET, sourceUserId="cn"),
                Learner(id="l-cf", source=SourcePlatform.CODEFORCES, sourceUserId="cf"),
                EvalSet(
                    id="GOLD-v1",
                    role=EvalSetRole.GOLD,
                    parentSetId=None,
                    randomSeed=1,
                    scriptGitSha="a" * 40,
                    manifest={},
                ),
            ]
        )
        s.flush()
        # Shared code rejected via Codeforces < CodeNet cross-source dedup.
        shared = "int dup() { return 1; }\n"
        s.add(
            Submission(
                id="codeforces:cf-dup",
                learnerId="l-cf",
                problemId="codeforces-1A",
                source=SourcePlatform.CODEFORCES,
                sourceSubmissionId="cf-dup",
                originalLanguage=Language.CPP,
                sourceStatusNorm=Verdict.AC,
                code=shared,
            )
        )
        for pid in TWELVE_IDS:
            # p02417 keeps no post-J11 submissions (only C AC + GOLD WA) -> eliminated.
            if pid == "p02417":
                s.add(
                    Submission(
                        id="codenet:p02417-c",
                        learnerId="l-cn",
                        problemId="codenet-p02417",
                        source=SourcePlatform.CODENET,
                        sourceSubmissionId="p02417-c",
                        originalLanguage=Language.C,
                        sourceStatusNorm=Verdict.AC,
                        code="int main() { return 0; }\n",
                    )
                )
                continue
            s.add_all(
                [
                    Submission(
                        id=f"codenet:{pid}-ac",
                        learnerId="l-cn",
                        problemId=f"codenet-{pid}",
                        source=SourcePlatform.CODENET,
                        sourceSubmissionId=f"{pid}-ac",
                        originalLanguage=Language.CPP,
                        sourceStatusNorm=Verdict.AC,
                        code=f"// {pid} ac\nint main() {{ return 0; }}\n",
                    ),
                    Submission(
                        id=f"codenet:{pid}-wa",
                        learnerId="l-cn",
                        problemId=f"codenet-{pid}",
                        source=SourcePlatform.CODENET,
                        sourceSubmissionId=f"{pid}-wa",
                        originalLanguage=Language.PYTHON,
                        sourceStatusNorm=Verdict.WA,
                        code=f"# {pid} wa\nprint(0)\n",
                    ),
                ]
            )
        # Rejected pre-J11 submissions on p02393 must not inflate ac_count / wa_count.
        s.add_all(
            [
                Submission(
                    id="codenet:p02393-dup-ac",
                    learnerId="l-cn",
                    problemId="codenet-p02393",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId="p02393-dup-ac",
                    originalLanguage=Language.CPP,
                    sourceStatusNorm=Verdict.AC,
                    code=shared,
                ),
                Submission(
                    id="codenet:p02393-gold-wa",
                    learnerId="l-cn",
                    problemId="codenet-p02393",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId="p02393-gold-wa",
                    originalLanguage=Language.CPP,
                    sourceStatusNorm=Verdict.WA,
                    code="int g() { return 9; }\n",
                ),
            ]
        )
        s.flush()
        s.add(
            EvalSetMember(
                evalSetId="GOLD-v1",
                submissionId="codenet:p02393-gold-wa",
                langGroup="C_CPP",
                statusGroup="ERR",
                codeSizeTercile=1,
                errorPosition="T1",
            )
        )

    out_dir = tmp_path / "testgen_out"
    manifest = run_testgen_codenet_export(
        s,
        TestgenExportOptions(
            out_dir=out_dir,
            codenet_problem_list=parquet_path,
            problem_flags=flags_path,
            selected_problems=SELECTED_PROBLEMS_CSV,
            batch_size=3,
            git_sha="d" * 40,
        ),
        enforce_read_only=False,
    )

    batch = json.loads((out_dir / "testgen_batch.json").read_text(encoding="utf-8"))
    trial = json.loads((out_dir / "testgen_batch_trial.json").read_text(encoding="utf-8"))
    assert len(batch["problems"]) == 11
    assert "p02417" not in [p["problem_id"] for p in batch["problems"]]
    assert "1/A" not in json.dumps(batch)
    assert [p["problem_id"] for p in trial["problems"]] == [
        "p02257",
        "p02258",
        "p02393",
        "p02396",
        "p02408",
    ]
    with (out_dir / "testgen_problems.csv").open(encoding="utf-8", newline="") as stream:
        rows = {row["problem_id"]: row for row in csv.DictReader(stream)}
    assert rows["p02393"]["ac_count"] == "1"
    assert rows["p02393"]["wa_count"] == "1"
    assert rows["p02393"]["submissions_after_j11"] == "2"
    assert manifest["counts"]["eliminated_codenet_problems"] == [
        {
            "problem_id": "p02417",
            "warehouse_problem_id": "codenet-p02417",
            "eliminated_at_step": "step_3_language",
        }
    ]


@pytest.fixture
def testgen_cli_data(app, tmp_path):
    """Committed isolated records across 12 selected CodeNet problems for CLI test."""
    prefix = f"tgcli-{uuid4().hex[:8]}"
    learner_id = f"{prefix}-learner"
    sub_ids: list[str] = []
    with Session(db.engine) as setup:
        setup.add_all(
            [
                Problem(
                    id=f"codenet-{pid}",
                    title=f"CLI {pid}",
                    statement=_valid_statement(pid),
                    sourcePlatform=SourcePlatform.CODENET,
                    sourceId=pid,
                    license=License.CODENET,
                    tier=DataTier.BULK,
                )
                for pid in TWELVE_IDS
            ]
        )
        setup.add(Learner(id=learner_id, source=SourcePlatform.CODENET, sourceUserId=learner_id))
        setup.flush()
        for pid in TWELVE_IDS:
            sid = f"{prefix}:{pid}"
            sub_ids.append(sid)
            setup.add(
                Submission(
                    id=sid,
                    learnerId=learner_id,
                    problemId=f"codenet-{pid}",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId=sid,
                    originalLanguage=Language.CPP,
                    sourceStatusNorm=Verdict.AC,
                    code=f"int solve_{pid}() {{ return 0; }}\n",
                )
            )
        setup.commit()
    db.session.remove()
    try:
        yield SimpleNamespace(sub_ids=sub_ids)
    finally:
        db.session.remove()
        with Session(db.engine) as cleanup:
            cleanup.execute(delete(Submission).where(Submission.id.in_(sub_ids)))
            cleanup.execute(delete(Learner).where(Learner.id == learner_id))
            cleanup.execute(
                delete(Problem).where(Problem.id.in_([f"codenet-{p}" for p in TWELVE_IDS]))
            )
            cleanup.commit()


def test_cli_export_testgen_codenet_read_only_and_help(
    app, testgen_cli_data, tmp_path, monkeypatch
):
    parquet_path = _write_codenet_parquet(tmp_path / "problem_list.parquet")
    flags_path = _write_flags_csv(tmp_path / "flags.csv")
    observed = []
    original_read_only = SqlAlchemyExportRepository.read_only

    def observe(repository):
        original_read_only(repository)
        observed.append(repository.session.scalar(text("SHOW transaction_read_only")))

    monkeypatch.setattr(SqlAlchemyExportRepository, "read_only", observe)
    out_dir = tmp_path / "cli_out"
    result = app.test_cli_runner().invoke(
        args=[
            "warehouse",
            "export-testgen-codenet",
            "--out-dir",
            str(out_dir),
            "--codenet-problem-list",
            str(parquet_path),
            "--problem-flags",
            str(flags_path),
            "--git-sha",
            "e" * 40,
        ]
    )
    assert result.exit_code == 0, result.output
    assert observed == ["on"]
    assert (out_dir / "testgen_batch.json").is_file()
    assert (out_dir / "testgen_batch_trial.json").is_file()
    assert (out_dir / "testgen_problems.csv").is_file()
    assert (out_dir / "testgen_manifest.json").is_file()

    def attempt_write(repository, mode, eval_set_id, batch_size):
        repository.session.execute(
            text("UPDATE submission SET code = code WHERE id = :id"),
            {"id": testgen_cli_data.sub_ids[0]},
        )
        pytest.fail("PostgreSQL accepted a write inside READ ONLY testgen export transaction")

    monkeypatch.setattr(SqlAlchemyExportRepository, "iter_submission_batches", attempt_write)
    with Session(db.engine) as session:
        with pytest.raises(DBAPIError) as caught:
            run_testgen_codenet_export(
                session,
                TestgenExportOptions(
                    out_dir=tmp_path / "should_fail",
                    codenet_problem_list=parquet_path,
                    problem_flags=flags_path,
                    git_sha="e" * 40,
                ),
            )
        assert caught.value.orig.sqlstate == "25006"
        assert not session.in_transaction()

    help_res = app.test_cli_runner().invoke(
        args=["warehouse", "export-testgen-codenet", "--help"]
    )
    assert help_res.exit_code == 0
    normalized_help = " ".join(help_res.output.split())
    for token in ("--out-dir", "--codenet-problem-list", "--problem-flags", "READ ONLY"):
        assert token in normalized_help

