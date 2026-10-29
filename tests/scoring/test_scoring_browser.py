"""Opt-in real HTTP/browser integration. No new Python/JS dependencies required.

Configure SCORING_BROWSER_NODE, SCORING_BROWSER_PLAYWRIGHT (module directory),
and SCORING_BROWSER_EXECUTABLE. CI without that runtime skips this test.
Screenshots/logs stay under ignored _review/g2f/.
"""

import os
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from werkzeug.serving import make_server

from app.models.warehouse import Submission

RUNTIME = ("SCORING_BROWSER_NODE", "SCORING_BROWSER_PLAYWRIGHT", "SCORING_BROWSER_EXECUTABLE")


@pytest.mark.browser
@pytest.mark.skipif(not all(os.environ.get(name) for name in RUNTIME), reason="Configure local Playwright Node/browser runtime to run")
def test_scoring_browser_real_http(web):
    root = Path(__file__).resolve().parents[2]
    code = "# 日本語: đọc dữ liệu\ndef solve():\n    total = 0\n    if True:\n        total += 1\n    for i in range(10):\n        total += i\n    print(total)\n\nsolve()\n"
    for identifier in web.identifiers:
        web.session.get(Submission, identifier).code = code
    web.session.commit()
    server = make_server("127.0.0.1", 0, web.app, threaded=False)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    env = {**os.environ, "SCORING_TEST_URL": f"http://127.0.0.1:{server.server_port}",
           "SCORING_TEST_SET": web.set_id, "SCORING_TEST_FIRST": web.identifiers[0],
           "SCORING_TEST_SECOND": web.identifiers[1], "SCORING_TEST_CODE": code,
           "SCORING_TEST_OUT": str(root / "_review/g2f")}
    try:
        result = subprocess.run([os.environ[RUNTIME[0]], str(root / "tests/scoring/browser/scoring.cjs")],
                                cwd=root, env=env, text=True, capture_output=True, timeout=120)
        assert result.returncode == 0, result.stdout + result.stderr
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
