"""Inline rubric copy is independently fixed by the user's G2f mapping."""

import html
import re
from pathlib import Path

import pytest
from test_scoring_display import render_screen, text

from app.scoring.display import RUBRIC

SOURCE = (Path(__file__).parents[1] / 'fixtures/barem_v1_2_inline.md').read_text(encoding='utf-8')


def mapping(key):
    section = SOURCE.split('### ' + key, 1)[1].split('### ', 1)[0]
    result = {}
    for line in section.splitlines():
        if line.startswith(('| Phạm vi', '| Mức ')):
            target, value = [cell.strip() for cell in line.strip('|').split('|')]
            result[target] = (
                value[1:-1].replace('\\"', '"').replace('`', '')
                if value.startswith('"') else result['Mức 2']
            )
    return result


@pytest.mark.parametrize('key', ['B1', 'B2', 'B3'])
def test_inline_mapping_and_accessible_rendering(key):
    expected = mapping(key)
    criterion = RUBRIC['criteria'][key]
    assert criterion['scope'] == expected.pop('Phạm vi ' + key + ' (luôn hiện)')
    assert criterion['level_notes'] == {target[-1]: value for target, value in expected.items()}
    page = render_screen()
    form = page.split('<form method="post" id="score-form">', 1)[1].split('</form>', 1)[0]
    assert 'criterion-notes' not in form
    block = re.search(rf'<details class="criterion" data-criterion="{key}" open>(.*?)</fieldset>', form, re.S)[1]
    scope = re.search(r'<p class="criterion-scope">(.*?)</p>', block, re.S)[1]
    assert text(scope) == 'Phạm vi: ' + criterion['scope']
    assert block.index('criterion-scope') < block.index('<fieldset>')
    for level, description in criterion['levels'].items():
        label = re.search(rf'<label class="choice" for="{key}-{level}"(.*?)</label>', block, re.S)[1]
        note = criterion['level_notes'].get(level)
        assert html.unescape(re.search(r'title="(.*?)"', label)[1]) == description + (' ' + note if note else '')
        described = re.search(r'aria-describedby="(.*?)"', label)[1].split()
        assert described == [f'{key}-{level}-description'] + ([f'{key}-{level}-note'] if note else [])
        if note:
            assert text(re.search(rf'<small class="level-note" id="{key}-{level}-note"><em>(.*?)</em></small>', label, re.S)[1]) == note
        else:
            assert 'level-note' not in label


def test_every_original_note_idea_has_an_inline_destination():
    b1, b2, b3 = [RUBRIC['criteria'][key] for key in ['B1', 'B2', 'B3']]
    # Exact unchanged notes move whole where possible; combined/split notes below
    # follow the mapping's explicit wording rather than rewriting the old barem.
    assert b1['scope'] == b1['notes'][0] + ' ' + b1['notes'][3]
    assert b1['level_notes']['3'] == b1['notes'][1]
    for fragment in ['xét điều kiện N/A trước', 'khó gộp hợp lý trong chính ngôn ngữ đó', 'tối đa mức 2, ghi lý do']:
        assert fragment in b1['notes'][2]
        assert fragment in b1['level_notes']['2']
    assert 'khó gộp hợp lý trong chính ngôn ngữ đó' in b1['level_notes']['1']
    assert b2['scope'] == b2['notes'][0]
    assert 'i, j, k' in b2['notes'][1]
    assert 'biến đếm có phạm vi ngắn' in b2['notes'][1]
    assert 'Tên lấy đúng từ đề bài và vai trò rõ ràng' in b2['notes'][2]
    for level in ['1', '2']:
        assert 'Không tính là tên chung chung: i, j, k cho biến đếm có phạm vi ngắn; tên lấy đúng từ đề bài và vai trò rõ ràng.' == b2['level_notes'][level]
    assert b3['scope'] == b3['notes'][0]
    low, high = b3['notes'][1].split('. ', 1)
    assert low == 'Thiếu chú thích không phải căn cứ để hạ xuống mức 1–2'
    assert b3['level_notes']['4'] == high
    for level in ['1', '2']:
        assert f'Thiếu chú thích không phải căn cứ để hạ xuống mức {level}.' in b3['level_notes'][level]
    assert b3['level_notes']['3'] == b3['notes'][2]
    assert b3['notes'][2].replace('không bị phạt là', 'không tính là') in b3['level_notes']['2']
    assert RUBRIC['rubricConfigId'] == RUBRIC['version'] == 'v1.2'
