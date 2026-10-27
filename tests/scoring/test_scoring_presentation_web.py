"""Existing scoring records and source endpoints through real authenticated routes."""

import re
from datetime import UTC, datetime

import pytest
from scoring_helpers import login, score_form, score_path, token
from sqlalchemy import select

from app.models.eval import EvalSet
from app.models.label import CriterionScore, EvidenceLine
from app.models.types import EvalSetRole
from app.models.warehouse import Submission
from app.scoring import service as scoring_service
from app.scoring.service import effective_records


def snapshot(web):
    record, quality = effective_records(web.session, web.set_id, "hau")[
        web.identifiers[0]
    ]
    return (
        {c.name: getattr(record, c.name) for c in record.__table__.columns},
        {
            c.name: getattr(quality, c.name)
            for c in quality.__table__.columns
            if c.name != "scoredAt"
        },
        web.session.execute(
            select(
                CriterionScore.criterionId,
                CriterionScore.score,
                CriterionScore.naReason,
                CriterionScore.rationale,
                CriterionScore.rubricConfigId,
            )
            .where(CriterionScore.qualityScoreId == quality.id)
            .order_by(CriterionScore.criterionId)
        ).all(),
        web.session.execute(
            select(EvidenceLine.criterionId, EvidenceLine.lineNumber)
            .where(EvidenceLine.qualityScoreId == quality.id)
            .order_by(EvidenceLine.criterionId, EvidenceLine.lineNumber)
        ).all(),
    )


@pytest.mark.parametrize("b1", ["1", "2", "3", "4", "NOT_APPLICABLE_BY_RUBRIC"])
def test_saved_cala_scores_reopen_and_save_without_semantic_change(web, b1, legacy_v11_score):
    form = score_form(
        B1_level=b1,
        B1_evidence="1",
        B1_rationale="Original B1",
        B2_level="2",
        B2_evidence="1,2",
        B2_rationale="Original B2",
        B3_level="4",
        B3_rationale="Original B3",
    )
    legacy_v11_score(web.session, web.set_id, web.identifiers[0], "hau", form)
    web.session.commit()
    before = snapshot(web)
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    for criterion in ["B1", "B2", "B3"]:
        value = form[f"{criterion}_level"]
        assert re.search(rf'name="{criterion}_level" value="{value}"\s+checked', page)
    assert snapshot(web) == before  # GET cannot change an already scored record.
    result = web.client.post(
        score_path(web),
        data={
            **form,
            "action": "save",
            "csrf_token": token(web.client),
        },
    )
    assert result.status_code == 302
    assert snapshot(web) == before
    # Existing save service updates scoredAt; score identity/content is unchanged.


@pytest.mark.parametrize(
    "code",
    [
        "\n    print('á & <script>')\n\n",
        "\n\tprint(1)\n\n",
        "\n\tprint(1)\r\n    print(2)\r\n",
        "# 日本語のコメント：入力を読む\nprint('こんにちは')\n",
    ],
)
def test_original_endpoint_preserves_utf8_bytes_and_membership(web, code):
    submission = web.session.get(Submission, web.identifiers[0])
    submission.code = code
    web.session.commit()
    path = score_path(web) + "/original"
    assert web.client.get(path).status_code == 302
    login(web)
    result = web.client.get(path)
    assert result.status_code == 200
    assert result.data == code.encode("utf-8")
    assert result.content_type == "text/plain; charset=utf-8"
    assert result.headers["X-Content-Type-Options"] == "nosniff"
    assert result.headers["Cache-Control"] == "no-store"
    assert web.client.get(f"/score/{web.set_id}/missing/original").status_code == 404
    assert (
        web.client.get(f"/score/missing/{web.identifiers[0]}/original").status_code
        == 404
    )
    assert submission.code == code
    assert effective_records(web.session, web.set_id, "hau") == {}


@pytest.mark.parametrize("role", [EvalSetRole.CALA, EvalSetRole.CAL0])
def test_old_quick_notes_reopen_and_csv_is_unchanged(web, role, monkeypatch, legacy_v11_score):
    from app.scoring.export import export_scores_csv

    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 27, 12, tzinfo=UTC).astimezone(tz)

    # Saving intentionally updates scoredAt. Freeze it so the byte comparison
    # tests note/CSV preservation independently of crossing a clock second.
    monkeypatch.setattr(scoring_service, "datetime", FixedDateTime)
    notes = 'Nhận xét CAL-A cũ, "giữ nguyên"\n日本語'
    web.session.get(EvalSet, web.set_id).role = role
    form = score_form(freeNotes=notes)
    legacy_v11_score(web.session, web.set_id, web.identifiers[0], "hau", form)
    web.session.commit()
    before = export_scores_csv(web.session, web.set_id, "hau", "hau")
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert "Nhận xét CAL-A cũ" in page
    assert "日本語" in page
    assert 'form="score-form"' in page
    assert web.client.post(score_path(web), data={
        **form, "action": "save", "csrf_token": token(web.client),
    }).status_code == 302
    assert export_scores_csv(web.session, web.set_id, "hau", "hau") == before
