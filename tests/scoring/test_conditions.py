"""Current schema 3 contracts; original schemas retain their own test suite."""
import copy
import csv
import io
import json
from pathlib import Path

import pytest
from scoring_helpers import login, score_form, score_path, token
from sqlalchemy import select

from app.models.label import EvidenceLine
from app.scoring.conditions import (
    CATALOG,
    CONDITIONS,
    condition_catalog,
    prepare_score,
    validate_criterion,
)
from app.scoring.export import CSV_COLUMNS, export_scores_csv
from app.scoring.rubric import CURRENT_RUBRIC
from app.scoring.service import ScoringRejected, save_score
from pipelines.calibration.condition_report import condition_agreement

pytestmark = pytest.mark.conditions


def answers():
    return {key: {'conditions': [f'{key}-L3-0' if key != 'B3' else 'B3-M8'], 'evidence': {}, 'extras': {}, 'unmatched': False, 'level': '1'} for key in ('B1','B2','B3')}


def form(criteria=None, **changes):
    return {'checklist': json.dumps({'schema_version': 3, 'criteria': criteria or answers()}), **changes}


def test_catalog_exact_split_grouping_and_source_text():
    generated = condition_catalog()
    assert generated == CATALOG
    for key in ('B1','B2'):
        for original in CURRENT_RUBRIC['criteria'][key]['levels']:
            rows = next(level['conditions'] for level in generated[key]['levels'] if level['id'] == original['id'])
            assert len(rows) == (len(original['when']) if original['id'] in ('1','2') else 1)
            assert [text for row in rows for text in row['text']] == original['when']
    assert set(CONDITIONS['B3']) == {f'B3-M{i}' for i in range(1,12)} | {'B3-L4-0'}
    assert [row['id'] for row in CATALOG['B1']['levels']] == ['1','2','3','4','N/A']
    assert set(CONDITIONS['B1']) == {'B1-L1-0','B1-L1-1','B1-L2-0','B1-L2-1','B1-L2-2','B1-L3-0','B1-L4-0','B1-LNA-0'}


@pytest.mark.parametrize('key,ids,expected', [('B1',['B1-L1-0','B1-L2-0'],'1'),('B2',['B2-L2-1','B2-L1-1'],'1'),('B3',['B3-M1','B3-M4','B3-M10'],'1'),('B1',['B1-LNA-0'],'N/A'),('B3',['B3-L4-0'],'4')])
def test_lowest_condition_wins_not_client_level(key,ids,expected):
    row = {'conditions':ids,'evidence':{id:[1] for id in ids},'extras':{id:{'names':'count'} for id in ids if CONDITIONS[key][id]['extra'] == 'names'},'unmatched':False,'level':'4'}
    assert validate_criterion(key,row,10)['level'] == expected


@pytest.mark.parametrize('key,clean,error', [('B1','B1-L3-0','B1-L2-0'),('B1','B1-LNA-0','B1-L4-0'),('B2','B2-L4-0','B2-L1-1'),('B3','B3-L4-0','B3-M10')])
def test_server_rejects_conflicting_choices(key,clean,error):
    with pytest.raises(ValueError,match='loại trừ'):
        validate_criterion(key,dict(answers()[key],conditions=[clean,error]),10)


@pytest.mark.parametrize('key,cid', [(key,cid) for key,rows in CONDITIONS.items() for cid,row in rows.items() if row['evidence_required']])
def test_every_low_condition_needs_its_own_lines(key,cid):
    row = dict(answers()[key], conditions=[cid], evidence={})
    with pytest.raises(ValueError,match='bằng chứng'):
        validate_criterion(key,row,10)


def test_each_low_condition_needs_lines_even_when_union_is_nonempty():
    row = dict(answers()['B3'],conditions=['B3-M1','B3-M2'],evidence={'B3-M1':[1]})
    with pytest.raises(ValueError,match='B3-M2'):
        validate_criterion('B3',row,10)


@pytest.mark.parametrize('key,cid,extra', [('B1','B1-L2-1','merge_reason'),('B2','B2-L1-0','names'),('B2','B2-L1-1','names'),('B2','B2-L2-0','names')])
def test_required_auxiliary_fields(key,cid,extra):
    row = dict(answers()[key],conditions=[cid],evidence={cid:[1]})
    with pytest.raises(ValueError):
        validate_criterion(key,row,10)
    row['extras']={cid:{extra:'Human explanation'}}
    assert validate_criterion(key,row,10)['extras'] == row['extras']


def test_unmatched_exclusive_notes_and_manual_low_evidence():
    row = {'conditions':[],'unmatched':True,'level':'2','evidence':{'unmatched':[1]}}
    with pytest.raises(ValueError,match='chưa bao phủ'):
        validate_criterion('B1',row,10)
    assert validate_criterion('B1',row,10,'Local uncovered case')['level'] == '2'
    with pytest.raises(ValueError,match='loại trừ'):
        validate_criterion('B1',dict(row,conditions=['B1-L3-0']),10,'note')
    with pytest.raises(ValueError,match='bằng chứng'):
        validate_criterion('B1',dict(row,evidence={}),10,'note')
    with pytest.raises(ValueError):
        validate_criterion('B2',dict(row,level='N/A'),10,'note')


ANCHORS=json.loads((Path(__file__).parents[1]/'fixtures/checklist/anchors.json').read_text())
ANCHOR_CHOICES={
 'B1.A1':['B1-L1-0'],'B1.A2':['B1-L2-0'],'B1.A3':['B1-L2-1'],'B1.A4':['B1-L3-0'],'B1.A5':['B1-L3-0'],'B1.A6':['B1-LNA-0'],
 'B2.A1':['B2-L3-0'],'B2.A2':['B2-L3-0'],'B2.A3':['B2-L1-1'],'B2.A4':['B2-L2-0'],'B2.A5':['B2-L1-0'],
 'B3.A1':['B3-M1'],'B3.A2':['B3-M3'],'B3.A3':['B3-M8'],'B3.A4':['B3-M2'],'B3.A5':['B3-L4-0'],'B3.A6':['B3-L4-0'],'B3.A7':['B3-L4-0']}


@pytest.mark.parametrize('case',ANCHORS,ids=[c['anchor'] for c in ANCHORS])
def test_18_anchor_examples_select_source_conditions(case):
    key=case['criterion']
    ids=ANCHOR_CHOICES[case['anchor']]
    row=dict(answers()[key],conditions=ids,evidence={cid:[1] for cid in ids},extras={cid:{CONDITIONS[key][cid]['extra']:'Named evidence'} for cid in ids if CONDITIONS[key][cid]['extra']})
    expected=case['expected'] if key!='B3' or case['anchor'] not in ('B3.A5','B3.A6','B3.A7') else '4'
    assert case['code'].strip()
    assert validate_criterion(key,row,len(case['code'].splitlines()))['level']==expected


def test_current_http_save_recalculates_union_and_exports(web):
    login(web)
    page=web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="conditions-data"' in page and 'data-conditions="true"' in page
    assert 'id="compact-data"' not in page and 'data-suggestion' not in page
    assert 'name="B1_level" value="1"' not in page
    assert 'dfn tabindex="0"' in page
    assert 'name="action" value="save" disabled' in page
    a=answers()
    a['B3'].update(conditions=['B3-M3','B3-M4'],evidence={'B3-M3':[1],'B3-M4':[2]},level='4')
    response=web.client.post(score_path(web),data={**form(a,B1_level='1',B3_level='4'),'csrf_token':token(web.client),'action':'save'})
    assert response.status_code==302
    from app.scoring.service import effective_records
    record,quality=effective_records(web.session,web.set_id,'hau')[web.identifiers[0]]
    assert record.checklist['schema_version']==3 and record.checklist['criteria']['B3']['level']=='2'
    assert set(web.session.scalars(select(EvidenceLine.lineNumber).where(EvidenceLine.qualityScoreId==quality.id,EvidenceLine.criterionId=='B3')))=={1,2}
    row=list(csv.DictReader(io.StringIO(export_scores_csv(web.session,web.set_id,'hau','hau').decode('utf-8-sig'))))[0]
    assert json.loads(row['conditions_B3'])==['B3-M3','B3-M4']
    assert row['B3_suggested']=='' and row['override_reason']=='{}'
    assert tuple(row)[-3:]==('conditions_B1','conditions_B2','conditions_B3')
    assert tuple(row)==CSV_COLUMNS
    reopened=web.client.get(score_path(web)).get_data(as_text=True)
    assert '"schema_version": 3' in __import__('html').unescape(reopened)


def test_invalid_current_save_is_atomic(web):
    a=answers()
    a['B3'].update(conditions=['B3-M1','B3-M2'],evidence={'B3-M1':[1]})
    with pytest.raises(ScoringRejected,match='B3-M2'):
        save_score(web.session,web.set_id,web.identifiers[0],'hau',form(a))
    from app.scoring.service import effective_records
    assert effective_records(web.session,web.set_id,'hau')=={}


def test_schema_2_record_reopens_and_keeps_schema(web,monkeypatch):
    from importlib import import_module
    service=import_module('app.scoring.service')
    with monkeypatch.context() as patch:
        patch.setattr(service,'uses_conditions',lambda current:False)
        record=save_score(web.session,web.set_id,web.identifiers[0],'hau',score_form())
    assert record.checklist['schema_version']==2
    login(web)
    page=web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="compact-data"' in page and 'id="conditions-data"' not in page
    save_score(web.session,web.set_id,web.identifiers[0],'hau',score_form())
    assert record.checklist['schema_version']==2


def test_agreement_conditions_and_exact_and_overlap_lines():
    a=answers()
    a['B3'].update(conditions=['B3-M4'],evidence={'B3-M4':[1,2]})
    b=copy.deepcopy(a)
    b['B3']['evidence']['B3-M4']=[2,3]
    def csvrow(value):
        return {'checklist':json.dumps(prepare_score(form(value),'x\nx\nx').checklist)}
    report=condition_agreement({'one':csvrow(a)},{'one':csvrow(b)},['one'])
    row=next(r for r in report['condition_agreement'] if r['condition']=='B3-M4')
    assert row['both_selected']==1 and row['only_a']==row['only_b']==0
    assert row['line_exact_agreement_pct']==0 and row['line_jaccard_pct']==pytest.approx(100/3)


@pytest.mark.parametrize('key,cid', [(key,cid) for key in CONDITIONS for cid in CONDITIONS[key]])
def test_every_generated_condition_alone_preserves_its_level(key,cid):
    condition = CONDITIONS[key][cid]
    row = dict(answers()[key], conditions=[cid], evidence={cid:[1]},
               extras={cid:{condition['extra']:'Human evidence'}} if condition['extra'] else {})
    assert validate_criterion(key,row,10)['level'] == condition['level']


@pytest.mark.parametrize('version', ['v1.1','v1.2'])
def test_historical_rubric_versions_open_edit_export_under_real_selector(web,monkeypatch,version):
    from app.scoring.service import RUBRIC
    with monkeypatch.context() as previous:
        previous.setitem(RUBRIC, 'rubricConfigId', version)
        record = save_score(web.session,web.set_id,web.identifiers[0],'hau',score_form(B1_rationale='Original rationale'))
    assert record.checklist is None
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'conditions-data' not in page and 'Original rationale' in page
    record = save_score(web.session,web.set_id,web.identifiers[0],'hau',score_form(B1_rationale='Still historical'))
    row = list(csv.DictReader(io.StringIO(export_scores_csv(web.session,web.set_id,'hau','hau').decode('utf-8-sig'))))[0]
    assert row['rubricVersion'] == version and row['checklist'] == ''
    assert row['rationale'] == 'B1: Still historical'
    assert row['conditions_B1'] == row['conditions_B2'] == row['conditions_B3'] == ''


def test_advisory_hints_exclude_loop_counters_symbols_and_common_literals():
    from app.scoring.code_aids import analyze_code
    from app.scoring.conditions_view import advisory_names, advisory_numbers
    code = 'c=0\nwhile True:\n    c += 1\n    x = int(input())\n    a = 7\n    print(x,a)'
    hints = analyze_code(code,'PYTHON')
    names = advisory_names(code,'PYTHON',hints['declarations'],{'symbols':['x']})
    assert {n['name'] for n in names} == {'a'}
    assert advisory_numbers(code,'PYTHON') == [{'value':'7','line':5}]


def test_condition_report_markdown_includes_selection_and_line_denominators():
    from pipelines.calibration.rendering import render_condition_agreement
    a = answers()
    a['B3'].update(conditions=['B3-M4'], evidence={'B3-M4':[1]})
    raw = {'checklist':json.dumps(prepare_score(form(a),'x').checklist)}
    report = condition_agreement({'one':raw},{'one':raw},['one'])
    markdown = render_condition_agreement(report['condition_agreement'])
    assert 'Cùng tick' in markdown and 'Chỉ A' in markdown
    assert 'B3-M4' in markdown and '% Jaccard dòng' in markdown



def test_old_schema_2_csv_keeps_even_empty_override_reason_keys(web,monkeypatch):
    from importlib import import_module
    service = import_module('app.scoring.service')
    with monkeypatch.context() as previous:
        previous.setattr(service,'uses_conditions',lambda current:False)
        record = save_score(web.session,web.set_id,web.identifiers[0],'hau',score_form())
    row = list(csv.DictReader(io.StringIO(export_scores_csv(web.session,web.set_id,'hau','hau').decode('utf-8-sig'))))[0]
    assert json.loads(row['override_reason']) == {key:value['override_reason'] for key,value in record.checklist['criteria'].items()}
    assert set(json.loads(row['override_reason'])) == {'B1','B2','B3'}
    assert json.loads(row['override_reason'])['B2'] == ''


@pytest.mark.parametrize('value',[None,[],{'B1':None},{'B1':{'conditions':True,'evidence':[],'extras':[]}}])
def test_rejected_payload_view_is_safe_and_recoverable(value):
    from app.scoring.conditions_view import condition_view
    view = condition_view({'checklist':json.dumps({'schema_version':3,'criteria':value})})
    assert isinstance(view,dict)
    assert all(isinstance(row['conditions'],list) and isinstance(row['evidence'],dict) for row in view.values())



def test_original_schema_1_record_still_opens_edits_exports_under_real_selector(web,monkeypatch):
    from importlib import import_module

    from scoring_helpers import checklist_answers
    service = import_module('app.scoring.service')
    original_form = score_form(checklist=json.dumps(checklist_answers()),B1_rationale='Original schema one')
    with monkeypatch.context() as previous:
        previous.setattr(service,'uses_conditions',lambda current:False)
        previous.setattr(service,'uses_compact',lambda current:False)
        record = save_score(web.session,web.set_id,web.identifiers[0],'hau',original_form)
    assert record.checklist.get('schema_version') is None
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="checklist-data"' in page and 'id="conditions-data"' not in page
    record = save_score(web.session,web.set_id,web.identifiers[0],'hau',original_form)
    assert record.checklist.get('schema_version') is None
    row = list(csv.DictReader(io.StringIO(export_scores_csv(web.session,web.set_id,'hau','hau').decode('utf-8-sig'))))[0]
    assert row['rationale'] == 'B1: Original schema one'
    assert row['conditions_B1'] == row['conditions_B2'] == row['conditions_B3'] == ''
