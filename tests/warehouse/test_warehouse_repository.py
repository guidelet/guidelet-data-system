"""Warehouse identity protection and reconciliation without the CLI."""

from test_codenet_upsert import problem_source, submission_source

from app.models.types import Language
from app.warehouse.codenet_upsert import upsert_batch
from app.warehouse.repository import (
    identity_conflicts,
    problem_identities,
    submission_counts,
)


def test_identity_checks_reject_reassigned_submission(warehouse_session):
    problem, submission = problem_source(), submission_source()
    upsert_batch(warehouse_session, problem, [submission])
    assert identity_conflicts(warehouse_session, [submission]) == set()
    changed = {**submission, "learnerId": "codenet:someone-else"}
    assert identity_conflicts(warehouse_session, [changed]) == {submission["id"]}
    assert [row.id for row in problem_identities(warehouse_session, problem, "p02418")] == [problem["id"]]


def test_reconciliation_reads_original_language_and_status(warehouse_session):
    upsert_batch(warehouse_session, problem_source(), [submission_source()])
    rows = submission_counts(warehouse_session, {"problem_id": "p02418"})
    assert [(row.originalLanguage, row.sourceStatus, row.row_count) for row in rows] == [(Language.CPP, "Accepted", 1)]
