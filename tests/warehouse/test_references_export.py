"""PostgreSQL integration and CLI validation for references-v1."""

import hashlib
import json
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import create_app
from app.models.label import QualityScore
from app.models.seed import RubricConfig
from app.models.types import (
    DataTier,
    Language,
    License,
    ScorerType,
    SourcePlatform,
    Verdict,
)
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse.judge_export.references_export import (
    ReferencesOptions,
    run_references_export,
)
from app.warehouse.judge_export.references_repository import ReferencesRepository


def _write_selection(path: Path, *ids: str) -> Path:
    path.write_text(
        json.dumps({"selection": [{"id": value} for value in ids]}), encoding="utf-8"
    )
    return path


def _seed(session: Session) -> None:
    cf, cn = SourcePlatform.CODEFORCES, SourcePlatform.CODENET
    for problem_id, source, source_id in [
        ("codeforces-1A", cf, "1/A"),
        ("codeforces-2A", cf, "2/A"),
        ("codeforces-3A", cf, "3/A"),
        ("codenet-p00001", cn, "p00001"),
    ]:
        session.add(
            Problem(
                id=problem_id,
                title=problem_id,
                statement="",
                tier=DataTier.BULK,
                sourcePlatform=source,
                sourceId=source_id,
                license=License.OPENR1_ODC_BY if source == cf else License.CODENET,
            )
        )
    session.add_all(
        [
            Learner(id="cf", source=cf, sourceUserId="cf"),
            Learner(id="cn", source=cn, sourceUserId="cn"),
            RubricConfig(id="references-rubric", levelCount=4),
        ]
    )
    session.flush()
    for sub_id, problem_id, source, verdict, language, code in [
        ("a-unscored", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int a;"),
        ("b-average", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int b;"),
        ("c-tie", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int c;"),
        ("d-duplicate", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int c;"),
        ("e-best", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int e;"),
        ("f-wa", "codeforces-1A", cf, Verdict.WA, Language.CPP, "int f;"),
        ("g-lang", "codeforces-1A", cf, Verdict.AC, Language.C, "int g;"),
        ("h-hint", "codeforces-2A", cf, Verdict.AC, Language.CPP, "int h;"),
        ("i-long", "codeforces-1A", cf, Verdict.AC, Language.CPP, "int i;\n" * 401),
        ("j-codenet", "codenet-p00001", cn, Verdict.AC, Language.PYTHON, "print(1)"),
    ]:
        session.add(
            Submission(
                id=sub_id,
                source=source,
                learnerId="cf" if source == cf else "cn",
                problemId=problem_id,
                sourceSubmissionId=sub_id,
                originalLanguage=language,
                sourceStatusNorm=verdict,
                code=code,
            )
        )
    session.flush()
    for index, (sub_id, total, comparable) in enumerate(
        [
            ("a-unscored", 1.0, False),
            ("b-average", 0.25, True),
            ("b-average", 0.75, True),
            ("c-tie", 0.5, True),
            ("e-best", 0.625, True),
            ("j-codenet", None, True),
        ]
    ):
        session.add(
            QualityScore(
                id=f"references-score-{index}",
                submissionId=sub_id,
                scorerType=ScorerType.HUMAN,
                scorerId=f"scorer-{index}",
                rubricConfigId="references-rubric",
                weightedTotal=total,
                comparable=comparable,
            )
        )


def test_export_references_db(transaction_connection, tmp_path):
    transaction_connection.execute(
        text("TRUNCATE problem, submission, learner CASCADE")
    )
    codegen = _write_selection(tmp_path / "codegen.json", "1/A", "3/A", "99/A")
    hint = _write_selection(tmp_path / "hint.json", "2/A", "98/A")
    out = tmp_path / "refs.jsonl"
    options = ReferencesOptions(
        out, codegen, hint, per_problem=3, batch_size=2, git_sha="a" * 40
    )
    with Session(
        bind=transaction_connection, join_transaction_mode="create_savepoint"
    ) as session:
        with session.begin():
            _seed(session)
        assert run_references_export(session, options, enforce_read_only=False) == 4

    rows = [json.loads(line) for line in out.read_bytes().splitlines()]
    assert all(
        set(row)
        == {
            "problem_id",
            "source",
            "source_submission_id",
            "language",
            "code",
            "quality_tier",
        }
        and row["quality_tier"] is None
        for row in rows
    )
    assert [(row["problem_id"], row["source_submission_id"]) for row in rows] == [
        ("1/A", "e-best"),
        ("1/A", "b-average"),
        ("1/A", "c-tie"),
        ("codenet-p00001", "j-codenet"),
    ]
    manifest = json.loads(out.with_suffix(".jsonl.manifest.json").read_bytes())
    assert manifest["unmatched_problems"] == {
        "eval_codegen": ["99/A"],
        "eval_hint": ["98/A"],
    }
    assert manifest["excluded_eval_hint"] == [
        {"problem_id": "2/A", "warehouse_problem_id": "codeforces-2A"}
    ]
    assert manifest["problem_coverage"] == {
        "zero": 1,
        "partial": 1,
        "full": 1,
        "eval_codegen_zero": ["3/A"],
    }
    assert [(step["input"], step["output"]) for step in manifest["filter_steps"]] == [
        (9, 8),
        (8, 8),
        (8, 7),
        (7, 6),
        (6, 5),
    ]
    assert manifest["human_scored_submissions"] == 3
    assert manifest["row_count"] == len(rows)
    assert manifest["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    for key, path in (("eval_codegen", codegen), ("exclude_problems", hint)):
        assert (
            manifest["inputs"][key]["sha256"]
            == hashlib.sha256(path.read_bytes()).hexdigest()
        )


def test_dedup_keeps_lower_submission_key_before_ranking(
    transaction_connection, tmp_path
):
    transaction_connection.execute(
        text("TRUNCATE problem, submission, learner CASCADE")
    )
    codegen = _write_selection(tmp_path / "codegen.json", "1/A")
    hint = _write_selection(tmp_path / "hint.json", "2/A")
    out = tmp_path / "refs.jsonl"
    options = ReferencesOptions(
        out, codegen, hint, per_problem=1, batch_size=3, git_sha="a" * 40
    )
    with Session(
        bind=transaction_connection, join_transaction_mode="create_savepoint"
    ) as session:
        with session.begin():
            _seed(session)
            for sub_id in ("c-tie", "d-duplicate"):
                session.add(
                    QualityScore(
                        id=f"dedup-score-{sub_id}",
                        submissionId=sub_id,
                        scorerType=ScorerType.HUMAN,
                        scorerId="dedup-scorer",
                        rubricConfigId="references-rubric",
                        weightedTotal=1.0,
                        comparable=True,
                    )
                )
        assert run_references_export(session, options, enforce_read_only=False) == 2

    rows = [json.loads(line) for line in out.read_bytes().splitlines()]
    assert [
        row["source_submission_id"] for row in rows if row["problem_id"] == "1/A"
    ] == ["c-tie"]
    manifest = json.loads(out.with_suffix(".jsonl.manifest.json").read_bytes())
    assert manifest["human_scored_submissions"] == 3


def test_reference_repository_enables_read_only(app):
    from app.extensions import db

    with Session(db.engine) as session, session.begin():
        ReferencesRepository(session).read_only()
        assert session.scalar(text("SHOW transaction_read_only")) == "on"


@pytest.mark.parametrize(
    ("ids", "message"),
    [
        (None, "does not exist"),
        ((), "invalid or empty eval selection"),
        (("1/A", "1/A"), "duplicate problem_id"),
    ],
)
def test_cli_rejects_invalid_selection(tmp_path, monkeypatch, ids, message):
    monkeypatch.setenv("SECRET_KEY", "references-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://unused@localhost/unused")
    flask_app = create_app()
    out, codegen, hint = (
        tmp_path / name for name in ("out.jsonl", "codegen.json", "hint.json")
    )
    if ids is not None:
        _write_selection(codegen, *ids)
    _write_selection(hint, "2/A")
    result = flask_app.test_cli_runner().invoke(
        args=[
            "warehouse",
            "export-references",
            "--out",
            str(out),
            "--eval-codegen",
            str(codegen),
            "--exclude-problems",
            str(hint),
        ]
    )
    assert result.exit_code != 0
    assert message in result.output
    assert not out.exists()
