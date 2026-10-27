import html
import re

from scoring_helpers import login, score_form, score_path
from test_scoring_display import render_screen

from app.scoring.display import RUBRIC
from app.scoring.service import save_score


def test_snippets_are_exact_rubric_text_and_same_form_fields():
    page = render_screen()
    snippets = [html.unescape(value) for value in re.findall(r'data-snippet="(.*?)"', page, re.S)]
    expected = []
    for key in ['B1', 'B2', 'B3']:
        criterion = RUBRIC['criteria'][key]
        expected.extend(criterion['levels'][str(level)] for level in [1,2,3,4])
        if key == 'B1':
            expected.append(criterion['na'])
        expected.extend(criterion['notes'])
    assert snippets == expected
    names = re.findall(r'name="([^"]+)"', page)
    for name in ['freeNotes','raterExperience','questionsAsked','uncoveredNotes',
                 *[f'{key}_{field}' for key in ['B1','B2','B3'] for field in ['level','evidence','rationale']]]:
        assert name in names
    assert 'save.json' not in page and 'data-save-url' not in page


def test_other_rater_scores_evidence_and_notes_remain_private(web):
    save_score(web.session, web.set_id, web.identifiers[0], 'khoi', score_form(
        B1_level='1', B1_evidence='1..2', B1_rationale='KHOI_REASON_SECRET', freeNotes='KHOI_NOTE_SECRET'))
    web.session.commit()
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'KHOI_REASON_SECRET' not in page and 'KHOI_NOTE_SECRET' not in page
    for input_html in re.findall(r'<input\b[^>]*>', page):
        if re.search(r'name="B[123]_level"', input_html):
            assert 'checked' not in input_html
        if re.search(r'name="B[123]_evidence"', input_html):
            assert 'value=""' in input_html
    assert '0/2 đã chấm' in page
