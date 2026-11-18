"""Synthetic PostgreSQL migration/ingest tests; no production IDs or data."""
import copy

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.models import (
    CalibrationRecord,
    CriterionScore,
    EvalSet,
    EvidenceLine,
    Learner,
    NormalizationJournal,
    NormalizationScoreSnapshot,
    Problem,
    QualityScore,
    Submission,
)
from app.models.types import DataTier, Language, License, ScorerType, SourcePlatform
from app.seeding.seed_loader import load_seed
from app.warehouse.doubled_newlines import RULE
from app.warehouse.normalization import (
    digest,
    migrate_manifest,
    record_snapshot,
    records_digest,
)
from app.warehouse.openr1.repository import insert_batch, validate_identities


@pytest.fixture
def norm(warehouse_session):
    s = warehouse_session
    from pathlib import Path
    load_seed(s, Path(__file__).resolve().parents[2] / "seeds")
    with s.begin():
        s.add(Problem(id="norm-problem", title="Synthetic", statement="fixture", sourcePlatform=SourcePlatform.CODEFORCES,
                      sourceId="norm-problem", license=License.MIT, tier=DataTier.BULK))
        s.add(Learner(id="norm-learner", source=SourcePlatform.CODEFORCES, sourceUserId="norm-learner"))
    return s


def add_source(s, sid="norm-source", code=None, scored=False, version="v1.1"):
    code = code if code is not None else "".join(f"line{i}\n\n" for i in range(12))
    with s.begin():
        s.add(Submission(id=sid, learnerId="norm-learner", problemId="norm-problem", source=SourcePlatform.CODEFORCES,
                         sourceSubmissionId=sid, originalLanguage=Language.JAVA, code=code, codeSizeBytes=len(code.encode())))
        s.flush()
        if scored:
            s.add(QualityScore(id=sid+"-q", submissionId=sid, scorerType=ScorerType.HUMAN, scorerId="test", rubricConfigId=version, comparable=True, weightedTotal=.5))
            s.flush()
            s.add(CriterionScore(qualityScoreId=sid+"-q", criterionId="B3", rubricConfigId=version, score=1))
            s.flush()
            s.add_all(EvidenceLine(qualityScoreId=sid+"-q", criterionId="B3", lineNumber=n) for n in [1,2,5])
    return sid


def manifest(s, *ids):
    from app.warehouse.doubled_newlines import preview_doubled_lf
    entries = []
    with s.begin():
        for sid in ids:
            code = s.get(Submission, sid).code
            records = [record_snapshot(s,qid) for qid in s.scalars(select(QualityScore.id).where(QualityScore.submissionId==sid).order_by(QualityScore.id))]
            entries.append({"id":sid,"sha256_before":digest(code),"sha256_after":digest(preview_doubled_lf(code)),"records_sha256":records_digest(records)})
    return {"rule":RULE,"submissions":entries}


def test_apply_snapshots_even_evidence_journal_and_repeat(norm):
    s=norm
    sid=add_source(s,scored=True)
    approved=manifest(s,sid)
    result=migrate_manifest(s,approved,apply=True)
    assert result["pending_review"][0]["line"]==2
    with s.begin():
        journal=s.get(NormalizationJournal,(sid,RULE))
        assert journal.sha256Before==approved['submissions'][0]['sha256_before']
        assert journal.sha256After==digest(s.get(Submission,sid).code)
        assert journal.appliedAt is not None
        snapshot=s.get(NormalizationScoreSnapshot,(sid,RULE,sid+'-q'))
        assert [e['lineNumber'] for e in snapshot.payload['evidence']]==[1,2,5]
        assert snapshot.payload['quality_score']['weightedTotal']==.5
        assert s.get(CriterionScore,(sid+'-q','B3')).score==1
        assert list(s.scalars(select(EvidenceLine.lineNumber).where(EvidenceLine.qualityScoreId==sid+'-q').order_by(EvidenceLine.lineNumber)))==[1,3]
    assert migrate_manifest(s,approved,apply=True)['submissions'][0]['status']=='already_applied'
    with s.begin():
        assert s.scalar(select(func.count()).select_from(NormalizationScoreSnapshot))==1


def test_journal_enforces_once_even_when_output_still_matches_rule(norm):
    s=norm
    sid=add_source(s,code='\n'*40)
    approved=manifest(s,sid)
    migrate_manifest(s,approved,apply=True)
    migrate_manifest(s,approved,apply=True)
    with s.begin():
        assert s.get(Submission,sid).code=='\n'*20
        assert s.scalar(select(func.count()).select_from(NormalizationJournal))==1


def test_manifest_failure_rolls_back_whole_batch(norm):
    s=norm
    first=add_source(s,'norm-a')
    second=add_source(s,'norm-b')
    approved=manifest(s,first,second)
    approved['submissions'][1]['sha256_before']='0'*64
    with pytest.raises(ValueError,match='hash'):
        migrate_manifest(s,approved,apply=True)
    with s.begin():
        assert s.scalar(select(func.count()).select_from(NormalizationJournal))==0
        assert digest(s.get(Submission,first).code)==approved['submissions'][0]['sha256_before']


def test_score_drift_and_v14_gate_fail_closed(norm):
    s=norm
    sid=add_source(s,scored=True)
    approved=manifest(s,sid)
    with s.begin():
        s.get(QualityScore,sid+'-q').weightedTotal=.6
    with pytest.raises(ValueError,match='Scoring records changed'):
        migrate_manifest(s,approved,apply=True)
    with s.begin():
        # Remove criterion with composite FK before changing rubric.
        s.execute(text('DELETE FROM criterion_score WHERE "qualityScoreId"=:id'),{'id':sid+'-q'})
        s.get(QualityScore,sid+'-q').rubricConfigId='v1.4'
    with pytest.raises(ValueError,match='v1.4'):
        migrate_manifest(s,approved,apply=True)


def test_ingest_normalizes_and_reingest_never_restores_raw(norm):
    s=norm
    raw='x\n\n'*12
    values={'id':'norm-ingest','learnerId':'norm-ingest-learner','problemId':'norm-problem','source':SourcePlatform.CODEFORCES,
            'sourceSubmissionId':'norm-ingest','originalLanguage':Language.JAVA,'code':raw,'codeSizeBytes':len(raw)}
    validate_identities(s,[],[values])
    insert_batch(s,[],[values])
    validate_identities(s,[],[values])
    insert_batch(s,[],[values])
    with s.begin():
        assert s.get(Submission,values['id']).code=='x\n'*12
        assert s.scalar(select(func.count()).select_from(NormalizationJournal))==1
        assert values['code']==raw
    changed=copy.deepcopy(values)
    changed['code']='different'
    with pytest.raises(ValueError,match='journaled source'):
        insert_batch(s,[],[changed])


@pytest.mark.parametrize('table',['normalization_journal','normalization_score_snapshot'])
@pytest.mark.parametrize('verb',['DELETE FROM','UPDATE'])
def test_audit_is_append_only(norm,table,verb):
    s=norm
    sid=add_source(s,scored=True)
    migrate_manifest(s,manifest(s,sid),apply=True)
    with pytest.raises(DBAPIError,match='append-only'), s.begin():
        s.execute(text(f'{verb} {table}'+(' SET rule=rule' if verb=='UPDATE' else '')))


def test_live_checklist_and_mask_conversion_preserves_original_snapshot(norm):
    s=norm
    sid=add_source(s,scored=True,version='v1.3')
    original={'version':'v1.3','schema_version':3,'criteria':{'B3':{'level':'1','conditions':['M2'],
        'evidence':{'M2':[1,2,5]}}},'template_mask':{'confirmed':[{'start':7,'end':11,'source':'manual'}],'kept':['manual:13:17']}}
    with s.begin():
        s.add(EvalSet(id='norm-gold',role='GOLD',randomSeed=1,scriptGitSha='test',manifest={}))
        s.flush()
        s.add(CalibrationRecord(id='norm-cal',qualityScoreId=sid+'-q',evalSetId='norm-gold',phase='GOLD',checklist=copy.deepcopy(original)))
    migrate_manifest(s,manifest(s,sid),apply=True)
    with s.begin():
        checklist=s.get(CalibrationRecord,'norm-cal').checklist
        assert checklist['criteria']['B3']['evidence']['M2']==[1,3]
        assert checklist['criteria']['B3']['level']=='1'
        assert checklist['template_mask']=={'confirmed':[{'start':4,'end':6,'source':'manual'}],'kept':['manual:7:9']}
        snap=s.get(NormalizationScoreSnapshot,(sid,RULE,sid+'-q')).payload
        assert snap['calibration_records'][0]['checklist']==original


def test_dry_run_connection_is_read_only(app):
    # Use a genuinely fresh connection: SET TRANSACTION cannot change an outer
    # fixture transaction that has already written data.
    from app.extensions import db
    with app.app_context(), Session(db.engine) as s:
        with pytest.raises(ValueError,match='missing'):
            migrate_manifest(s,{'rule':RULE,'submissions':[{'id':'absent-synthetic-source','sha256_before':'0'*64,'sha256_after':'1'*64,'records_sha256':'2'*64}]})


def test_ingest_cannot_bypass_approval_for_existing_doubled_code(norm):
    s=norm
    sid=add_source(s)
    with s.begin():
        sub=s.get(Submission,sid)
        row={k:getattr(sub,k) for k in ('id','learnerId','problemId','source','sourceSubmissionId','originalLanguage','code')}
    with pytest.raises(ValueError,match='approved data migration'):
        insert_batch(s,[],[row])


def test_codenet_upsert_normalizes_once(norm):
    from app.warehouse.codenet_upsert import upsert_batch
    s=norm
    problem={'id':'codenet-normp','sourceId':'normp','sourcePlatform':SourcePlatform.CODENET,'title':'Synthetic','statement':'Fixture','license':License.MIT}
    row={'id':'codenet:norm-ingest','sourceSubmissionId':'norm-ingest','learnerId':'codenet:norm-user','problemId':problem['id'],
         'source':SourcePlatform.CODENET,'originalLanguage':Language.CPP,'code':'x\n\n'*12,'codeSizeBytes':36}
    upsert_batch(s,problem,[row])
    upsert_batch(s,problem,[row])
    with s.begin():
        assert s.get(Submission,row['id']).code=='x\n'*12
        assert s.scalar(select(func.count()).select_from(NormalizationJournal))==1


def test_selection_excludes_partial_but_not_short_patterns(norm):
    from app.labeling.mixed_repository import openr1_rows
    from app.labeling.repository import candidate_rows
    s=norm
    short=add_source(s,'norm-short','x\n\nx')
    partial=add_source(s,'norm-partial','x\n\n'*8+'x\ny\n'*2)
    with s.begin():
        assert {r.id for r in openr1_rows(s)}=={short}
        for sid in (short,partial):
            s.get(Submission,sid).source=SourcePlatform.CODENET
    with s.begin():
        assert {r.id for r in candidate_rows(s,None)}=={short}
