"""Problem grouping and successful-save navigation context on PostgreSQL."""

from scoring_helpers import login, score_form, token

from app.scoring.service import ordered_submission_ids, submission_summaries


def test_queue_and_set_list_follow_problem_language_id(problem_queue):
    q = problem_queue
    web = q.web
    for rater in ("hau", "khoi"):
        assert ordered_submission_ids(web.session, web.set_id, rater) == q.expected
        assert [row.submission.id for row in submission_summaries(web.session, web.set_id, rater)] == q.expected
    login(web)
    page = web.client.get(f"/score/{web.set_id}/").get_data(as_text=True)
    positions = [page.index(f'/{identifier}"') for identifier in q.expected]
    assert positions == sorted(positions)


def test_next_and_problem_badge_follow_last_successful_score(problem_queue):
    q = problem_queue
    web = q.web
    login(web)
    for position, identifier in enumerate(q.expected):
        path = f"/score/{web.set_id}/{identifier}"
        page = web.client.get(path).get_data(as_text=True)
        assert ("Đề mới" in page) is (position == len(q.expected) - 1)
        assert 'class="problem-heading"' in page
        assert (q.second_problem if position == len(q.expected) - 1 else q.first_problem) in page
        response = web.client.post(path, data={
            **score_form(freeNotes=""), "action": "next", "csrf_token": token(web.client),
        })
        assert response.status_code == 302
        expected = q.expected[position + 1] if position + 1 < len(q.expected) else ""
        assert response.location.endswith(f"/score/{web.set_id}/{expected}")
    # Reopening the just-scored problem is not a new problem.
    assert "Đề mới" not in web.client.get(f"/score/{web.set_id}/{q.expected[-1]}").get_data(as_text=True)


def test_failed_save_does_not_change_previous_problem(problem_queue):
    q = problem_queue
    web = q.web
    login(web)
    first = f"/score/{web.set_id}/{q.expected[0]}"
    last = f"/score/{web.set_id}/{q.expected[-1]}"
    assert web.client.post(first, data={
        **score_form(), "action": "save", "csrf_token": token(web.client),
    }).status_code == 302
    assert web.client.post(last, data={
        **score_form(B1_level="1", B1_evidence=""), "action": "save", "csrf_token": token(web.client),
    }).status_code == 400
    with web.client.session_transaction() as state:
        assert state["scoring_previous_problem"] == {"set": web.set_id, "problem": q.first_problem}
    assert "Đề mới" in web.client.get(last).get_data(as_text=True)
