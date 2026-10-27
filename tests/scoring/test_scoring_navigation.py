import pytest
from scoring_helpers import score_form

from app.scoring.service import (
    ScoringNotFound,
    save_score,
    scoring_navigation,
)


def test_navigation_boundaries_order_progress_and_rater_scope(problem_queue):
    q = problem_queue
    web = q.web
    first = scoring_navigation(web.session, web.set_id, q.expected[0], "hau")
    assert (first.position, first.total, first.completed) == (1, 6, 0)
    assert first.previous_id is None
    assert first.next_id == first.next_unscored_id == q.expected[1]
    last = scoring_navigation(web.session, web.set_id, q.expected[-1], "hau")
    assert last.position == 6 and last.next_id is None
    assert last.previous_id == q.expected[-2]
    assert last.next_unscored_id == q.expected[0]
    for identifier in q.expected:
        save_score(web.session, web.set_id, identifier, "khoi", score_form())
    assert scoring_navigation(web.session, web.set_id, q.expected[0], "hau").completed == 0
    assert scoring_navigation(web.session, web.set_id, q.expected[0], "khoi").next_unscored_id is None
    for identifier in q.expected[:-1]:
        save_score(web.session, web.set_id, identifier, "hau", score_form())
    middle = scoring_navigation(web.session, web.set_id, q.expected[2], "hau")
    assert middle.completed == 5
    assert middle.previous_id == q.expected[1] and middle.next_id == q.expected[3]
    assert middle.next_unscored_id == q.expected[-1]


def test_navigation_rejects_nonmember(web):
    with pytest.raises(ScoringNotFound):
        scoring_navigation(web.session, web.set_id, "missing", "hau")
