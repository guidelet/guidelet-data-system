"""Progress rules can be tested with a repository substitute and no database."""

from types import SimpleNamespace

import pytest

from app.scoring import service


@pytest.mark.parametrize("count, record_count, submitted", [
    (0, 0, False), (2, 2, True), (2, 1, False), (1, 2, False),
])
def test_submitted_summary_requires_exact_complete_set(monkeypatch, count, record_count, submitted):
    records = [
        (SimpleNamespace(id=f"record-{n}", correctionOfId=None, submittedAt="already submitted"),
         SimpleNamespace(submissionId=f"submission-{n}"))
        for n in range(record_count)
    ]
    repository = SimpleNamespace(
        sets=lambda: [SimpleNamespace(id="set")],
        member_count=lambda identifier: count,
        records=lambda identifier, rater: records,
    )
    monkeypatch.setattr(service, "ScoringRepository", lambda session: repository)
    summary, = service.set_summaries(object(), "hau")
    assert (summary.count, summary.completed, summary.submitted) == (count, record_count, submitted)
