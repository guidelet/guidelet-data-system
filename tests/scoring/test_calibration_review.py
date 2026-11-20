import csv
import io
import json
import os
import re
import subprocess
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from werkzeug.serving import make_server

from app.models.eval import CalibrationProposal, EvalSet, EvalSetMember
from app.models.template_agreement import EvalSetScoringConfig
from app.models.types import EvalSetRole, Language, Verdict
from app.models.warehouse import Submission
from app.scoring import calibration_review as review
from app.scoring.calibration_review import alternatives, population
from app.scoring.export import ExportForbidden, export_scores_csv
from app.scoring.rubric_seed import RubricSeedOptions, seed_rubric
from app.scoring.service import commit_score, own_records

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ("SCORING_BROWSER_NODE", "SCORING_BROWSER_PLAYWRIGHT", "SCORING_BROWSER_EXECUTABLE")


@pytest.fixture
def proposal(web, tmp_path, monkeypatch):
    monkeypatch.setattr(review, "db", SimpleNamespace(session=web.session))
    seed_rubric(web.session, RubricSeedOptions(ROOT / "seeds", version="v1.5"))
    first = web.session.get(Submission, web.identifiers[0])
    gold = web.session.get(EvalSet, web.set_id).parentSetId
    ids = [f"{first.id}-edge-{index}" for index in range(12)]
    for index, sid in enumerate(ids):
        language = [Language.CPP, Language.JAVA, Language.PYTHON][index % 3] if 1 <= index <= 7 else Language.CPP
        verdict = Verdict.WA if index in (1, 3, 5) else Verdict.AC
        code = {Language.CPP: "int main() { return 7; }", Language.JAVA: "class Demo { int x = 7; }",
                Language.PYTHON: "print(7)"}[language]
        web.session.add(Submission(id=sid, learnerId=first.learnerId, problemId=first.problemId,
                                   source=first.source, sourceSubmissionId=sid, originalLanguage=language,
                                   sourceStatusNorm=verdict, code=code))
        web.session.flush()
        web.session.add(EvalSetMember(evalSetId=gold, submissionId=sid,
                        langGroup="C_CPP" if language == Language.CPP else language.value,
                        statusGroup="AC" if verdict == Verdict.AC else "ERR", codeSizeTercile=1, errorPosition="T1"))
    # One otherwise eligible replacement is in a CAL set, so only three remain.
    excluded = "CAL-fixture-" + first.id
    web.session.add(EvalSet(id=excluded, role=EvalSetRole.CALA, parentSetId=gold,
                            randomSeed=1, scriptGitSha="test", manifest={}))
    web.session.flush()
    web.session.add(EvalSetMember(evalSetId=excluded, submissionId=ids[-1], langGroup="C_CPP",
                                  statusGroup="AC", codeSizeTercile=1, errorPosition="T1"))
    web.session.commit()
    identifier = first.id + "-proposal"
    target = first.id + "-practice"
    payload = dict(id=identifier, target_set_id=target, gold_set_id=gold, seed=17, rubric_id="v1.5",
                   require_template_agreement=True,
                   filters={"excluded_set_prefix": "CAL-", "languages": ["CPP", "JAVA", "PYTHON"], "doubled_lf": "unaffected"},
                   items=[{"submission_id": sid, "reason": "Bài biên giả lập"} for sid in ids[:8]])
    path = tmp_path / "proposal.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    for _ in range(2):
        result = web.app.test_cli_runner().invoke(args=["scoring", "load-calibration-proposal", str(path)])
        assert result.exit_code == 0, result.output
    assert web.session.get(EvalSet, target) is None
    return identifier, target, ids


def test_review_auth_csrf_and_early_create(web, proposal):
    identifier, target, ids = proposal
    url = "/score/calibration-review/" + identifier
    assert web.client.get(url).status_code == 302
    response = web.client.get("/score/login")
    csrf = re.search(rb'name="csrf_token" value="([^"]+)"', response.data)[1].decode()
    assert web.client.post("/score/login", data={"csrf_token": csrf, "username": "hau", "password": "test-hau"}).status_code == 302
    assert web.client.post(url, data={"action": "create"}).status_code == 400
    with web.client.session_transaction() as state:
        csrf = state["scoring_csrf"]
    assert web.client.post(url, data={"action": "create", "csrf_token": csrf}).status_code == 400
    assert web.session.get(EvalSet, target) is None
    with web.app.app_context():
        from app.scoring.calibration_review import db
        row = db.session.get(CalibrationProposal, identifier)
        assert set(alternatives(row, row.review["items"][0], population(row))) == set(ids[8:11])


@pytest.mark.browser
@pytest.mark.skipif(not all(os.environ.get(key) for key in RUNTIME), reason="Chromium runtime not configured")
def test_browser_review_swap_create_and_open_agreement(web, proposal):
    identifier, target, ids = proposal
    server = make_server("127.0.0.1", 0, web.app, threaded=False)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        result = subprocess.run(
            [os.environ["SCORING_BROWSER_NODE"], str(ROOT / "tests/scoring/browser/calibration_review.cjs")],
            env={**os.environ, "SCORING_TEST_URL": f"http://127.0.0.1:{server.server_port}", "SCORING_PROPOSAL": identifier,
                 "SCORING_TEST_OUT": str(ROOT / "_review/calibration-set-review")},
            capture_output=True, text=True, timeout=150,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        created = web.session.get(EvalSet, target)
        assert created.role == EvalSetRole.CALIBRATION
        assert len(created.manifest["members"]) == 8
        [change] = created.manifest["changes"]
        assert change["from"] == ids[0] and change["to"] in ids[8:11]
        assert all(item["approved_by"] == "hau" for item in created.manifest["members"])
        config = web.session.get(EvalSetScoringConfig, target)
        assert config.rubric_id == "v1.5" and config.require_template_agreement
        [(practice, quality)] = own_records(web.session, target, "hau")
        checks = web.session.scalars(text("""
            SELECT conname FROM pg_constraint
            WHERE conrelid = 'calibration_record'::regclass AND contype = 'c' AND convalidated
        """)).all()
        assert {"ck_calibration_record_phase", "ck_calibration_record_measurement_number",
                "ck_calibration_record_phase_measurement"} <= set(checks)
        assert practice.phase == "SMOKE" and practice.measurementNumber is None
        assert practice.checklist["schema_version"] == 5 and quality.rubricConfigId == "v1.5"
        with pytest.raises(ExportForbidden):
            export_scores_csv(web.session, target, "hau", "hau")
        cald = "CAL-D-v1"
        web.session.add(EvalSet(id=cald, role=EvalSetRole.CALD, parentSetId=created.parentSetId,
                                randomSeed=1, scriptGitSha="test", manifest={}))
        web.session.flush()
        # Use even the same submission and scorer to prove export is scoped to the set.
        item = web.session.get(EvalSetMember, (target, quality.submissionId))
        web.session.add(EvalSetMember(evalSetId=cald, submissionId=quality.submissionId,
                                      langGroup=item.langGroup, statusGroup=item.statusGroup,
                                      codeSizeTercile=item.codeSizeTercile, errorPosition=item.errorPosition))
        web.session.add(EvalSetScoringConfig(eval_set_id=cald, rubric_id="v1.5", require_template_agreement=False))
        web.session.commit()
        measured = commit_score(web.session, cald, quality.submissionId, "hau",
                                {"checklist": json.dumps(practice.checklist)})
        data = export_scores_csv(web.session, cald, "hau", "hau").decode("utf-8-sig")
        [row] = list(csv.DictReader(io.StringIO(data)))
        assert row["recordId"] == measured.id and row["recordId"] != practice.id
        assert (row["evalSet"], row["phase"], row["measurementNumber"]) == (cald, "CAL-D", "4")
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()
