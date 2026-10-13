"""Warehouse input checks against the Alembic-built PostgreSQL database."""

from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.types import (
    DataTier,
    Language,
    License,
    SourcePlatform,
    Verdict,
)
from app.models.types import TestCoverage as Coverage
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse_inputs import (
    WarehouseInputError,
    read_problem_ids,
    read_status_map,
    source_compiles,
    validate_git_sha,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("verdict", "expected"),
    [
        (Verdict.AC, True),
        (Verdict.WA, True),
        (Verdict.RTE, True),
        (Verdict.OLE, True),
        (Verdict.TLE, True),
        (Verdict.MLE, True),
        (Verdict.CE, False),
        (Verdict.IE, None),
        (Verdict.ILE, None),
        (Verdict.SKIPPED, None),
    ],
)
def test_source_compiles_persists_in_postgresql(
    db_session, verdict, expected
):
    suffix = verdict.value
    problem_id = f"warehouse-input-test-{suffix}"
    learner_id = f"warehouse-input-test:user-{suffix}"
    submission_id = f"warehouse-input-test:submission-{suffix}"

    db_session.add_all([
        Problem(
            id=problem_id,
            title="Warehouse input test",
            statement="Test statement",
            tier=DataTier.BULK,
            sourcePlatform=SourcePlatform.DIRECT,
            sourceId=problem_id,
            license=License.UNSTATED,
            testCoverage=Coverage.NONE,
        ),
        Learner(
            id=learner_id,
            source=SourcePlatform.DIRECT,
            sourceUserId=learner_id,
        ),
    ])
    db_session.flush()

    db_session.add(Submission(
        id=submission_id,
        learnerId=learner_id,
        problemId=problem_id,
        source=SourcePlatform.DIRECT,
        sourceSubmissionId=submission_id,
        originalLanguage=Language.C,
        code="int main(void) { return 0; }",
        sourceStatus=verdict.value,
        sourceStatusNorm=verdict,
        compiles=source_compiles(verdict),
    ))
    db_session.flush()

    stored = db_session.execute(
        select(
            Submission.sourceStatusNorm,
            Submission.compiles,
        ).where(Submission.id == submission_id)
    ).one()

    assert stored.sourceStatusNorm == verdict
    assert stored.compiles is expected


def test_authoritative_status_map(db_session):
    mappings = read_status_map(ROOT / "seeds" / "status_map.csv")

    assert mappings["Compile Error"] == Verdict.CE
    assert mappings["WA: Presentation Error"] == Verdict.WA
    assert mappings["Query Limit Exceeded"] == Verdict.IE
    assert mappings["Judge Not Available"] == Verdict.IE
    assert mappings["Judge System Error"] == Verdict.IE
    assert "OK" not in mappings
    assert "unknown-status" not in mappings


def test_arbitrary_problem_selection(db_session, tmp_path):
    path = tmp_path / "problems.csv"
    path.write_text(
        "problem_id\np02418\np00001\n",
        encoding="utf-8",
    )

    assert read_problem_ids(path) == ["p02418", "p00001"]


def test_invalid_problem_selection_lists_violations(
    db_session, tmp_path
):
    path = tmp_path / "problems.csv"
    contents = "problem_id\np02418\np02418\n\n p00001\n"
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(WarehouseInputError) as caught:
        read_problem_ids(path)

    assert "duplicate problem_id" in str(caught.value)
    assert "whitespace in problem_id" in str(caught.value)
    assert path.read_text(encoding="utf-8") == contents


def test_status_map_rejects_invalid_and_duplicate_rows(
    db_session, tmp_path
):
    path = tmp_path / "status_map.csv"
    contents = (
        "source,status_raw,verdict\n"
        "CODENET,Accepted,AC\n"
        "CODENET,Accepted,WA\n"
        "CODENET,Unexpected,BAD\n"
    )
    path.write_text(contents, encoding="utf-8")

    with pytest.raises(WarehouseInputError) as caught:
        read_status_map(path)

    assert "duplicate CODENET status" in str(caught.value)
    assert "invalid verdict" in str(caught.value)
    assert path.read_text(encoding="utf-8") == contents


@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "a" * 39,
        "a" * 41,
        "g" * 40,
        " " + "a" * 40,
        "a" * 40 + "\n",
    ],
)
def test_invalid_git_sha_is_rejected(db_session, value):
    with pytest.raises(WarehouseInputError, match="INGEST_GIT_SHA"):
        validate_git_sha(value)


@pytest.mark.parametrize("value", ["a" * 40, "A1" * 20])
def test_full_git_sha_is_preserved(db_session, value):
    assert validate_git_sha(value) == value