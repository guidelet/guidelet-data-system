import csv
import io
import json

import pytest
import scoring_helpers as test_scoring_web

from app.models.eval import EvalSet
from app.scoring.export import compact_evidence
from app.scoring.service import (
    LOCAL_TIMEZONE,
    effective_records,
    save_score,
)
from pipelines.calibration.kappa import main
from pipelines.calibration.schemas import COLUMNS


def export_path(web, rater):
    return f"/score/{web.set_id}/export/{rater}.csv"


def submit_path(web):
    return f"/score/{web.set_id}/submit"


def submit_as_current_user(web):
    return web.client.post(submit_path(web), data={
        "csrf_token": test_scoring_web.token(web.client),
    })


def save_all(web, rater):
    for index, identifier in enumerate(web.identifiers):
        save_score(
            web.session,
            web.set_id,
            identifier,
            rater,
            test_scoring_web.score_form(
                B1_level=str(index + 2),
                B1_evidence="1",
                B2_level=str(index + 2),
                B2_evidence="2",
                B3_level=str(index + 3),
                freeNotes=f"{rater} original {index}",
            ),
        )
    web.session.commit()


def read_csv(response):
    assert response.status_code == 200
    assert response.data.startswith(b"\xef\xbb\xbf")
    reader = csv.DictReader(
        io.StringIO(response.data.decode("utf-8-sig"), newline="")
    )
    assert reader.fieldnames[:len(COLUMNS)] == list(COLUMNS)
    assert reader.fieldnames[len(COLUMNS):] == ["source", "B1_suggested", "B2_suggested", "B3_suggested", "override_reason", "checklist", "round", "conditions_B1", "conditions_B2", "conditions_B3"]
    return list(reader)


def test_submit_route_checks_completeness_and_csrf(web):
    test_scoring_web.login(web)

    assert web.client.post(submit_path(web)).status_code == 400
    response = submit_as_current_user(web)
    assert response.status_code == 400
    assert "Chưa chấm đủ" in response.get_data(as_text=True)
    assert effective_records(web.session, web.set_id, "hau") == {}

    save_all(web, "hau")
    response = submit_as_current_user(web)
    assert response.status_code == 302
    assert all(
        record.submittedAt is not None
        for record, _ in effective_records(
            web.session, web.set_id, "hau"
        ).values()
    )
    html = web.client.get(
        f"/score/{web.set_id}/"
    ).get_data(as_text=True)
    assert "Tập đã nộp — lưu sẽ tạo bản sửa mới" in html


def test_export_requires_login(web):
    assert web.client.get(export_path(web, "hau")).status_code == 302
    assert web.client.post(submit_path(web)).status_code == 302


def test_own_export_is_available_before_submission(web):
    test_scoring_web.login(web)
    assert read_csv(web.client.get(export_path(web, "hau"))) == []

    save_all(web, "hau")
    rows = read_csv(web.client.get(export_path(web, "hau")))
    assert len(rows) == len(web.identifiers)
    assert {row["raterId"] for row in rows} == {"hau"}
    assert all(row["correctionOf"] == "" for row in rows)


def test_other_export_requires_both_submissions_in_this_set(web):
    save_all(web, "hau")
    save_all(web, "khoi")

    test_scoring_web.login(web, "hau")
    assert web.client.get(export_path(web, "khoi")).status_code == 403
    assert submit_as_current_user(web).status_code == 302
    assert web.client.get(export_path(web, "khoi")).status_code == 403

    test_scoring_web.login(web, "khoi")
    assert web.client.get(export_path(web, "hau")).status_code == 403
    assert submit_as_current_user(web).status_code == 302
    rows = read_csv(web.client.get(export_path(web, "hau")))
    assert {row["raterId"] for row in rows} == {"hau"}

    # Submission of the child set does not unlock the separate GOLD set.
    gold_id = web.session.get(EvalSet, web.set_id).parentSetId
    assert web.client.get(
        f"/score/{gold_id}/export/hau.csv"
    ).status_code == 403

    test_scoring_web.login(web, "hau")
    rows = read_csv(web.client.get(export_path(web, "khoi")))
    assert {row["raterId"] for row in rows} == {"khoi"}


def test_export_exact_values_and_multiline_notes(web, monkeypatch):
    from scoring_helpers import historical_score
    record = historical_score(monkeypatch,
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        test_scoring_web.score_form(
            B1_level="1",
            B1_evidence="2,1..2,1",
            B2_level="4",
            B2_evidence="2",
            B3_level="3",
            B3_evidence="",
            B1_rationale="First line\nSecond line",
            B2_rationale="A second reason",
            B3_rationale="",
            freeNotes='Nhận xét, có "dấu nháy"\nvà dòng mới',
            questionsAsked="Câu hỏi\nthứ hai",
            uncoveredNotes="Một trường hợp, chưa rõ",
            raterExperience="2–3 năm",
        ),
    )
    web.session.commit()

    test_scoring_web.login(web)
    response = web.client.get(export_path(web, "hau"))
    rows = read_csv(response)
    assert response.mimetype == "text/csv"
    assert "attachment;" in response.headers["Content-Disposition"]
    assert len(rows) == 1
    row = rows[0]
    quality = effective_records(
        web.session, web.set_id, "hau"
    )[web.identifiers[0]][1]
    assert {key: row[key] for key in COLUMNS} == {
        "recordId": record.id,
        "sourceSubmissionId": web.identifiers[0],
        "problemId": web.session.get(
            EvalSet, web.set_id
        ).id.removesuffix("-cal") + "-problem",
        "language": "PYTHON",
        "evalSet": web.set_id,
        "phase": "CAL-A",
        "measurementNumber": "1",
        "raterId": "hau",
        "raterExperience": "2–3 năm",
        "rubricVersion": "v1.3",
        "B1_level": "1",
        "B1_naReason": "",
        "B2_level": "4",
        "B3_level": "3",
        "B4_naReason": "NO_TEST_DATA",
        "B1_evidence": "1..2",
        "B2_evidence": "2",
        "B3_evidence": "",
        "rationale": "B1: First line Second line; B2: A second reason",
        "freeNotes": 'Nhận xét, có "dấu nháy"\nvà dòng mới',
        "questionsAsked": "Câu hỏi\nthứ hai",
        "uncoveredNotes": "Một trường hợp, chưa rõ",
        "correctionOf": "",
        "scoredAt": quality.scoredAt.astimezone(
            LOCAL_TIMEZONE
        ).strftime("%Y-%m-%d %H:%M +07"),
    }


def test_export_b1_na_keeps_level_blank(web):
    save_score(
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        test_scoring_web.score_form(
            B1_level="NOT_APPLICABLE_BY_RUBRIC"
        ),
    )
    web.session.commit()
    test_scoring_web.login(web)
    row = read_csv(web.client.get(export_path(web, "hau")))[0]
    assert row["B1_level"] == ""
    assert row["B1_naReason"] == "NOT_APPLICABLE_BY_RUBRIC"
    assert row["B4_naReason"] == "NO_TEST_DATA"


def test_exported_correction_chain_passes_kappa(web, tmp_path, capsys):
    for rater in ("hau", "khoi"):
        save_all(web, rater)
        test_scoring_web.login(web, rater)
        assert submit_as_current_user(web).status_code == 302

    first, _ = effective_records(
        web.session, web.set_id, "hau"
    )[web.identifiers[0]]
    second = save_score(
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        test_scoring_web.score_form(
            B1_level="NOT_APPLICABLE_BY_RUBRIC",
            freeNotes="First correction",
        ),
    )
    third = save_score(
        web.session,
        web.set_id,
        web.identifiers[0],
        "hau",
        test_scoring_web.score_form(
            B1_level="NOT_APPLICABLE_BY_RUBRIC",
            freeNotes="Second correction",
        ),
    )
    web.session.commit()

    test_scoring_web.login(web, "hau")
    response_a = web.client.get(export_path(web, "hau"))
    response_b = web.client.get(export_path(web, "khoi"))
    rows = read_csv(response_a)
    assert len(rows) == len(web.identifiers) + 2
    assert [row["recordId"] for row in rows] == sorted(
        row["recordId"] for row in rows
    )
    by_id = {row["recordId"]: row for row in rows}
    assert by_id[first.id]["correctionOf"] == ""
    assert by_id[second.id]["correctionOf"] == first.id
    assert by_id[third.id]["correctionOf"] == second.id
    assert by_id[first.id]["freeNotes"] == "hau original 0"
    assert by_id[third.id]["freeNotes"] == "Second correction"

    path_a = tmp_path / "hau.csv"
    path_b = tmp_path / "khoi.csv"
    path_a.write_bytes(response_a.data)
    path_b.write_bytes(response_b.data)
    out = tmp_path / "report"
    result = main([
        "--rater-a", str(path_a),
        "--rater-b", str(path_b),
        "--phase", "CAL-A",
        "--out", str(out),
        "--seed", "20261015",
    ])
    captured = capsys.readouterr()
    assert result == 0, captured.err
    assert "VI PHẠM" not in captured.err
    assert (out / "report.md").is_file()
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["parameters"]["n_before_exclusion"] == 2
    assert report["parameters"]["rubricVersion"] == "v1.3"
    assert report["parameters"]["measurementNumber"] == "1"
    assert report["parameters"]["phase"] == "CAL-A"


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([], ""),
        ([12], "12"),
        ([18, 15, 12, 16, 17, 15], "12,15..18"),
        ([2, 1], "1..2"),
    ],
)
def test_compact_evidence(lines, expected):
    assert compact_evidence(lines) == expected
