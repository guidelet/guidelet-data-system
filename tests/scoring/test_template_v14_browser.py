"""Browser acceptance on synthetic dev submissions only."""
import json
import os
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from test_template_v14 import CPP, JAVA
from werkzeug.serving import make_server

from app.models.eval import EvalSetMember
from app.models.types import Language, SourcePlatform
from app.models.warehouse import Submission

RUNTIME = ('SCORING_BROWSER_NODE', 'SCORING_BROWSER_PLAYWRIGHT', 'SCORING_BROWSER_EXECUTABLE')
pytestmark = [pytest.mark.rubric_v14, pytest.mark.browser]


@pytest.mark.skipif(not all(os.environ.get(k) for k in RUNTIME), reason='Configure local Playwright runtime')
def test_v14_browser_acceptance(web):
    first = web.session.get(Submission, web.identifiers[0])
    second = web.session.get(Submission, web.identifiers[1])
    first.code, first.originalLanguage = JAVA, Language.JAVA
    second.code, second.originalLanguage = CPP, Language.CPP
    third_id = web.identifiers[0] + '-dead'
    web.session.add(Submission(id=third_id, learnerId=first.learnerId, problemId=first.problemId,
        source=SourcePlatform.DIRECT, sourceSubmissionId=third_id, originalLanguage=Language.CPP,
        code='// int x=0;\n// explanation\n// int y=1;\nint main(){\n // printf("debug");\n return 0;\n}\n'))
    web.session.flush()
    web.session.add(EvalSetMember(evalSetId=web.set_id, submissionId=third_id, langGroup='C_CPP', statusGroup='AC', codeSizeTercile=1, errorPosition='T1'))
    web.session.commit()
    server = make_server('127.0.0.1', 0, web.app, threaded=False)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    root = Path(__file__).resolve().parents[2]
    env = {**os.environ, 'SCORING_TEST_URL': f'http://127.0.0.1:{server.server_port}', 'SCORING_TEST_SET': web.set_id,
        'SCORING_TEST_IDS': json.dumps([*web.identifiers, third_id]), 'SCORING_TEST_OUT': str(root/'_review/scoring-template-v14/screenshots')}
    try:
        result = subprocess.run([os.environ[RUNTIME[0]], str(root/'tests/scoring/browser/template_v14.cjs')], env=env, capture_output=True, text=True, timeout=90)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
