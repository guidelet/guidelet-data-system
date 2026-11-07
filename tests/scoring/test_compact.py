"""Compact schema 2: human confirmations, conditional validation and old records."""
import copy
import json
from pathlib import Path

import pytest
from scoring_helpers import (
    checklist_answers,
    compact_answers,
    login,
    score_form,
    score_path,
)

from app.scoring.compact import (
    GROUPS,
    SUGGESTERS,
    b1_active_fields,
    parse_lines,
    prepare_score,
    preview,
    validate_criterion,
)
from app.scoring.service import ScoringRejected, save_score
from pipelines.calibration.checklist_report import question_answers

CODE = '\n'.join('value += 1' for _ in range(40))
ANCHORS = json.loads((Path(__file__).parents[1] / 'fixtures/checklist/anchors.json').read_text())


@pytest.mark.parametrize('case', ANCHORS, ids=[c['anchor'] for c in ANCHORS])
def test_all_18_compact_anchor_fixtures(case):
    key = case['criterion']
    a = copy.deepcopy(case['answers'])
    expected = case['expected']
    if key == 'B1':
        a.pop('blank_changes')
    if key == 'B3':
        a = {'items': a['items'], 'reviewed_groups': [g[0] for g in GROUPS]}
        # Explicit compact requirement: no marked item means 4, without extra flags.
        if not any(item['present'] for item in a['items'].values()):
            expected = '4'
    a = validate_criterion(key, a, len(case['code'].splitlines()), parse_lines)
    assert SUGGESTERS[key]().suggest(a).level == expected


@pytest.mark.parametrize('count,mixed,inconsistent,repeat,expected', [
    (15, False, False, 0, False), (16, False, False, 0, True),
    (30, True, False, 0, False), (30, False, True, 0, False),
    (30, False, False, 2, False),
])
def test_b1_server_uses_same_visibility_predicate(count, mixed, inconsistent, repeat, expected):
    a = compact_answers()['B1']
    a.update(code_lines=count, mixed=mixed, inconsistent=inconsistent, repeat_count=repeat,
             repeat_lines='1,2', merge_reason='Distinct contexts')
    active = b1_active_fields(a)
    assert ('units' in active) == expected
    result = validate_criterion('B1', {k: v for k, v in a.items() if k in active}, 40, parse_lines)
    assert ('units' in result) == expected
    assert ('repeat_lines' in result) == bool(repeat)
    hidden = dict(a, units='stale', reused=None) if not expected else dict(a)
    if not repeat:
        hidden.update(repeat_lines='invalid hidden input', mergeable=None, merge_reason=None)
    assert validate_criterion('B1', hidden, 40, parse_lines) == result
    for required in active:
        with pytest.raises(ValueError):
            validate_criterion('B1', {k: v for k, v in result.items() if k != required}, 40, parse_lines)


def test_b2_confirmation_and_expression_lines_conditional():
    a = compact_answers()['B2']
    a.pop('expression_lines')
    assert validate_criterion('B2', a, 40, parse_lines)['names_reviewed']
    for patch in ({'names_reviewed': False}, {'hard_expression': True}):
        with pytest.raises(ValueError):
            validate_criterion('B2', dict(a, **patch), 40, parse_lines)


def test_b3_six_explicit_confirmations_and_direct_item_levels():
    a = compact_answers()['B3']
    assert SUGGESTERS['B3']().suggest(a).level == '4'
    assert {mid for g in GROUPS for mid in g[2]} == {f'M{i}' for i in range(1, 12)}
    for group in a['reviewed_groups']:
        with pytest.raises(ValueError, match='6 nhóm'):
            validate_criterion('B3', dict(a, reviewed_groups=[g for g in a['reviewed_groups'] if g != group]), 40, parse_lines)
    for mid, level in [('M2', '1'), ('M4', '2'), ('M8', '3')]:
        b = copy.deepcopy(a)
        b['items'][mid] = {'present': True, 'lines': ''}
        with pytest.raises(ValueError, match='cần dòng'):
            validate_criterion('B3', b, 40, parse_lines)
        b['items'][mid]['lines'] = '2'
        assert SUGGESTERS['B3']().suggest(validate_criterion('B3', b, 40, parse_lines)).level == level
    with pytest.raises(ValueError):
        validate_criterion('B3', dict(a, dead_sites=1), 40, parse_lines)


def test_suggested_mode_recomputes_stale_client_grade_manual_needs_reason():
    form = score_form(B1_selection_mode='suggested', B1_level='1', B1_override_reason='')
    p = prepare_score(form, CODE)
    assert p.form['B1_level'] == 'NOT_APPLICABLE_BY_RUBRIC'
    assert p.checklist['criteria']['B1']['override_reason'] == ''
    form.update(B1_selection_mode='manual')
    with pytest.raises(ValueError, match='khác mức gợi ý'):
        prepare_score(form, CODE)
    form.update(B1_override_reason='Manual review', B1_evidence='1')
    p = prepare_score(form, CODE)
    assert p.form['B1_level'] == '1'
    assert p.checklist['criteria']['B1']['override_reason'] == 'Manual review'
    assert p.form['B1_rationale'] == ''


def test_evidence_unions_are_editable_and_survive_answer_changes():
    a = compact_answers()
    a['B1'].update(repeat_count=2, repeat_lines='1..3,2', mergeable=True)
    a['B2'].update(hard_expression=True, expression_lines='4,5')
    a['B3']['items']['M4'] = {'present': True, 'lines': '5..7'}
    form = score_form(checklist=json.dumps(a))
    p = prepare_score(form, CODE)
    assert [p.form[f'{key}_evidence'] for key in SUGGESTERS] == ['1,2,3', '4,5', '5,6,7']
    form.update(B3_evidence_mode='linked', B3_evidence_overrides=json.dumps({'added': [10], 'removed': [6]}))
    a['B3']['items']['M4']['lines'] = '6..8'
    form['checklist'] = json.dumps(a)
    assert prepare_score(form, CODE).form['B3_evidence'] == '7,8,10'
    a['B1']['repeat_count'] = 0  # Hidden stale repeat lines no longer supply evidence.
    form['checklist'] = json.dumps(a)
    assert prepare_score(form, CODE).form['B1_evidence'] == ''


def test_partial_preview_does_not_block_other_criteria():
    a = compact_answers()
    a['B3']['reviewed_groups'] = []
    result = preview(a, CODE)
    assert result['B1']['suggestion'].level == 'N/A'
    assert 'error' in result['B3']


def test_new_json_exports_questions_without_removed_controls():
    p = prepare_score(score_form(), CODE)
    result = question_answers({'checklist': json.dumps(p.checklist)})
    assert 'B1.Q3' not in result and 'B1.Q5' not in result and 'B1.Q6' not in result
    assert 'B3.Q1.compact' in result and 'B3.Q1' not in result
    assert result['B3.M2'] is False


def test_historical_v13_record_keeps_original_template_validator_and_rationale(web, monkeypatch):
    from importlib import import_module
    service = import_module("app.scoring.service")
    with monkeypatch.context() as m:
        m.setattr(service, 'uses_compact', lambda current: False)
        record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(checklist=json.dumps(checklist_answers()), B1_rationale='Historical rationale'))
    assert record.checklist.get('schema_version') is None
    original = copy.deepcopy(record.checklist)
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="checklist-data"' in page and 'id="compact-data"' not in page
    assert "Nhận xét nhanh" in page and "Initial private notes" in page
    assert '<section class="drawer-criterion" data-criterion="B1">' in page
    with pytest.raises(ScoringRejected):
        save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    assert record.checklist == original
    record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(checklist=json.dumps(checklist_answers()), B1_rationale='Still historical'))
    assert record.checklist.get('schema_version') is None


def test_new_template_has_only_compact_controls_and_restores_manual_error_state(web):
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'id="compact-data"' in page
    assert page.count('class="confirm-group"') == 6
    assert 'Phép thử dòng trống: vấn đề dòng trống thuộc B3' in page
    assert 'data-answer="dead_sites"' not in page
    assert 'name="B1_rationale"' not in page and 'name="freeNotes"' not in page
    assert 'snippet-add' not in page and 'criterion-help' not in page


def test_invalid_post_preserves_manual_choice_reason_and_evidence_delta(web):
    from scoring_helpers import token
    login(web)
    delta = json.dumps({"added": [1], "removed": []})
    response = web.client.post(score_path(web), data={
        **score_form(B1_level="1", B1_selection_mode="manual", B1_override_reason="Keep my decision",
                     B1_evidence_mode="linked", B1_evidence_overrides=delta, B2_level="5"),
        "csrf_token": token(web.client), "action": "save",
    })
    assert response.status_code == 400
    page = response.get_data(as_text=True)
    assert 'name="B1_selection_mode" value="manual"' in page
    assert 'Keep my decision' in page
    assert 'id="B1-1" name="B1_level" value="1" checked' in page
    assert '"added": [1]' in page


def test_compact_save_keeps_override_out_of_legacy_rationale_column(web):
    from sqlalchemy import select

    from app.models.label import CriterionScore
    record = save_score(web.session, web.set_id, web.identifiers[0], 'hau',
                        score_form(B1_rationale='Removed duplicate input', B1_override_reason='Human decision'))
    assert record.checklist['schema_version'] == 2
    assert record.checklist['criteria']['B1']['override_reason'] == 'Human decision'
    assert all(row.rationale is None for row in web.session.scalars(
        select(CriterionScore).where(CriterionScore.qualityScoreId == record.qualityScoreId)))

    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'name="B1_override_reason">Human decision</textarea>' in page
    assert '"suggested": "N/A"' in page
    assert '"selection_mode": "manual"' in page
