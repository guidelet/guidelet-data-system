from pathlib import Path

import pytest
from scoring_helpers import login, score_form, score_path, token
from sqlalchemy import select
from werkzeug.security import check_password_hash

from app.common.credentials import decode_scorer_users, encode_scorer_users
from app.config import load_config
from app.models.calibration import CalibrationRecord
from app.models.label import CriterionScore
from app.scoring.service import effective_records, save_score, submit_set

ROOT = Path(__file__).resolve().parents[2]














def test_config_decodes_base64url(monkeypatch, web):
    value = encode_scorer_users(web.users)
    monkeypatch.setenv("SCORER_USERS_B64", value)
    assert load_config()["SCORER_USERS"] == web.users
    assert "=" not in value
    assert "$" not in value
    assert ":" not in value


@pytest.mark.parametrize("value", ["", "bad!", "a", "===="])
def test_invalid_config_disables_scoring_only(web, monkeypatch, value):
    monkeypatch.setenv("SCORER_USERS_B64", value)
    users = load_config()["SCORER_USERS"]
    assert users == {}
    monkeypatch.setitem(web.app.config, "SCORER_USERS", users)
    assert web.client.get("/score/login").status_code == 503
    assert web.client.get("/healthz").status_code == 200


def test_password_cli_emits_complete_base64url(web):
    result = web.app.test_cli_runner().invoke(
        args=["scoring", "hash-password"],
        input="new-hau\nnew-hau\nnew-khoi\nnew-khoi\n",
    )
    assert result.exit_code == 0, result.output
    line = next(
        line for line in result.output.splitlines()
        if line.startswith("SCORER_USERS_B64=")
    )
    users = decode_scorer_users(line.split("=", 1)[1])
    assert set(users) == {"hau", "khoi"}
    assert check_password_hash(users["hau"], "new-hau")
    assert check_password_hash(users["khoi"], "new-khoi")
    assert "new-hau" not in result.output
    assert "new-khoi" not in result.output


def test_development_accounts_are_valid():
    line = next(
        line for line in (ROOT / ".env.development").read_text(
            encoding="utf-8"
        ).splitlines()
        if line.startswith("SCORER_USERS_B64=")
    )
    users = decode_scorer_users(line.split("=", 1)[1])
    assert check_password_hash(users["hau"], "dev-only-hau")
    assert check_password_hash(users["khoi"], "dev-only-khoi")


def test_authentication_and_logout(web):
    assert web.client.get("/score/").status_code == 302
    assert web.client.get(score_path(web)).status_code == 302

    response = login(web, password="wrong")
    assert response.status_code == 200
    assert "không đúng" in response.get_data(as_text=True)
    assert web.client.get("/score/").status_code == 302

    assert login(web).status_code == 302
    assert web.client.get("/score/").status_code == 200
    assert web.client.post("/score/logout", data={
        "csrf_token": token(web.client),
    }).status_code == 302
    assert web.client.get("/score/").status_code == 302


def test_all_current_posts_require_csrf(web):
    web.client.get("/score/login")
    assert web.client.post("/score/login", data={
        "username": "hau", "password": "test-hau",
    }).status_code == 400

    login(web)
    assert web.client.post(score_path(web), data={
        "action": "open", "freeNotes": "Notes",
    }).status_code == 400
    assert web.client.post(score_path(web), data={
        "action": "save", **score_form(),
    }).status_code == 400
    assert web.client.post("/score/logout").status_code == 400
    assert effective_records(web.session, web.set_id, "hau") == {}


def test_immediate_rubric_and_saved_score(web):
    login(web)
    response = web.client.get(score_path(web))
    html = response.get_data(as_text=True)
    assert 'name="B1_level"' in html
    assert "R10:" not in html
    assert "PRIVATE_VERDICT_MARKER" not in html
    assert "    print(x)" in html
    assert '<iframe sandbox="allow-scripts" src=' in html
    statement = web.client.get(score_path(web) + '/statement').get_data(as_text=True)
    assert 'allow-same-origin' not in html
    assert "alert('statement')" not in statement
    assert "<script>alert(" not in html

    assert "Barem v1.3" in html
    assert html.count('class="criterion-scope"') == 3
    assert 'class="criterion-notes"' not in html
    assert 'class="compact-barem"' in html
    assert "Nhận xét nhanh" not in html
    assert "Mở barem" not in html
    assert effective_records(web.session, web.set_id, "hau") == {}

    response = web.client.post(score_path(web), data={
        "action": "save",
        "csrf_token": token(web.client),
        **score_form(),
    })
    assert response.status_code == 302
    record, quality = effective_records(
        web.session, web.set_id, "hau"
    )[web.identifiers[0]]
    assert record.freeNotes == "Initial private notes"
    assert 'name="freeNotes"' not in web.client.get(score_path(web)).get_data(as_text=True)
    assert len(web.session.scalars(
        select(CriterionScore).where(
            CriterionScore.qualityScoreId == quality.id
        )
    ).all()) == 4

    # A new article receives this rater's previous experience.
    html = web.client.get(score_path(web, 1)).get_data(as_text=True)
    assert 'value="5 years"' in html


def test_empty_quick_notes_save_without_gate(web):
    login(web)
    response = web.client.post(score_path(web), data={
        "action": "save", "csrf_token": token(web.client),
        **score_form(freeNotes=""),
    })
    assert response.status_code == 302
    record, _ = effective_records(web.session, web.set_id, "hau")[web.identifiers[0]]
    assert record.freeNotes is None
    assert 'name="B1_level"' in web.client.get(score_path(web, 1)).get_data(as_text=True)
    assert web.client.post(score_path(web), data={
        "action": "open", "csrf_token": token(web.client),
    }).status_code == 400
    with web.client.session_transaction() as state:
        assert "scoring_drafts" not in state


def test_invalid_score_preserves_form_without_writes(web):
    login(web)
    response = web.client.post(score_path(web), data={
        "action": "next",
        "csrf_token": token(web.client),
        **score_form(B1_level="1", B1_evidence=""),
    })
    assert response.status_code == 400
    assert "phải có số dòng" in response.get_data(as_text=True)
    assert "5 years" in response.get_data(as_text=True)
    assert 'name="freeNotes"' not in response.get_data(as_text=True)
    assert effective_records(web.session, web.set_id, "hau") == {}


def test_other_rater_gets_own_blank_form(web):
    record = save_score(
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        score_form(
            freeNotes="HAU_PRIVATE_NOTES",
            B1_rationale="HAU_PRIVATE_RATIONALE",
        ),
    )
    web.session.commit()
    login(web, "khoi")
    html = web.client.get(score_path(web)).get_data(as_text=True)
    assert "HAU_PRIVATE_NOTES" not in html
    assert "HAU_PRIVATE_RATIONALE" not in html
    assert record.id not in html
    assert 'name="B1_level"' in html
    html = web.client.get(
        f"/score/{web.set_id}/"
    ).get_data(as_text=True)
    assert "Đã chấm" not in html


def test_after_submission_save_creates_correction(web):
    for identifier in web.identifiers:
        save_score(
            web.session, web.set_id, identifier, "hau", score_form()
        )
    submit_set(web.session, web.set_id, "hau")
    web.session.commit()
    old, _ = effective_records(
        web.session, web.set_id, "hau"
    )[web.identifiers[0]]

    login(web)
    html = web.client.get(score_path(web)).get_data(as_text=True)
    assert "Tập đã nộp — lưu sẽ tạo bản sửa mới" in html
    response = web.client.post(score_path(web), data={
        "action": "save",
        "csrf_token": token(web.client),
        **score_form(freeNotes="Corrected notes"),
    })
    assert response.status_code == 302
    new, _ = effective_records(
        web.session, web.set_id, "hau"
    )[web.identifiers[0]]
    assert new.id != old.id
    assert new.correctionOfId == old.id
    assert new.submittedAt is not None
    assert web.session.get(CalibrationRecord, old.id).freeNotes == (
        "Initial private notes"
    )


def test_save_and_next_follows_problem_order(web):
    from app.scoring.service import ordered_submission_ids

    login(web)
    order = ordered_submission_ids(web.session, web.set_id, "hau")
    first_index = web.identifiers.index(order[0])
    response = web.client.post(score_path(web, first_index), data={
        "action": "next",
        "csrf_token": token(web.client),
        **score_form(),
    })
    assert response.status_code == 302
    assert response.location.endswith(f"/{order[1]}")


def test_unknown_article_returns_404(web):
    login(web)
    assert web.client.get(
        f"/score/{web.set_id}/missing"
    ).status_code == 404
