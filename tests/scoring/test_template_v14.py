"""Current v1.4 contracts, real version defaults and historical isolation."""
import csv
import io
import json
from copy import deepcopy

import pytest
from scoring_helpers import login, score_path

from app.models.label import QualityScore
from app.scoring.code_aids import analyze_code
from app.scoring.conditions import prepare_score, validate_criterion
from app.scoring.export import export_scores_csv
from app.scoring.indentation import indentation_summary
from app.scoring.rubric import LATEST_RUBRIC, load_rubric
from app.scoring.rubric_repository import RubricRepository, audit_summary
from app.scoring.rubric_seed import RubricSeedOptions, seed_rubric
from app.scoring.rubric_source import ROOT, compile_source
from app.scoring.service import RUBRIC, ScoringRejected, save_score
from app.scoring.template_regions import dead_sites, template_candidates

pytestmark = pytest.mark.rubric_v14

JAVA = '''class FastReader {
 InputStream in = System.in; byte[] buffer = new byte[1024]; int ptr=0;
 int read() throws IOException { return in.read(); }
 int nextInt() throws IOException { int c=read(); while(c<=32)c=read(); int n=0; while(c>32){n=n*10+c-'0';c=read();} return n; }
}
class Main { public static void main(String[] args) { System.out.println(1); } }
'''
CPP = '''// solve() is below
int gcd(int a, int b)
{
 return b ? gcd(b, a % b) : a;
}
int main(){ const char* s="{"; return 0; }
'''


def form(mask=None, version='v1.4', schema=4):
    criteria = {k: {'conditions': [f'{k}-L3-0' if k != 'B3' else 'B3-M9'], 'evidence': {}, 'extras': {}, 'unmatched': False} for k in ('B1', 'B2', 'B3')}
    return {'checklist': json.dumps({'schema_version': schema, 'version': version, 'criteria': criteria, **({'template_mask': mask} if mask else {})})}


def test_source_parameters_and_weights_are_isolated():
    generated = compile_source(ROOT/'docs/barem/barem_v1.4.md').model_dump()
    assert generated == LATEST_RUBRIC
    old = deepcopy(load_rubric('v1.3')['parameters'])
    new = deepcopy(generated['parameters'])
    assert new.pop('template_excluded_from') == ['B1', 'B2', 'B3']
    old.pop('template_excluded_from')
    assert new == old
    weights = list(csv.DictReader((ROOT/'seeds/rubric_weight.csv').open(encoding='utf-8')))
    assert {r['criterionId']: r['weight'] for r in weights if r['rubricConfigId'] == 'v1.4'} == {'B1': '1.5', 'B2': '1', 'B3': '0.5', 'B4': '1'}
    assert RUBRIC['rubricConfigId'] == 'v1.4'


@pytest.mark.parametrize('code,language,expected', [
    (JAVA, 'JAVA', [(1, 5)]),
    (JAVA.replace('FastReader', 'Anything'), 'JAVA', [(1, 5)]),
    (CPP, 'CPP', [(2, 5)]),
    ('import sys\nread = sys.stdin.buffer.readline\nn=int(read())', 'PYTHON', [(2, 2)]),
    ('import sys\ninput = sys.stdin.readline\ndef I(): return int(input())\ndef MI(): return map(int,input().split())\ndef LI(): return list(MI())\nn=I()', 'PYTHON', [(2, 2), (3, 3), (4, 4), (5, 5)]),
    ('int cost[10];\nint gcd(int a,int b){return cost[a]+b;}\nint main(){}', 'CPP', []),
    ('int gcd(int a,int b)\n{\n return a+b;\n', 'CPP', []),
    ('int algorithm(int n){return n;}\nint gcd(int a,int b){return a+b;}\nint main(){}', 'CPP', []),
    ('int gcd(int a,int b){return a+b;} int main(){}', 'CPP', []),
])
def test_detector_candidates_only(code, language, expected):
    assert [(r['start'], r['end']) for r in template_candidates(code, language)] == expected
    assert all(r['reason'] for r in template_candidates(code, language))


def test_confirmed_mask_only_filters_hints():
    assert template_candidates(JAVA.replace('return n;', 'return n-1;'), 'JAVA') == []
    assert template_candidates('def I(): return int(input())-1\nn=I()', 'PYTHON') == []
    assert [(r['start'], r['end']) for r in template_candidates('I = lambda: int(input())\nMI = lambda: map(int,input().split())\nLI = lambda: list(MI())\nn=I()', 'PYTHON')] == [(1, 1), (2, 2), (3, 3)]
    unconfirmed = analyze_code(CPP, 'CPP', confirmed=set())
    confirmed = analyze_code(CPP, 'CPP', confirmed=set(range(2, 6)))
    assert unconfirmed['code_lines'] > confirmed['code_lines']
    assert not any(2 <= row['line'] <= 5 for row in confirmed['declarations'])
    assert not any(2 <= n <= 5 for n in confirmed['included'])


@pytest.mark.parametrize('gap,sites', [('\n', 1), ('\n// explanation\n', 1), ('\nint live=1;\n', 2)])
def test_d10_groups_human_evidence(gap, sites):
    code = '// int unused=1;\n' + gap + '// return 0;'
    assert len(dead_sites(code, 'CPP', [1, len(code.splitlines())])) == sites


def test_original_18_anchors_plus_new_m4():
    from test_conditions import ANCHOR_CHOICES, ANCHORS
    for case in ANCHORS:
        key = case['criterion']
        ids = ANCHOR_CHOICES[case['anchor']]
        from app.scoring.conditions import CONDITIONS
        row = {'conditions': ids, 'evidence': {cid: [1] for cid in ids}, 'extras': {cid: {CONDITIONS[key][cid]['extra']: 'Named evidence'} for cid in ids if CONDITIONS[key][cid]['extra']}, 'unmatched': False}
        expected = case['expected'] if case['anchor'] not in ('B3.A5', 'B3.A6', 'B3.A7') else '4'
        assert validate_criterion(key, row, len(case['code'].splitlines()))['level'] == expected
    case = json.loads((ROOT/'tests/fixtures/checklist/anchor_m4_v14.json').read_text(encoding='utf-8'))
    assert len(dead_sites(case['code'], case['language'], case['evidence'])) == 1
    assert validate_criterion('B3', {'conditions': case['conditions'], 'evidence': {'B3-M4': case['evidence']}, 'extras': {}, 'unmatched': False}, len(case['code'].splitlines()))['level'] == case['expected']
    assert 'D10' in LATEST_RUBRIC['criteria']['B3']['anchors'][-1]['meaning']


def test_mask_conflict_is_rejected_without_deleting_evidence():
    incoming = form({'confirmed': [{'start': 1, 'end': 2, 'source': 'manual'}], 'kept': []})
    payload = json.loads(incoming['checklist'])
    payload['criteria']['B3'] = {'conditions': ['B3-M4'], 'evidence': {'B3-M4': [2]}, 'extras': {}, 'unmatched': False}
    incoming['checklist'] = json.dumps(payload)
    before = deepcopy(incoming)
    with pytest.raises(ValueError, match='dòng 2'):
        prepare_score(incoming, 'a=1\nb=2\n', version='v1.4')
    assert incoming == before


def test_indentation_context_is_original_and_mask_filters_only_results():
    code = 'int main(){\n if(true){\n    int x=1;\n }\n}\n'
    original = indentation_summary(code, 'CPP')
    masked = indentation_summary(code, 'CPP', {3})
    assert masked['depth'] == [row for row in original['depth'] if row['line'] != 3]
    assert not indentation_summary('int main(){\n', 'CPP')['known']


def test_new_records_masks_independent_and_conflict_is_atomic(web):
    mask = {'confirmed': [{'start': 1, 'end': 2, 'source': 'manual'}], 'kept': ['3:3']}
    record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', form(mask))
    other = save_score(web.session, web.set_id, web.identifiers[0], 'khoi', form())
    assert web.session.get(QualityScore, record.qualityScoreId).rubricConfigId == 'v1.4'
    assert record.checklist['schema_version'] == 4
    assert record.checklist['template_mask'] == mask
    assert other.checklist['template_mask'] == {'confirmed': [], 'kept': []}
    before = deepcopy(record.checklist)
    bad = json.loads(form(mask)['checklist'])
    bad['criteria']['B3'] = {'conditions': ['B3-M4'], 'evidence': {'B3-M4': [1]}, 'extras': {}, 'unmatched': False}
    with pytest.raises(ScoringRejected, match='xung đột'):
        save_score(web.session, web.set_id, web.identifiers[0], 'hau', {'checklist': json.dumps(bad)})
    assert record.checklist == before
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="template-controls"' in page and 'Khoanh template' in page
    assert 'Phép thử dòng trống' in page and 'Mở đề trước' in page
    rows = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, 'hau', 'hau').decode('utf-8-sig'))))
    assert rows[0]['rubricVersion'] == 'v1.4'
    assert json.loads(rows[0]['conditions_B3']) == ['B3-M9']


def test_v13_reopens_edits_and_exports_original_version(web, monkeypatch):
    from datetime import UTC, datetime
    with monkeypatch.context() as patch:
        patch.setitem(RUBRIC, 'rubricConfigId', 'v1.3')
        record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', form(version='v1.3', schema=3))
    original = deepcopy(record.checklist)
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'Barem v1.3' in page and 'id="template-controls"' not in page
    save_score(web.session, web.set_id, web.identifiers[0], 'hau', form(version='v1.3', schema=3))
    assert record.checklist == original
    assert web.session.get(QualityScore, record.qualityScoreId).rubricConfigId == 'v1.3'
    assert 'v1.3' in export_scores_csv(web.session, web.set_id, 'hau', 'hau').decode('utf-8-sig')
    record.submittedAt = datetime.now(UTC)
    web.session.flush()
    correction = save_score(web.session, web.set_id, web.identifiers[0], 'hau', form(version='v1.3', schema=3))
    assert correction.correctionOfId == record.id
    assert web.session.get(QualityScore, correction.qualityScoreId).rubricConfigId == 'v1.3'
    assert correction.checklist['schema_version'] == 3


def test_v14_additive_seed_fingerprints_all_old_scoring_tables(web, monkeypatch):
    from sqlalchemy import text
    with monkeypatch.context() as patch:
        patch.setitem(RUBRIC, 'rubricConfigId', 'v1.3')
        save_score(web.session, web.set_id, web.identifiers[0], 'hau', form(version='v1.3', schema=3))
    web.session.execute(text('DELETE FROM rubric_weight WHERE "rubricConfigId"=\'v1.4\''))
    web.session.execute(text("DELETE FROM rubric_config WHERE id='v1.4'"))
    before = RubricRepository(web.session).snapshot(include_details=True)
    web.session.commit()
    report = seed_rubric(web.session, RubricSeedOptions(ROOT/'seeds', version='v1.4'))
    assert report['before'] == report['legacy_after'] == audit_summary(before)
    assert report['legacy_unchanged']
    assert report['after']['rubric_config']['count'] == report['before']['rubric_config']['count'] + 1
    assert report['after']['rubric_weight']['count'] == report['before']['rubric_weight']['count'] + 4
    for table in ('calibration_record', 'quality_score', 'criterion_score', 'evidence_line'):
        assert report['before'][table] == report['after'][table]
