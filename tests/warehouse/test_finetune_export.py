"""Integration coverage for finetune-v1 on PostgreSQL."""

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import create_app
from app.extensions import db
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import QualityScore
from app.models.seed import RubricConfig
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    OracleType,
    ScorerType,
    SourcePlatform,
    Verdict,
)
from app.models.types import TestKind as CaseKind
from app.models.types import TestOrigin as CaseOrigin
from app.models.warehouse import Learner, Problem, Submission
from app.models.warehouse import TestCase as WarehouseCase
from app.models.warehouse import TestResult as WarehouseResult
from app.warehouse.judge_export.finetune_export import (
    FinetuneOptions,
    run_finetune_export,
)
from app.warehouse.judge_export.finetune_repository import FinetuneRepository

STATEMENT = "Task statement.\nInput\nRead a number.\nOutput\nPrint it."


def _inputs(path: Path) -> FinetuneOptions:
    codegen, hint, holdout, flags, out = (
        path / name
        for name in (
            "codegen.json",
            "hint.json",
            "holdout.json",
            "flags.csv",
            "out.jsonl",
        )
    )
    for file, ids in ((codegen, ["1/A", "99/A"]), (hint, ["2/A", "98/A"])):
        file.write_text(
            json.dumps({"selection": [{"id": key} for key in ids]}), encoding="utf-8"
        )
    holdout.write_text(
        json.dumps(
            {
                "problems": [
                    {"problem_id": key} for key in ("p00050", "cf107b", "cf1003c")
                ]
            }
        ),
        encoding="utf-8",
    )
    flags.write_text(
        "problem_id,interactive,file_io,generated_checker\n"
        + "".join(
            f"codenet-p{n:05d},{str(n == 6).lower()},false,false\n" for n in range(1, 7)
        ),
        encoding="utf-8",
    )
    return FinetuneOptions(
        out,
        codegen,
        hint,
        holdout,
        flags,
        max_references=1,
        max_statement_chars=100,
        batch_size=2,
        git_sha="a" * 40,
    )


def _seed_problems(session: Session) -> None:
    cn = SourcePlatform.CODENET
    cf = SourcePlatform.CODEFORCES
    for source, problem_id, upstream_id, statement in [
        (cn, "codenet-p00001", "p00001", STATEMENT),
        (cn, "codenet-p00002", "p00002", "Output\nPrint the number."),
        (cn, "codenet-p00003", "p00003", STATEMENT + "x" * 100),
        (cn, "codenet-p00004", "p00004", STATEMENT),
        (cn, "codenet-p00005", "p00005", STATEMENT),
        (cn, "codenet-p00006", "p00006", STATEMENT),
        (cn, "codenet-p00050", "p00050", STATEMENT),
        (cf, "codeforces-1A", "1/A", STATEMENT),
        (cf, "codeforces-2A", "2/A", STATEMENT),
        (cf, "codeforces-107B", "107/B", STATEMENT),
    ]:
        session.add(
            Problem(
                id=problem_id,
                title=problem_id,
                statement=statement,
                sourcePlatform=source,
                sourceId=upstream_id,
                tier=DataTier.BULK,
                license=License.CODENET if source == cn else License.OPENR1_ODC_BY,
            )
        )
    for learner, source in (("same", cn), ("other", cn), ("cf", cf)):
        session.add(Learner(id=learner, source=source, sourceUserId=learner))
    session.add(RubricConfig(id="finetune-rubric", levelCount=4))
    session.flush()


def _seed_submissions(session: Session) -> None:
    for key, problem_id, learner, verdict in [
        ("wa", "p00001", "same", Verdict.WA),
        ("tle", "p00001", "same", Verdict.TLE),
        ("rte", "p00001", "same", Verdict.RTE),
        ("ce", "p00001", "same", Verdict.CE),
        ("ref-same", "p00001", "same", Verdict.AC),
        ("ref-a", "p00001", "other", Verdict.AC),
        ("ref-b", "p00001", "other", Verdict.AC),
        ("ref-z-duplicate", "p00001", "other", Verdict.AC),
        ("gold", "p00001", "same", Verdict.WA),
        ("cal", "p00001", "same", Verdict.WA),
        ("missing", "p00002", "same", Verdict.WA),
        ("long", "p00003", "same", Verdict.WA),
        ("no-ac", "p00004", "same", Verdict.WA),
        ("only-own-wrong", "p00005", "same", Verdict.WA),
        ("only-own-ac", "p00005", "same", Verdict.AC),
        ("interactive", "p00006", "same", Verdict.WA),
        ("held-codenet", "p00050", "same", Verdict.WA),
        ("held-codegen", "1A", "cf", Verdict.WA),
        ("held-hint", "2A", "cf", Verdict.WA),
        ("held-codeforces", "107B", "cf", Verdict.WA),
    ]:
        source = (
            SourcePlatform.CODEFORCES if learner == "cf" else SourcePlatform.CODENET
        )
        prefix = "codeforces" if learner == "cf" else "codenet"
        code_key = "ref-a" if key == "ref-z-duplicate" else key
        session.add(
            Submission(
                id=key,
                problemId=f"{prefix}-{problem_id}",
                source=source,
                sourceSubmissionId=key,
                learnerId=learner,
                originalLanguage=Language.CPP,
                sourceStatusNorm=verdict,
                code=f"// {code_key}\nint main() {{}}\n",
            )
        )
    session.flush()
    for sub_id, score in (
        ("ref-same", 1.0),
        ("ref-b", 0.875),
        ("ref-a", 0.75),
        ("ref-z-duplicate", 1.0),
    ):
        session.add(
            QualityScore(
                id=f"score-{sub_id}",
                submissionId=sub_id,
                scorerType=ScorerType.HUMAN,
                scorerId="human",
                rubricConfigId="finetune-rubric",
                weightedTotal=score,
                comparable=True,
            )
        )


def _seed_evaluation(session: Session) -> None:
    for set_id, role, parent in (
        ("GOLD-fixture", EvalSetRole.GOLD, None),
        ("CAL-A-fixture", EvalSetRole.CALA, "GOLD-fixture"),
    ):
        session.add(
            EvalSet(
                id=set_id,
                role=role,
                parentSetId=parent,
                randomSeed=1,
                scriptGitSha="a" * 40,
                manifest={},
            )
        )
        session.flush()
    for set_id, sub_id in (("GOLD-fixture", "gold"), ("CAL-A-fixture", "cal")):
        session.add(
            EvalSetMember(
                evalSetId=set_id,
                submissionId=sub_id,
                langGroup="C_CPP",
                statusGroup="ERR",
                codeSizeTercile=1,
                errorPosition="T1",
            )
        )
    for case_id in ("case-2", "case-1", "case-3"):
        session.add(
            WarehouseCase(
                id=case_id,
                problemId="codenet-p00001",
                sourceCaseKey=case_id,
                kind=CaseKind.MAIN,
                input=f"{case_id} input",
                expectedOutput=f"{case_id} output",
                origin=CaseOrigin.IMPORTED,
                oracleType=OracleType.IMPORTED,
            )
        )
    session.flush()
    for case_id, verdict in (
        ("case-3", Verdict.WA),
        ("case-1", Verdict.AC),
        ("case-2", Verdict.WA),
    ):
        session.add(
            WarehouseResult(
                submissionId="wa",
                problemId="codenet-p00001",
                testCaseId=case_id,
                verdict=verdict,
            )
        )


def test_finetune_export_filters_and_manifest(transaction_connection, tmp_path):
    transaction_connection.execute(
        text("TRUNCATE eval_set, problem, submission, learner CASCADE")
    )
    options = _inputs(tmp_path)
    with Session(
        bind=transaction_connection, join_transaction_mode="create_savepoint"
    ) as session:
        with session.begin():
            _seed_problems(session)
            _seed_submissions(session)
            _seed_evaluation(session)
        assert run_finetune_export(session, options, enforce_read_only=False) == 3

    rows = [json.loads(line) for line in options.out.read_bytes().splitlines()]
    assert [
        (row["problem_id"], row["source_submission_id"], row["verdict"]) for row in rows
    ] == [
        ("codenet-p00001", "rte", "RTE"),
        ("codenet-p00001", "tle", "TLE"),
        ("codenet-p00001", "wa", "WA"),
    ]
    for row in rows:
        assert set(row) == {
            "problem_id",
            "source",
            "source_submission_id",
            "language",
            "verdict",
            "code",
            "statement",
            "failing_test",
            "references",
        }
        assert row["statement"] == STATEMENT
        assert row["references"] == [
            {
                "source": "CODENET",
                "source_submission_id": "ref-b",
                "language": "CPP",
                "code": "// ref-b\nint main() {}\n",
            }
        ]
    assert [row["failing_test"] for row in rows] == [
        None,
        None,
        {"input": "case-2 input", "expected_output": "case-2 output"},
    ]

    manifest = json.loads(options.out.with_suffix(".jsonl.manifest.json").read_bytes())
    assert manifest["excluded_problems"] == {
        "eval_codegen": 1,
        "eval_hint": 1,
        "eval_50": 2,
    }
    assert manifest["unmatched_problems"] == {
        "eval_codegen": ["99/A"],
        "eval_hint": ["98/A"],
        "eval_50": ["cf1003c"],
    }
    assert [(step["input"], step["output"]) for step in manifest["filter_steps"]] == [
        (16, 10),
        (10, 10),
        (10, 9),
        (9, 9),
        (9, 9),
        (9, 9),
        (9, 7),
        (7, 6),
        (6, 5),
        (5, 3),
    ]
    assert manifest["row_count"] == 3
    assert manifest["with_failing_test"] == 1
    assert manifest["by_verdict"] == {"WA": 1, "TLE": 1, "RTE": 1}
    assert manifest["by_language"] == {"CPP": 3}
    assert manifest["by_source"] == {"CODENET": 3}
    assert manifest["by_reference_count"] == {"1": 3}
    assert manifest["sha256"] == hashlib.sha256(options.out.read_bytes()).hexdigest()
    for key in ("eval_codegen", "eval_hint", "eval_50", "problem_flags"):
        assert (
            manifest["inputs"][key]["sha256"]
            == hashlib.sha256(getattr(options, key).read_bytes()).hexdigest()
        )


def test_finetune_repository_uses_read_only_repeatable_read(app):
    with Session(db.engine) as session, session.begin():
        FinetuneRepository(session).read_only()
        assert session.scalar(text("SHOW transaction_read_only")) == "on"
        assert session.scalar(text("SHOW transaction_isolation")) == "repeatable read"


@pytest.mark.parametrize(
    ("holdout", "message"),
    [
        (None, "Missing option '--eval-50'"),
        ("", "invalid or empty eval-50"),
        (
            '{"problems":[{"problem_id":"p00050"},{"problem_id":"p00050"}]}',
            "duplicate problem_id",
        ),
    ],
)
def test_finetune_cli_rejects_invalid_eval_50(tmp_path, monkeypatch, holdout, message):
    monkeypatch.setenv("SECRET_KEY", "finetune-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused@localhost/unused")
    options = _inputs(tmp_path)
    args = [
        "warehouse",
        "export-finetune",
        "--out",
        str(options.out),
        "--eval-codegen",
        str(options.eval_codegen),
        "--eval-hint",
        str(options.eval_hint),
        "--problem-flags",
        str(options.problem_flags),
    ]
    if holdout is not None:
        options.eval_50.write_text(holdout, encoding="utf-8")
        args.extend(("--eval-50", str(options.eval_50)))
    result = create_app().test_cli_runner().invoke(args=args)
    assert result.exit_code != 0
    assert message in result.output
    assert not options.out.exists()
