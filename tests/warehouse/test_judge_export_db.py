"""PostgreSQL 16 integration tests for judge bundle export CLI and repository."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import duckdb
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.extensions import db
from app.models import (
    EvalSet,
    EvalSetMember,
    Learner,
    NormalizationJournal,
    Problem,
    Submission,
)
from app.models.types import DataTier, EvalSetRole, Language, License, SourcePlatform
from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.doubled_newlines import preview_doubled_lf
from app.warehouse.judge_export import (
    ExportOptions,
    ExportValidationError,
    FlagSourceError,
)
from app.warehouse.judge_export.models import JudgeBundleItem
from app.warehouse.judge_export.repository import SqlAlchemyExportRepository
from app.warehouse.judge_export.service import run_export


@pytest.fixture
def export_session(app, transaction_connection):
    connection = transaction_connection
    connection.execute(text("TRUNCATE eval_set, problem, learner, submission CASCADE"))
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()


def _write_openr1_flags_parquet(raw_dir: Path, rows: list[tuple]) -> None:
    data_dir = raw_dir / "codeforces" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(":memory:") as con:
        con.execute(
            """
            CREATE TABLE problems (
                id VARCHAR,
                aliases VARCHAR[],
                contest_id VARCHAR,
                "index" VARCHAR,
                interaction_format VARCHAR,
                input_mode VARCHAR,
                generated_checker VARCHAR
            )
            """
        )
        con.executemany("INSERT INTO problems VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        con.execute(
            "COPY problems TO ? (FORMAT PARQUET)",
            [str(data_dir / "train-00000.parquet")],
        )


def _doubled_cpp() -> str:
    raw = (
        "#include <iostream>\n"
        "typedef long long ll;\n"
        "int main() {\n"
        "  int x = 1;\n"
        "  int y = 2;\n"
        "  int z = 3;\n"
        "  int a = 4;\n"
        "  int b = 5;\n"
        "  int c = 6;\n"
        "  std::cout << x + y + z + a + b + c;\n"
        "  return 0;\n"
        "}\n"
    )
    return raw.replace("\n", "\n\n")


def test_db_bulk_export_batches_journal_dedup_and_eval_set_exclusions(
    export_session, tmp_path
):
    s = export_session
    raw_dir = tmp_path / "openr1_raw"
    _write_openr1_flags_parquet(
        raw_dir,
        [
            ("1/A", [], "1", "A", "", "stdio", ""),
            ("2/A", [], "2", "A", "interactive", "stdio", ""),
            ("3/A", [], "3", "A", "", "file", ""),
            ("4/A", [], "4", "A", "", "stdio", "def check(): pass"),
        ],
    )
    flags_csv = tmp_path / "codenet_flags.csv"
    flags_csv.write_text(
        "problem_id,interactive,file_io,generated_checker\n"
        "codenet-p1,false,false,false\n",
        encoding="utf-8",
    )

    doubled_src = _doubled_cpp()
    already_journaled_code = "\n" * 20
    exact_400 = "\n".join(f"int v{i} = {i};" for i in range(400)) + "\n\n"
    over_400 = "\n".join(f"int v{i} = {i};" for i in range(401)) + "\n"
    crlf_dup = "int solve() {\r\n  return 7;\r\n}\r\n"
    lf_dup = "int solve() {\n  return 7;\n}\n"

    with s.begin():
        s.add_all(
            [
                Problem(
                    id="codeforces-1A",
                    title="CF Clean",
                    statement="CF statement",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId="1/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Problem(
                    id="codeforces-2A",
                    title="CF Interactive",
                    statement="Interactive statement",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId="2/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Problem(
                    id="codeforces-3A",
                    title="CF FileIO",
                    statement="File statement",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId="3/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Problem(
                    id="codeforces-4A",
                    title="CF Checker",
                    statement="Checker statement",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId="4/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Problem(
                    id="codenet-p1",
                    title="CodeNet Clean",
                    statement="CodeNet statement",
                    sourcePlatform=SourcePlatform.CODENET,
                    sourceId="p1",
                    license=License.CODENET,
                    tier=DataTier.BULK,
                ),
                Learner(id="l-cf", source=SourcePlatform.CODEFORCES, sourceUserId="cf"),
                Learner(id="l-cn", source=SourcePlatform.CODENET, sourceUserId="cn"),
                EvalSet(
                    id="GOLD-v2",
                    role=EvalSetRole.GOLD,
                    parentSetId=None,
                    randomSeed=1,
                    scriptGitSha="a" * 40,
                    manifest={},
                ),
            ]
        )
        s.flush()
        s.add(
            EvalSet(
                id="CAL-A-v1",
                role=EvalSetRole.CALA,
                parentSetId="GOLD-v2",
                randomSeed=1,
                scriptGitSha="a" * 40,
                manifest={},
            )
        )
        s.flush()
        s.add_all(
            [
                Submission(
                    id="codeforces:cf-01-inter",
                    learnerId="l-cf",
                    problemId="codeforces-2A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-01-inter",
                    originalLanguage=Language.CPP,
                    code="int main() {}\n",
                ),
                Submission(
                    id="codeforces:cf-02-file",
                    learnerId="l-cf",
                    problemId="codeforces-3A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-02-file",
                    originalLanguage=Language.CPP,
                    code="int a;\n",
                ),
                Submission(
                    id="codeforces:cf-03-chk",
                    learnerId="l-cf",
                    problemId="codeforces-4A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-03-chk",
                    originalLanguage=Language.CPP,
                    code="int b;\n",
                ),
                Submission(
                    id="codeforces:cf-04-c",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-04-c",
                    originalLanguage=Language.C,
                    code="int main() { return 0; }\n",
                ),
                Submission(
                    id="codeforces:cf-05-over400",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-05-over400",
                    originalLanguage=Language.CPP,
                    code=over_400,
                ),
                Submission(
                    id="codeforces:cf-06-400",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-06-400",
                    originalLanguage=Language.CPP,
                    code=exact_400,
                ),
                Submission(
                    id="codeforces:cf-07-repaired",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-07-repaired",
                    originalLanguage=Language.CPP,
                    code=doubled_src,
                ),
                Submission(
                    id="codeforces:cf-08-journaled",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-08-journaled",
                    originalLanguage=Language.PYTHON,
                    code=already_journaled_code,
                ),
                Submission(
                    id="codeforces:cf-09-dup-winner",
                    learnerId="l-cf",
                    problemId="codeforces-1A",
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId="cf-09-dup-winner",
                    originalLanguage=Language.CPP,
                    code=crlf_dup,
                ),
                Submission(
                    id="codenet:cn-01-dup-loser",
                    learnerId="l-cn",
                    problemId="codenet-p1",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId="cn-01-dup-loser",
                    originalLanguage=Language.CPP,
                    code=lf_dup,
                ),
                Submission(
                    id="codenet:cn-02-cala",
                    learnerId="l-cn",
                    problemId="codenet-p1",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId="cn-02-cala",
                    originalLanguage=Language.JAVA,
                    code="class X {}\n",
                ),
            ]
        )
        s.flush()
        s.add(
            NormalizationJournal(
                submissionId="codeforces:cf-08-journaled",
                rule=DOUBLED_LF_RULE,
                sha256Before="0" * 64,
                sha256After=hashlib.sha256(already_journaled_code.encode("utf-8")).hexdigest(),
                originalCode="\n" * 40,
                originalCodeSizeBytes=40,
                pendingReview=[],
            )
        )
        s.add(
            EvalSetMember(
                evalSetId="CAL-A-v1",
                submissionId="codenet:cn-02-cala",
                langGroup="JAVA",
                statusGroup="AC",
                codeSizeTercile=1,
                errorPosition="T1",
            )
        )

    out = tmp_path / "bulk.jsonl"
    manifest = run_export(
        s,
        ExportOptions(
            mode="bulk",
            out=out,
            batch_size=2,
            git_sha="c" * 40,
            openr1_raw=raw_dir,
            problem_flags=flags_csv,
        ),
        enforce_read_only=False,
    )

    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert [
        (r["source"], r["source_submission_id"]) for r in rows
    ] == [
        ("CODEFORCES", "cf-06-400"),
        ("CODEFORCES", "cf-07-repaired"),
        ("CODEFORCES", "cf-08-journaled"),
        ("CODEFORCES", "cf-09-dup-winner"),
    ]
    for r in rows:
        JudgeBundleItem.model_validate(r)

    assert rows[1]["code"] == preview_doubled_lf(doubled_src)
    assert rows[1]["template_candidates"] == [
        {"start": 2, "end": 2, "reason": "Macro hoặc bí danh kiểu trước phần giải"}
    ]
    # Journaled row must NOT be double-repaired!
    assert rows[2]["code"] == already_journaled_code
    assert manifest["counts"]["repaired_doubled_lf_rows"] == 1
    assert manifest["counts"]["already_journaled_rows"] == 1
    assert manifest["counts"]["steps"][2]["rejected_by_reason"] == {"unsupported_language:C": 1}
    assert manifest["counts"]["steps"][3]["rejected_by_reason"] == {
        "exceeds_400_non_empty_lines": 1
    }
    assert manifest["counts"]["steps"][4]["rejected"] == 1
    assert manifest["counts"]["steps"][5]["rejected"] == 1


def test_db_measure_cal_c_v1_exact_40_and_fails_on_39(export_session, tmp_path):
    s = export_session
    with s.begin():
        s.add_all(
            [
                Problem(
                    id="codenet-p1",
                    title="P1",
                    statement="S1",
                    sourcePlatform=SourcePlatform.CODENET,
                    sourceId="p1",
                    license=License.CODENET,
                    tier=DataTier.BULK,
                ),
                Problem(
                    id="codeforces-1A",
                    title="CF1",
                    statement="S2",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId="1/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Learner(id="l-cn", source=SourcePlatform.CODENET, sourceUserId="cn"),
                Learner(id="l-cf", source=SourcePlatform.CODEFORCES, sourceUserId="cf"),
                EvalSet(
                    id="GOLD-v2",
                    role=EvalSetRole.GOLD,
                    parentSetId=None,
                    randomSeed=1,
                    scriptGitSha="a" * 40,
                    manifest={},
                ),
            ]
        )
        s.flush()
        s.add(
            EvalSet(
                id="CAL-C-v1",
                role=EvalSetRole.CALC,
                parentSetId="GOLD-v2",
                randomSeed=1,
                scriptGitSha="a" * 40,
                manifest={},
            )
        )
        s.flush()
        for idx in range(40):
            is_cn = idx < 20
            sid = f"m-{idx:02d}"
            lang = Language.C if idx == 0 else Language.CPP
            s.add(
                Submission(
                    id=f"{'cn' if is_cn else 'cf'}:{sid}",
                    learnerId="l-cn" if is_cn else "l-cf",
                    problemId="codenet-p1" if is_cn else "codeforces-1A",
                    source=SourcePlatform.CODENET if is_cn else SourcePlatform.CODEFORCES,
                    sourceSubmissionId=sid,
                    originalLanguage=lang,
                    code="int k = 1;\n",  # identical hashes preserved in measure
                )
            )
            s.flush()
            s.add(
                EvalSetMember(
                    evalSetId="CAL-C-v1",
                    submissionId=f"{'cn' if is_cn else 'cf'}:{sid}",
                    langGroup="C_CPP",
                    statusGroup="AC",
                    codeSizeTercile=1,
                    errorPosition="T1",
                    round=1 if idx < 20 else 2,
                )
            )

    out_40 = tmp_path / "cal_c.jsonl"
    manifest = run_export(
        s,
        ExportOptions(
            mode="measure",
            eval_set="CAL-C-v1",
            out=out_40,
            batch_size=7,
            git_sha="d" * 40,
        ),
        enforce_read_only=False,
    )
    assert manifest["output"]["final_rows"] == 40
    assert manifest["counts"]["by_language"] == {"C": 1, "CPP": 39}
    assert manifest["counts"]["by_source"] == {"CODEFORCES": 20, "CODENET": 20}

    # Removing one member causes CAL-C-v1 validation error and leaves no outputs.
    with s.begin():
        member = s.scalar(
            select(EvalSetMember).where(
                EvalSetMember.evalSetId == "CAL-C-v1",
                EvalSetMember.submissionId == "cf:m-39",
            )
        )
        s.delete(member)

    out_39 = tmp_path / "cal_c_39.jsonl"
    with pytest.raises(ExportValidationError, match="exactly 40 rows, got 39"):
        run_export(
            s,
            ExportOptions(
                mode="measure",
                eval_set="CAL-C-v1",
                out=out_39,
                git_sha="d" * 40,
            ),
            enforce_read_only=False,
        )
    assert not out_39.exists()


def test_db_bulk_fails_loudly_without_flag_sources(export_session, tmp_path):
    s = export_session
    with s.begin():
        s.add(
            Problem(
                id="codenet-p1",
                title="P1",
                statement="S1",
                sourcePlatform=SourcePlatform.CODENET,
                sourceId="p1",
                license=License.CODENET,
                tier=DataTier.BULK,
            )
        )
        s.add(Learner(id="l-cn", source=SourcePlatform.CODENET, sourceUserId="cn"))
        s.flush()
        s.add(
            Submission(
                id="codenet:s1",
                learnerId="l-cn",
                problemId="codenet-p1",
                source=SourcePlatform.CODENET,
                sourceSubmissionId="s1",
                originalLanguage=Language.CPP,
                code="int main() {}\n",
            )
        )

    out = tmp_path / "blocked.jsonl"
    with pytest.raises(FlagSourceError, match="Missing step-2 flag sources"):
        run_export(
            s,
            ExportOptions(mode="bulk", out=out, git_sha="e" * 40),
            enforce_read_only=False,
        )
    assert not out.exists()


@pytest.fixture
def export_cli_data(app):
    """Committed isolated records visible inside fresh READ ONLY CLI transactions."""
    prefix = f"judgeexp-{uuid4().hex}"
    set_id = f"{prefix}-set"
    problem_id = f"{prefix}-problem"
    learner_id = f"{prefix}-learner"
    sub_ids = [f"{prefix}-sub-0", f"{prefix}-sub-1"]
    with Session(db.engine) as setup:
        setup.add_all(
            [
                Problem(
                    id=problem_id,
                    title="CLI Test",
                    statement="Task",
                    sourcePlatform=SourcePlatform.CODEFORCES,
                    sourceId=f"{prefix}/A",
                    license=License.OPENR1_ODC_BY,
                    tier=DataTier.BULK,
                ),
                Learner(
                    id=learner_id,
                    source=SourcePlatform.CODEFORCES,
                    sourceUserId=learner_id,
                ),
                EvalSet(
                    id=set_id,
                    role=EvalSetRole.GOLD,
                    parentSetId=None,
                    randomSeed=1,
                    scriptGitSha="test",
                    manifest={},
                ),
            ]
        )
        setup.flush()
        setup.add_all(
            [
                Submission(
                    id=sid,
                    learnerId=learner_id,
                    problemId=problem_id,
                    source=SourcePlatform.CODEFORCES,
                    sourceSubmissionId=sid,
                    originalLanguage=Language.CPP,
                    code="int main() { return 0; }\n",
                )
                for sid in sub_ids
            ]
        )
        setup.flush()
        setup.add_all(
            [
                EvalSetMember(
                    evalSetId=set_id,
                    submissionId=sid,
                    langGroup="C_CPP",
                    statusGroup="AC",
                    codeSizeTercile=1,
                    errorPosition="T1",
                )
                for sid in sub_ids
            ]
        )
        setup.commit()
    db.session.remove()
    try:
        yield SimpleNamespace(set_id=set_id, sub_ids=sub_ids)
    finally:
        db.session.remove()
        with Session(db.engine) as cleanup:
            cleanup.execute(delete(EvalSet).where(EvalSet.id == set_id))
            cleanup.execute(delete(Submission).where(Submission.id.in_(sub_ids)))
            cleanup.execute(delete(Learner).where(Learner.id == learner_id))
            cleanup.execute(delete(Problem).where(Problem.id == problem_id))
            cleanup.commit()


def test_cli_export_runs_in_real_read_only_transaction_and_rejects_writes(
    app, export_cli_data, tmp_path, monkeypatch
):
    observed = []
    original_read_only = SqlAlchemyExportRepository.read_only

    def observe(repository):
        original_read_only(repository)
        observed.append(repository.session.scalar(text("SHOW transaction_read_only")))

    monkeypatch.setattr(SqlAlchemyExportRepository, "read_only", observe)
    out = tmp_path / "cli_measure.jsonl"
    result = app.test_cli_runner().invoke(
        args=[
            "warehouse",
            "export-judge-bundle",
            "--mode",
            "measure",
            "--eval-set",
            export_cli_data.set_id,
            "--out",
            str(out),
            "--git-sha",
            "f" * 40,
        ]
    )
    assert result.exit_code == 0, result.output
    assert observed == ["on"]
    assert len(out.read_text(encoding="utf-8").splitlines()) == 2

    # Missing flag source via CLI fails cleanly with exit_code != 0 and no output file.
    missing_out = tmp_path / "cli_missing_flags.jsonl"
    missing_res = app.test_cli_runner().invoke(
        args=[
            "warehouse",
            "export-judge-bundle",
            "--mode",
            "bulk",
            "--out",
            str(missing_out),
            "--git-sha",
            "f" * 40,
        ]
    )
    assert missing_res.exit_code != 0
    assert "Missing step-2 flag sources" in missing_res.output
    assert not missing_out.exists()

    # PostgreSQL rejects writes inside the READ ONLY export transaction (sqlstate 25006).
    def attempt_write(repository, mode, eval_set_id, batch_size):
        repository.session.execute(
            text("UPDATE submission SET code = code WHERE id = :id"),
            {"id": export_cli_data.sub_ids[0]},
        )
        pytest.fail("PostgreSQL accepted a write inside READ ONLY export transaction")

    monkeypatch.setattr(SqlAlchemyExportRepository, "iter_submission_batches", attempt_write)
    with Session(db.engine) as session:
        with pytest.raises(DBAPIError) as caught:
            run_export(
                session,
                ExportOptions(
                    mode="measure",
                    eval_set=export_cli_data.set_id,
                    out=tmp_path / "should_fail.jsonl",
                    git_sha="f" * 40,
                ),
            )
        assert caught.value.orig.sqlstate == "25006"
        assert not session.in_transaction()


def test_cli_help_documents_modes_and_flags(app):
    result = app.test_cli_runner().invoke(
        args=["warehouse", "export-judge-bundle", "--help"]
    )
    assert result.exit_code == 0
    for token in (
        "--mode",
        "--eval-set",
        "--out",
        "--limit",
        "--openr1-raw",
        "--problem-flags",
        "READ ONLY",
    ):
        assert token in result.output
