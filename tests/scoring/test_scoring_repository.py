"""Direct repository and typed service contracts on the migrated database."""

import pytest
from scoring_helpers import score_form

from app.scoring.repository import ScoringRepository
from app.scoring.schemas import SetSummary, SubmissionSummary
from app.scoring.service import (
    ScoringNotFound,
    find_set,
    save_score,
    score_subject,
    set_summaries,
    submission_summaries,
)


def test_repository_preserves_rater_scope_and_order(web):
    first = save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form(B1_evidence="2,1"))
    save_score(web.session, web.set_id, web.identifiers[0], "khoi", score_form())
    repository = ScoringRepository(web.session)
    records = repository.records(web.set_id, "hau")
    assert [record.id for record, _ in records] == [first.id]
    quality = records[0][1]
    assert quality.scorerId == "hau"
    assert repository.evidence_lines(quality.id, "B1") == [1, 2]
    assert {criterion.criterionId for criterion in repository.criteria(quality.id)} == {"B1", "B2", "B3", "B4"}
    assert repository.member_count(web.set_id) == 2
    assert set(repository.member_ids(web.set_id)) == set(web.identifiers)


def test_summary_services_return_typed_progress(web):
    save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form())
    summary = next(item for item in set_summaries(web.session, "hau") if item.eval_set.id == web.set_id)
    assert isinstance(summary, SetSummary)
    assert (summary.count, summary.completed, summary.submitted) == (2, 1, False)
    rows = submission_summaries(web.session, web.set_id, "hau")
    assert all(isinstance(row, SubmissionSummary) for row in rows)
    assert [row.number for row in rows] == [1, 2]
    assert {row.submission.id for row in rows if row.completed} == {web.identifiers[0]}
    assert not any(row.submitted for row in rows)


def test_missing_membership_raises_domain_error(web):
    with pytest.raises(ScoringNotFound):
        find_set(web.session, "missing-eval-set")
    with pytest.raises(ScoringNotFound):
        score_subject(web.session, web.set_id, "not-a-member")
    subject = score_subject(web.session, web.set_id, web.identifiers[0])
    assert subject.submission.problemId == subject.problem.id
