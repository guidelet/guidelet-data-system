"""Version provenance, composite foreign keys and historical record isolation."""

import csv
import io
import re
from copy import deepcopy
from pathlib import Path

import pytest
from scoring_helpers import login, score_form, score_path
from sqlalchemy import delete, select

from app.models.eval import EvalSet
from app.models.label import CriterionScore, QualityScore
from app.models.seed import RubricWeight
from app.models.types import EvalSetRole
from app.scoring.export import CSV_COLUMNS, export_scores_csv
from app.scoring.repository import ScoringRepository
from app.scoring.rubric import RUBRIC
from app.scoring.service import (
    ScoringRejected,
    effective_records,
    rubric_context,
    save_score,
    submit_set,
)


def versions(web, record):
    quality = web.session.get(QualityScore, record.qualityScoreId)
    criteria = list(web.session.scalars(select(CriterionScore).where(CriterionScore.qualityScoreId == quality.id)))
    assert len(criteria) == 4
    assert all(item.rubricConfigId == quality.rubricConfigId for item in criteria)
    return quality.rubricConfigId


def test_v12_only_changes_two_notes_and_metadata():
    # Reconstruct the old JSON's contents from the unchanged historical source.
    # Current metadata is separate from the text/weights contract.
    from test_scoring_display import SOURCE

    assert 'B2 chỉ xét ý nghĩa của tên:' in SOURCE
    assert '"Quy ước đặt tên" ở B3' in SOURCE
    assert RUBRIC['version'] == RUBRIC['rubricConfigId'] == 'v1.2'
    previous = (Path(__file__).parents[1] / 'fixtures/barem_v1_1_merged.md').read_text(encoding='utf-8')
    current = deepcopy(RUBRIC)
    for criterion in ['B1', 'B2', 'B3']:
        section = next(s for s in re.split(r'^## ', previous, flags=re.M) if s.startswith(criterion + ' '))
        for level, description in re.findall(r'^\| (4|3|2|1) \| (.*?) \|$', section, re.M):
            assert current['criteria'][criterion]['levels'][level] == description.replace('`', '')
        old_notes = [note.replace('`', '') for note in re.findall(r'^- (.+)$', section, re.M)]
        new_notes = current['criteria'][criterion]['notes']
        assert (new_notes if criterion == 'B1' else new_notes[1:]) == old_notes


@pytest.fixture
def legacy_v12_default(monkeypatch):
    from app.scoring.service import RUBRIC as current_rubric
    monkeypatch.setitem(current_rubric, 'rubricConfigId', 'v1.2')


def test_v12_score_retains_version_and_csv_keeps_schema(web, legacy_v12_default):
    record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    assert versions(web, record) == 'v1.2'
    assert rubric_context((record, web.session.get(QualityScore, record.qualityScoreId))).record_config_id == 'v1.2'
    reader = csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, 'hau', 'hau').decode('utf-8-sig')))
    assert reader.fieldnames == list(CSV_COLUMNS)
    assert next(reader)['rubricVersion'] == 'v1.2'


@pytest.mark.parametrize('role', [EvalSetRole.CAL0, EvalSetRole.CALA])
def test_edit_legacy_draft_retains_version_and_ui_shows_record_rubric(web, legacy_v11_score, role):
    web.session.get(EvalSet, web.set_id).role = role
    record = legacy_v11_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(freeNotes='Legacy notes'))
    web.session.commit()
    identifier = record.id, record.qualityScoreId
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'Bản ghi theo barem v1.1' in page
    assert 'Xem barem hiện hành (v1.3)' in page
    source = (Path(__file__).parents[1] / 'fixtures/barem_v1_1_merged.md').read_text(encoding='utf-8')
    from test_scoring_display import text as page_text
    assert next(line for line in source.splitlines() if line.startswith('Phiên bản:')).replace('`','') in page_text(page)
    assert RUBRIC['criteria']['B2']['notes'][0] not in page
    from app.scoring.rubric import CURRENT_RUBRIC
    assert CURRENT_RUBRIC['criteria']['B1']['questions'][5]['text'] not in page
    assert 'Legacy notes' in page
    assert versions(web, record) == 'v1.1'  # GET did not relabel the record.
    updated = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(freeNotes='Edited legacy notes'))
    assert (updated.id, updated.qualityScoreId) == identifier
    assert versions(web, updated) == 'v1.1'


def test_legacy_corrections_keep_original_version_and_original_data(web, legacy_v11_score):
    originals = [legacy_v11_score(web.session, web.set_id, identifier, 'hau', score_form()) for identifier in web.identifiers]
    submit_set(web.session, web.set_id, 'hau')
    web.session.commit()
    before = export_scores_csv(web.session, web.set_id, 'hau', 'hau')
    original = originals[0]
    correction = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(freeNotes='Correction'))
    assert correction.id != original.id and correction.correctionOfId == original.id
    assert correction.submittedAt is not None
    assert versions(web, original) == versions(web, correction) == 'v1.1'
    again = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form(freeNotes='Second correction'))
    assert again.correctionOfId == correction.id
    assert versions(web, again) == 'v1.1'
    assert original.freeNotes == 'Initial private notes'
    rows_before = list(csv.DictReader(io.StringIO(before.decode('utf-8-sig'))))
    rows_after = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, 'hau', 'hau').decode('utf-8-sig'))))
    assert rows_after[:len(rows_before)] == rows_before
    assert {row['rubricVersion'] for row in rows_after} == {'v1.1'}


def test_csv_can_report_legacy_and_current_versions_in_one_set(web, legacy_v11_score):
    legacy_v11_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    save_score(web.session, web.set_id, web.identifiers[1], 'hau', score_form())
    rows = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, 'hau', 'hau').decode('utf-8-sig'))))
    assert {row['rubricVersion'] for row in rows} == {'v1.1', 'v1.3'}


def test_missing_current_seed_blocks_new_score_but_not_legacy_edit(web, legacy_v11_score):
    old = legacy_v11_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    web.session.execute(delete(RubricWeight).where(RubricWeight.rubricConfigId == 'v1.3'))
    with pytest.raises(ScoringRejected, match='barem v1.3; cần chạy seed load'):
        save_score(web.session, web.set_id, web.identifiers[1], 'hau', score_form())
    assert set(effective_records(web.session, web.set_id, 'hau')) == {web.identifiers[0]}
    assert save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form()).id == old.id
    assert versions(web, old) == 'v1.1'


def test_version_is_read_from_shared_json_not_hardcoded(web, monkeypatch):
    from app.scoring.service import RUBRIC as current_rubric
    monkeypatch.setitem(current_rubric, 'rubricConfigId', 'v1.0')
    record = save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    assert versions(web, record) == 'v1.0'


def test_missing_legacy_seed_error_names_legacy_version(web, legacy_v11_score, monkeypatch):
    legacy_v11_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
    monkeypatch.setattr(ScoringRepository, 'rubric', lambda self, version: (None, {}))
    with pytest.raises(ScoringRejected, match='barem v1.1; cần chạy seed load'):
        save_score(web.session, web.set_id, web.identifiers[0], 'hau', score_form())
