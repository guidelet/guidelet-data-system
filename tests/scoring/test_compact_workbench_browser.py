"""Review 15–22 regression scenarios, using the existing grading fixtures."""
import json
import os
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from test_template_v14 import JAVA
from werkzeug.serving import make_server

from app.models.types import Language
from app.models.warehouse import Submission

pytestmark=[pytest.mark.rubric_v14,pytest.mark.browser]
RUNTIME=('SCORING_BROWSER_NODE','SCORING_BROWSER_PLAYWRIGHT','SCORING_BROWSER_EXECUTABLE')


@pytest.mark.skipif(not all(os.environ.get(k) for k in RUNTIME),reason='Configure local Chromium runtime')
def test_compact_review_regressions(web):
    for identifier in web.identifiers:
        row=web.session.get(Submission,identifier)
        row.code=JAVA.replace('\n int read','\nint read')+'\n\n// int dead=1;\n// explanation\n// return 0;\nint live=1;\n// printf("debug");\n'
        row.originalLanguage=Language.JAVA
    web.session.commit()
    server=make_server('127.0.0.1',0,web.app,threaded=False)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    root=Path(__file__).resolve().parents[2]
    env={**os.environ,'SCORING_TEST_URL':f'http://127.0.0.1:{server.server_port}','SCORING_TEST_SET':web.set_id,
         'SCORING_TEST_IDS':json.dumps(web.identifiers),'SCORING_TEST_OUT':str(root/'_review/scoring-compact-ui/browser')}
    script=os.environ.get('SCORING_COMPACT_SCRIPT',str(root/'tests/scoring/browser/compact_workbench.cjs'))
    try:
        result=subprocess.run([os.environ[RUNTIME[0]],script],env=env,capture_output=True,text=True,timeout=160)
        assert result.returncode==0,result.stdout+result.stderr
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
