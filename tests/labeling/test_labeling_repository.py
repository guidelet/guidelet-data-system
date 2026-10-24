"""Candidate queries preserve warehouse scope and raw chain information."""

from test_gold_sampler import seed_warehouse

from app.labeling.repository import candidate_rows, existing_sets
from app.models.types import Verdict


def test_candidate_repository_filters_problems_without_filtering_verdicts(evalset_session):
    seed_warehouse(evalset_session, per_cell=2)
    rows = candidate_rows(evalset_session, ["codenet-p00000"])
    assert rows
    assert {row.problemId for row in rows} == {"codenet-p00000"}
    assert any(row.sourceStatusNorm == Verdict.IE for row in rows)
    assert all(row.chain_length == 1 for row in rows)
    assert existing_sets(evalset_session, ["missing-set"]) == []
