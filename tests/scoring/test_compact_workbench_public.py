"""Optional visual acceptance with public code/statement, never rating data."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from werkzeug.serving import make_server

from app.models.types import DataTier, Language, License, SourcePlatform
from app.models.warehouse import Problem, Submission
from app.scoring.code_aids import analyze_code
from app.scoring.template_regions import masked_source

pytestmark=[pytest.mark.rubric_v14,pytest.mark.browser]
RUNTIME=('SCORING_BROWSER_NODE','SCORING_BROWSER_PLAYWRIGHT','SCORING_BROWSER_EXECUTABLE','SCORING_PUBLIC_CASES')


@pytest.mark.skipif(not all(os.environ.get(k) for k in RUNTIME),reason='Configure public dev code and Chromium runtime')
def test_compact_public_code_screenshots(web):
    cases=json.loads(Path(os.environ['SCORING_PUBLIC_CASES']).read_text(encoding='utf-8'))
    metadata=[]
    for identifier,case in zip(web.identifiers,cases,strict=True):
        problem=web.session.get(Problem,case['problem_id'])
        if problem is None:
            problem=Problem(id=case['problem_id'],title=case['title'],statement=case['statement'],sourcePlatform=SourcePlatform(case['source']),sourceId=case['problem_id'],license=License(case['license']),tier=DataTier.BULK)
            web.session.add(problem)
            web.session.flush()
        row=web.session.get(Submission,identifier)
        row.code=case['code']
        row.originalLanguage=Language(case['language'])
        row.problemId=problem.id
        aids=analyze_code(case['code'],case['language'],set())
        item={'public_source':case['id'],'id':identifier,'sha256':hashlib.sha256(case['code'].encode()).hexdigest(),'dead_lines':sorted({r['line'] for r in aids['unused']+aids['commented_code']})}
        if case['language']=='JAVA':
            clean=masked_source(case['code'],'JAVA')
            start=re.search(r'\bclass\s+FastReader\b',clean).start()
            opening=clean.index('{',start)
            depth=1
            end=opening+1
            while depth:
                depth+=(clean[end]=='{')-(clean[end]=='}')
                end+=1
            item['template']={'start':clean.count('\n',0,start)+1,'end':clean.count('\n',0,end)+1}
        metadata.append(item)
    web.session.commit()
    server=make_server('127.0.0.1',0,web.app,threaded=False)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    root=Path(__file__).resolve().parents[2]
    env={**os.environ,'SCORING_TEST_URL':f'http://127.0.0.1:{server.server_port}','SCORING_TEST_SET':web.set_id,
         'SCORING_PUBLIC_METADATA':json.dumps(metadata),'SCORING_TEST_OUT':str(root/'_review/scoring-compact-ui/screenshots'),
         'SCORING_PROTOTYPE':str(root/'_review/scoring-compact-ui/ban-thu-man-cham-gon.html')}
    try:
        result=subprocess.run([os.environ['SCORING_BROWSER_NODE'],str(root/'tests/scoring/browser/compact_public.cjs')],env=env,capture_output=True,text=True,timeout=100)
        assert result.returncode==0,result.stdout+result.stderr
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
