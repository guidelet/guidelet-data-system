"""Retina visual checks on public code; keyboard saves use synthetic records."""
import json
import os
import re
import subprocess
from pathlib import Path
from threading import Thread

import pytest
from test_template_v14 import JAVA
from werkzeug.serving import make_server

from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSetMember
from app.models.label import QualityScore
from app.models.types import Language, SourcePlatform
from app.models.warehouse import Submission
from app.scoring.service import effective_records
from app.scoring.template_regions import masked_source

pytestmark=[pytest.mark.rubric_v14,pytest.mark.browser]
RUNTIME=('SCORING_BROWSER_NODE','SCORING_BROWSER_PLAYWRIGHT','SCORING_BROWSER_EXECUTABLE','SCORING_PUBLIC_CASES')


@pytest.mark.skipif(not all(os.environ.get(k) for k in RUNTIME),reason='Configure Chromium runtime and local public Codeforces code')
def test_retina_tokens_blank_evidence_and_command_enter(web):
    cases=json.loads(Path(os.environ['SCORING_PUBLIC_CASES']).read_text(encoding='utf-8'))
    case=next(row for row in cases if row['language']=='JAVA' and row['source']=='CODEFORCES')
    public=web.session.get(Submission,web.identifiers[0])
    public.code=case['code']
    public.originalLanguage=Language.JAVA
    synthetic=web.session.get(Submission,web.identifiers[1])
    synthetic.code=JAVA+'\n\n// synthetic test only\n'
    synthetic.originalLanguage=Language.JAVA
    next_id=synthetic.id+'-next'
    web.session.add(Submission(id=next_id,learnerId=synthetic.learnerId,problemId=synthetic.problemId,
        source=SourcePlatform.DIRECT,sourceSubmissionId=next_id,originalLanguage=Language.JAVA,code=synthetic.code))
    web.session.flush()
    web.session.add(EvalSetMember(evalSetId=web.set_id,submissionId=next_id,langGroup='JAVA',statusGroup='AC',codeSizeTercile=1,errorPosition='T1'))
    web.session.commit()
    clean=masked_source(case['code'],'JAVA')
    start=re.search(r'\bclass\s+FastReader\b',clean).start()
    opening=clean.index('{',start)
    depth,end=1,opening+1
    while depth:
        depth+=(clean[end]=='{')-(clean[end]=='}')
        end+=1
    region={'start':clean.count('\n',0,start)+1,'end':clean.count('\n',0,end)+1}
    server=make_server('127.0.0.1',0,web.app,threaded=False)
    thread=Thread(target=server.serve_forever,daemon=True)
    thread.start()
    root=Path(__file__).resolve().parents[2]
    env={**os.environ,'SCORING_TEST_URL':f'http://127.0.0.1:{server.server_port}','SCORING_TEST_SET':web.set_id,
         'SCORING_FIX_IDS':json.dumps([*web.identifiers,next_id]),'SCORING_FIX_REGION':json.dumps(region),
         'SCORING_TEST_OUT':str(root/'_review/workbench-fixes/screenshots')}
    try:
        result=subprocess.run([os.environ['SCORING_BROWSER_NODE'],str(root/'tests/scoring/browser/workbench_fixes.cjs')],env=env,capture_output=True,text=True,timeout=150)
        assert result.returncode==0,result.stdout+result.stderr
        records=effective_records(web.session,web.set_id,'hau')
        assert set(records)=={synthetic.id,next_id}
        assert all(record.checklist['schema_version']==4 for record,_ in records.values())
        assert all(quality.rubricConfigId=='v1.4' for _,quality in records.values())
        assert web.session.query(CalibrationRecord).join(QualityScore,QualityScore.id==CalibrationRecord.qualityScoreId).filter(QualityScore.submissionId==public.id).count()==0
    finally:
        server.shutdown()
        thread.join(timeout=5)
        server.server_close()
