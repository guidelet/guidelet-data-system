"""Check CodeNet mapping and persistence on the PostgreSQL test schema."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.warehouse.codenet_mapping import map_submission
from app.models.types import DataTier, Language, License, SourcePlatform, Verdict
from app.models.warehouse import Learner, Problem, Submission


def source_row(**overrides):
    row = {
        "submission_id": "s-mapping-test",
        "problem_id": "p-mapping-test",
        "user_id": "u-mapping-test",
        "language": "C++",
        "original_language": "C++14",
        "status": "Compile Error",
        "accuracy": "",
        "cpu_time": "bad",
        "memory": "0",
        "code_size": "bad",
        "cpu_time_ms": None,
        "memory_kb": 0,
        "code_size_bytes": None,
        "metadata_count": 1,
        "code_count": 1,
        "code": "int main( {",
        "decode_errors": 0,
        "submitted_at": datetime.fromtimestamp(200, UTC),
        "attempt_number": 2,
    }
    row.update(overrides)
    return row


def test_ce_and_cast_failures_persist_without_repair(db_session):
    row = source_row()
    result = map_submission(row, {"Compile Error": Verdict.CE})

    assert result.reasons == []
    assert result.cast_failures == ["cpu_time", "code_size"]
    assert row["cpu_time"] == "bad"
    assert row["code_size"] == "bad"

    db_session.add_all([
        Problem(
            id="codenet-p-mapping-test",
            title="Mapping test",
            statement="Test statement",
            tier=DataTier.BULK,
            sourcePlatform=SourcePlatform.CODENET,
            sourceId="p-mapping-test",
            license=License.CODENET,
        ),
        Learner(
            id="codenet:u-mapping-test",
            source=SourcePlatform.CODENET,
            sourceUserId="u-mapping-test",
        ),
    ])
    db_session.flush()
    db_session.add(Submission(**result.values))
    db_session.flush()

    stored = db_session.execute(
        select(
            Submission.code,
            Submission.originalLanguage,
            Submission.sourceLanguageRaw,
            Submission.sourceStatus,
            Submission.sourceStatusNorm,
            Submission.compiles,
            Submission.cpuTimeMs,
            Submission.memoryKb,
            Submission.codeSizeBytes,
        ).where(Submission.id == "codenet:s-mapping-test")
    ).one()

    assert stored.code == row["code"]
    assert stored.originalLanguage == Language.CPP
    assert stored.sourceLanguageRaw == "C++14"
    assert stored.sourceStatus == "Compile Error"
    assert stored.sourceStatusNorm == Verdict.CE
    assert stored.compiles is False
    assert stored.cpuTimeMs is None
    assert stored.memoryKb == 0
    assert stored.codeSizeBytes is None


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"code_count": 0, "code": None}, "missing_code"),
        ({"code": None}, "decode_error"),
        ({"decode_errors": 1}, "decode_error"),
        ({"code_count": 2}, "duplicate_code"),
        ({"metadata_count": 2}, "duplicate_submission_metadata"),
        ({"status": "unmapped"}, "unknown_status"),
        ({"user_id": None}, "missing_user_id"),
        ({"code": "a\x00b"}, "nul_in_code"),
        ({"accuracy": "1/0"}, "source_total_tests_out_of_range"),
        (
            {"accuracy": "2147483648/1"},
            "source_passed_tests_out_of_range",
        ),
    ],
)
def test_invalid_rows_are_rejected(db_session, overrides, reason):
    row = source_row(**overrides)
    before = row.copy()

    result = map_submission(row, {"Compile Error": Verdict.CE})

    assert result.values is None
    assert reason in result.reasons
    assert row == before


@pytest.mark.parametrize(
    ("accuracy", "passed", "total"),
    [
        (None, None, None),
        ("", None, None),
        ("bad", None, None),
        (" 1/2", None, None),
        ("1/2", 1, 2),
        ("0/2", 0, 2),
    ],
)
def test_accuracy_mapping(db_session, accuracy, passed, total):
    result = map_submission(
        source_row(accuracy=accuracy),
        {"Compile Error": Verdict.CE},
    )

    assert result.reasons == []
    assert result.values["sourcePassedTests"] == passed
    assert result.values["sourceTotalTests"] == total