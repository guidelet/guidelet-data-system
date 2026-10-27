"""Real PostgreSQL audits, report contents and server-enforced read-only mode."""

import json

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.extensions import db
from app.models.types import Language
from app.models.warehouse import Submission
from app.scoring.audit import audit_indentation
from app.scoring.repository import ScoringRepository


def test_cli_exports_statistics_top10_and_comment_encoding(app, indentation_audit_data, tmp_path, monkeypatch):
    data = indentation_audit_data
    observed = []
    original = ScoringRepository.read_only

    def observe(repository):
        original(repository)
        observed.append(repository.session.scalar(text("SHOW transaction_read_only")))

    monkeypatch.setattr(ScoringRepository, "read_only", observe)
    result = app.test_cli_runner().invoke(args=[
        "scoring-audit-indentation", "--set", data.set_id, "--out", str(tmp_path),
        "--check-encoding", f"{data.identifiers[0]},{data.outside_id}",
        "--check-encoding", "missing-submission",
        "--check-encoding", data.identifiers[14],
        "--check-encoding", data.identifiers[0],
    ])
    assert result.exit_code == 0, result.output
    assert observed == ["on"]
    report = json.loads((tmp_path / "indentation-audit.json").read_text(encoding="utf-8"))
    markdown = (tmp_path / "indentation-audit.md").read_text(encoding="utf-8")
    assert report["eval_set_id"] == data.set_id
    assert report["total_submissions"] == 15
    assert report["affected_submissions"] == 14
    assert report["by_kind"] == {"DEPTH": 13, "MIXED": 1, "UNIT": 1}
    assert report["by_language"] == {
        "CPP": {"total": 13, "affected": 13, "DEPTH": 13, "MIXED": 0, "UNIT": 1},
        "JAVA": {"total": 1, "affected": 1, "DEPTH": 0, "MIXED": 1, "UNIT": 0},
        "PYTHON": {"total": 1, "affected": 0, "DEPTH": 0, "MIXED": 0, "UNIT": 0},
    }
    assert report["structure_diagnostics"] == 0
    assert [entry["submission_id"] for entry in report["top10"]] == [data.identifiers[0], data.identifiers[12], *data.identifiers[1:9]]
    assert report["top10"][0]["affected_lines"] == 2
    assert report["top10"][1]["finding_count"] == 2
    assert report["top10"][1]["affected_lines"] == 1
    assert report["top10"][0]["examples"] == [
        {"line": 3, "text": "  wrong();"}, {"line": 4, "text": "  another();"},
    ]
    assert len(report["submissions"]) == 15
    checks = report["encoding_checks"]
    assert [check["submission_id"] for check in checks] == [
        data.identifiers[0], data.outside_id, "missing-submission", data.identifiers[14],
    ]
    for check in checks[:2]:
        assert check["found"] and check["comment_scan_supported"]
        assert check["question_mark_runs"] == check["replacement_chars"] == 1
        assert len(check["examples"]) == 1
    assert checks[2]["found"] is False
    assert checks[2]["question_mark_runs"] is None
    # Suspicious text in a string literal is not a suspicious comment.
    assert checks[3]["question_mark_runs"] == checks[3]["replacement_chars"] == 0
    assert "| CPP | 13 | 13 | 0 | 1 | 13 |" in markdown
    assert "10 bài" in markdown and "  wrong();" in markdown
    assert "Không tìm thấy submission id" in markdown
    with Session(db.engine) as verification:
        actual = dict(verification.execute(select(Submission.id, Submission.code).where(Submission.id.in_(data.codes))).all())
    assert actual == data.codes


def test_database_rejects_writes_during_audit(app, indentation_audit_data, monkeypatch):
    data = indentation_audit_data

    def attempt_write(repository, identifier):
        repository.session.execute(text('UPDATE submission SET code = code WHERE id = :id'), {"id": data.identifiers[0]})
        pytest.fail("PostgreSQL accepted a write in READ ONLY transaction")

    monkeypatch.setattr(ScoringRepository, "member_ids", attempt_write)
    with Session(db.engine) as session:
        with pytest.raises(DBAPIError) as caught:
            audit_indentation(session, data.set_id)
        assert caught.value.orig.sqlstate == "25006"
        assert not session.in_transaction()  # UoW rolls back on failure.
    with Session(db.engine) as session:
        assert session.get(Submission, data.identifiers[0]).code == data.codes[data.identifiers[0]]


def test_empty_set_has_explicit_zero_report(app, indentation_audit_data, tmp_path):
    result = app.test_cli_runner().invoke(args=[
        "scoring-audit-indentation", "--set", indentation_audit_data.empty_id,
        "--out", str(tmp_path / "nested"),
    ])
    assert result.exit_code == 0, result.output
    report = json.loads((tmp_path / "nested/indentation-audit.json").read_text(encoding="utf-8"))
    assert report["total_submissions"] == report["affected_submissions"] == 0
    assert report["top10"] == report["submissions"] == report["encoding_checks"] == []
    assert report["by_language"] == {}


def test_missing_set_fails_without_writing_report(app, tmp_path):
    result = app.test_cli_runner().invoke(args=[
        "scoring-audit-indentation", "--set", "missing-audit-set", "--out", str(tmp_path / "output"),
    ])
    assert result.exit_code != 0
    assert "Không tìm thấy tập" in result.output
    assert not (tmp_path / "output").exists()


def test_cli_help_documents_read_only_and_encoding_ids(app):
    result = app.test_cli_runner().invoke(args=["scoring-audit-indentation", "--help"])
    assert result.exit_code == 0
    assert "READ ONLY" in result.output
    for option in ("--set", "--out", "--check-encoding"):
        assert option in result.output


@pytest.mark.parametrize("language,code", [
    (Language.C, 'char *s = "?? \ufffd"; // ???\n/* \ufffd */\n'),
    (Language.CPP, 'auto s = "?? \ufffd"; // ???\n/* \ufffd */\n'),
    (Language.JAVA, 'class A { String s = "?? \ufffd"; // ???\n/* \ufffd */\n}\n'),
    (Language.PYTHON, 's = "?? \ufffd" # ???\n# \ufffd\n'),
])
def test_encoding_scans_comments_in_each_supported_language(app, indentation_audit_data, language, code):
    data = indentation_audit_data
    identifier = data.identifiers[0]
    with Session(db.engine) as setup:
        submission = setup.get(Submission, identifier)
        submission.code = code
        submission.originalLanguage = language
        setup.commit()
    with Session(db.engine) as session:
        report = audit_indentation(session, data.set_id, (identifier,))
    check = report.encoding_checks[0]
    assert check.question_mark_runs == check.replacement_chars == 1
    assert [example.line for example in check.examples] == [1, 2]
