import csv
import io
import json
import os
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from werkzeug.serving import make_server

from app.models.eval import EvalSet, EvalSetMember
from app.models.template_agreement import EvalSetScoringConfig, TemplateAgreement
from app.models.types import EvalSetRole, Language
from app.models.warehouse import Submission
from app.scoring.export import export_scores_csv
from app.scoring.rubric_seed import RubricSeedOptions, seed_rubric
from app.scoring.service import effective_records

ROOT = Path(__file__).resolve().parents[2]
RUNTIME = ("SCORING_BROWSER_NODE", "SCORING_BROWSER_PLAYWRIGHT", "SCORING_BROWSER_EXECUTABLE")


@pytest.mark.browser
@pytest.mark.skipif(not all(os.environ.get(key) for key in RUNTIME), reason="Chromium runtime not configured")
@pytest.mark.parametrize("mode", ["dual", "single"])
def test_template_agreement_and_save_each_language(web, mode):
    seed_rubric(web.session, RubricSeedOptions(ROOT / "seeds", version="v1.5"))
    first = web.session.get(Submission, web.identifiers[0])
    old_set = web.session.get(EvalSet, web.set_id)
    set_id = "rubric-v15-browser"
    web.session.add(EvalSet(id=set_id, role=EvalSetRole.CALD, parentSetId=old_set.parentSetId,
                           randomSeed=1, scriptGitSha="test", manifest={}))
    web.session.flush()
    web.session.add(EvalSetScoringConfig(eval_set_id=set_id, rubric_id="v1.5", require_template_agreement=True,
                                       **({"template_agreement_mode": mode} if mode == "single" else {})))
    programs = {
        Language.C: "// shared helper\nint getchar = 7;\nint main(void) { return getchar + 7; }",
        Language.CPP: "// shared helper\nint max = 7;\nint main() { return max + 7; }",
        Language.JAVA: "// shared helper\nclass Demo { int Math = 7;\nint solve() { return Math + 7; } }",
        Language.PYTHON: "# shared helper\nmax = 7\nprint(max + 7)",
    }
    ids = {}
    for language, code in programs.items():
        identifier = first.id + "-" + language.value
        ids[language.value] = identifier
        web.session.add(Submission(id=identifier, learnerId=first.learnerId, problemId=first.problemId,
                                   source=first.source, sourceSubmissionId=identifier, originalLanguage=language, code=code))
    web.session.flush()
    for language, identifier in ids.items():
        web.session.add(EvalSetMember(evalSetId=set_id, submissionId=identifier,
                            langGroup="C_CPP" if language in {"C", "CPP"} else language,
                            statusGroup="AC", codeSizeTercile=1, errorPosition="T1", round=1))
    web.session.commit()
    server = make_server("127.0.0.1", 0, web.app, threaded=False)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        result = subprocess.run(
            [os.environ["SCORING_BROWSER_NODE"], str(ROOT / "tests/scoring/browser/v15.cjs")],
            env={**os.environ, "SCORING_TEST_URL": f"http://127.0.0.1:{server.server_port}",
                 "SCORING_TEST_IDS": json.dumps(ids), "SCORING_TEST_SET": set_id,
                 "SCORING_TEST_MODE": mode,
                 "SCORING_TEST_OUT": str(ROOT / "_review/template-single-confirm" / mode)},
            capture_output=True, text=True, timeout=150,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        records = effective_records(web.session, set_id, "hau")
        assert set(records) == set(ids.values())
        for identifier in ids.values():
            agreement = web.session.get(TemplateAgreement, (set_id, identifier))
            assert agreement.agreement_mode == mode
            assert agreement.proposed_by == "hau"
            assert agreement.confirmed_by == ("hau" if mode == "single" else "khoi")
            assert agreement.confirmed_at is not None
        for record, quality in records.values():
            assert quality.rubricConfigId == "v1.5"
            assert record.checklist["criteria"]["B2"]["level"] == "3"
            assert record.checklist["template_mask"]["confirmed"][0]["start"] == 1
        exported = export_scores_csv(web.session, set_id, "hau", "hau").decode("utf-8-sig")
        for row in csv.DictReader(io.StringIO(exported)):
            assert json.loads(row["conditions_B2"]) == ["B2-block-2"]
            assert json.loads(row["condition_lines_B2"]) == {"B2-block-2": [2]}
            assert json.loads(row["condition_lines_B1"]) == {"B1-4": [[2, 2], [3, 3]]}
    finally:
        server.shutdown()
        worker.join(timeout=5)
        server.server_close()
