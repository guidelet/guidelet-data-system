from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from werkzeug.security import check_password_hash, generate_password_hash

from app.common.credentials import decode_scorer_users, encode_scorer_users
from app.config import load_config
from app.extensions import db
from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import CriterionScore
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    SourcePlatform,
)
from app.models.warehouse import Learner, Problem, Submission
from app.scoring import routes as scoring_routes
from app.scoring.service import effective_records, save_score, submit_set
from app.seeding.seed_loader import load_seed

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def web(app, monkeypatch):
    users = {
        name: generate_password_hash(
            f"test-{name}", method="pbkdf2:sha256:1000"
        )
        for name in ("hau", "khoi")
    }
    monkeypatch.setitem(app.config, "SCORER_USERS", users)

    with db.engine.connect() as connection:
        transaction = connection.begin()
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )
        monkeypatch.setattr(
            scoring_routes, "db", SimpleNamespace(session=session)
        )
        try:
            load_seed(session, ROOT / "seeds")
            prefix = f"web-{uuid4().hex}"
            problem_id = f"{prefix}-problem"
            learner_id = f"{prefix}-learner"
            gold_id = f"{prefix}-gold"
            set_id = f"{prefix}-cal"
            identifiers = [f"{prefix}-sub-{number}" for number in range(2)]
            with session.begin():
                session.add_all([
                    Problem(
                        id=problem_id,
                        title="Web scoring problem",
                        statement="<script>alert('statement')</script><p>Task</p>",
                        sourcePlatform=SourcePlatform.DIRECT,
                        sourceId=problem_id,
                        license=License.MIT,
                        tier=DataTier.CURATED,
                    ),
                    Learner(
                        id=learner_id,
                        source=SourcePlatform.DIRECT,
                        sourceUserId=learner_id,
                    ),
                    EvalSet(
                        id=gold_id,
                        role=EvalSetRole.GOLD,
                        randomSeed=1,
                        scriptGitSha="test",
                        manifest={},
                    ),
                ])
                session.flush()
                session.add(EvalSet(
                    id=set_id,
                    role=EvalSetRole.CALA,
                    parentSetId=gold_id,
                    randomSeed=1,
                    scriptGitSha="test",
                    manifest={},
                ))
                session.add_all([
                    Submission(
                        id=identifier,
                        learnerId=learner_id,
                        problemId=problem_id,
                        source=SourcePlatform.DIRECT,
                        sourceSubmissionId=identifier,
                        originalLanguage=Language.PYTHON,
                        code="x = 1\n    print(x)\n",
                        sourceStatus="PRIVATE_VERDICT_MARKER",
                    )
                    for identifier in identifiers
                ])
                session.flush()
                session.add_all([
                    EvalSetMember(
                        evalSetId=set_id,
                        submissionId=identifier,
                        langGroup="PYTHON",
                        statusGroup="AC",
                        codeSizeTercile=1,
                        errorPosition="T1",
                    )
                    for identifier in identifiers
                ])
            yield SimpleNamespace(
                app=app,
                client=app.test_client(),
                session=session,
                set_id=set_id,
                identifiers=identifiers,
                users=users,
            )
        finally:
            session.close()
            transaction.rollback()


def token(client):
    with client.session_transaction() as state:
        return state["scoring_csrf"]


def login(web, name="hau", password=None):
    web.client.get("/score/login")
    return web.client.post("/score/login", data={
        "username": name,
        "password": password or f"test-{name}",
        "csrf_token": token(web.client),
    })


def score_path(web, index=0):
    return f"/score/{web.set_id}/{web.identifiers[index]}"


def open_rubric(web, index=0, notes="Initial private notes"):
    return web.client.post(score_path(web, index), data={
        "action": "open",
        "freeNotes": notes,
        "csrf_token": token(web.client),
    })


def score_form(**changes):
    return {
        "B1_level": "3",
        "B2_level": "3",
        "B3_level": "3",
        "freeNotes": "Initial private notes",
        "raterExperience": "5 years",
        **changes,
    }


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


def test_notes_gate_and_saved_score(web):
    login(web)
    response = web.client.get(score_path(web))
    html = response.get_data(as_text=True)
    assert 'name="B1_level"' not in html
    assert "R10:" not in html
    assert "PRIVATE_VERDICT_MARKER" not in html
    assert "    print(x)" in html
    assert "<iframe sandbox srcdoc=" in html
    assert "&lt;script&gt;" in html
    assert "<script>alert(" not in html

    assert web.client.post(score_path(web), data={
        "action": "save",
        "csrf_token": token(web.client),
        **score_form(),
    }).status_code == 409

    assert open_rubric(web).status_code == 302
    assert effective_records(web.session, web.set_id, "hau") == {}
    html = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'name="B1_level"' in html
    assert "Barem v1.1-merged" in html
    assert "Cách xét B1" in html
    assert "R10:" not in html
    assert "Initial private notes" in html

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
    assert len(web.session.scalars(
        select(CriterionScore).where(
            CriterionScore.qualityScoreId == quality.id
        )
    ).all()) == 4

    # A new article receives this rater's previous experience.
    open_rubric(web, index=1)
    html = web.client.get(score_path(web, 1)).get_data(as_text=True)
    assert 'value="5 years"' in html


def test_notes_drafts_are_scoped_to_article(web):
    login(web)
    open_rubric(web, notes="Article zero draft")
    assert "Article zero draft" in web.client.get(
        score_path(web)
    ).get_data(as_text=True)
    html = web.client.get(score_path(web, 1)).get_data(as_text=True)
    assert "Article zero draft" not in html
    assert 'name="B1_level"' not in html


def test_invalid_score_preserves_form_without_writes(web):
    login(web)
    open_rubric(web)
    response = web.client.post(score_path(web), data={
        "action": "next",
        "csrf_token": token(web.client),
        **score_form(B1_level="1", B1_evidence=""),
    })
    assert response.status_code == 400
    assert "phải có số dòng" in response.get_data(as_text=True)
    assert "Initial private notes" in response.get_data(as_text=True)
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
    assert 'name="B1_level"' not in html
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


def test_save_and_next_follows_rater_shuffle(web):
    from app.scoring.service import shuffled_submission_ids

    login(web)
    order = shuffled_submission_ids(web.session, web.set_id, "hau")
    first_index = web.identifiers.index(order[0])
    open_rubric(web, index=first_index)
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
