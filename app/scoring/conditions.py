"""Rubric-derived condition choices, authoritative levels and per-condition evidence."""
import json
from dataclasses import dataclass

from app.scoring.compact import parse_lines
from app.scoring.rubric import CURRENT_RUBRIC, load_rubric
from app.scoring.template_regions import mask_lines, normalize_mask

KEYS = ('B1', 'B2', 'B3')
SCHEMA_VERSION = 3


def condition_catalog(rubric=CURRENT_RUBRIC):
    catalog = {}
    for key in KEYS:
        criterion = rubric['criteria'][key]
        levels = []
        for level in ('1', '2', '3', '4', 'N/A'):
            original = next((row for row in criterion['levels'] if row['id'] == level), None)
            if original is None:
                continue
            if key == 'B3' and level != '4':
                group = {'1': 'systemic', '2': 'local', '3': 'blocks_level_4'}[level]
                rows = [{'id': f'{key}-{item["id"]}', 'text': [item['text']], 'tag': item['id']} for item in criterion['items'] if item['group'] == group]
            elif key == 'B3':
                # The first source condition is the explicitly requested B3 clean choice.
                rows = [{'id': 'B3-L4-0', 'text': original['when'] if rubric['version'] == 'v1.4' else [original['when'][0]], 'tag': '4'}]
            else:
                clauses = [[text] for text in original['when']] if level in ('1', '2') else [original['when']]
                rows = [{'id': f'{key}-L{level.replace("/", "")}-{i}', 'text': text, 'tag': f'{level}·{i+1}'} for i, text in enumerate(clauses)]
            for row in rows:
                row.update(level=level, clean=(level in ('3', '4', 'N/A') if key != 'B3' else level == '4'), evidence_required=level in ('1', '2'), extra=('merge_reason' if row['id'] == 'B1-L2-1' else 'names' if row['id'] in ('B2-L1-0', 'B2-L1-1', 'B2-L2-0') else None))
            levels.append({'id': level, 'conditions': rows, 'not_when': original['not_when'], 'not_when_preamble': original['not_when_preamble']})
        catalog[key] = {'title': criterion['title'], 'definitions': criterion['definitions'], 'levels': levels, 'scope': criterion['scope']}
    return catalog


CATALOG = condition_catalog()
CONDITIONS = {key: {row['id']: row for level in CATALOG[key]['levels'] for row in level['conditions']} for key in KEYS}


def uses_conditions(current):
    return current is None or isinstance(current[0].checklist, dict) and current[0].checklist.get('schema_version') in (3, 4)


def decode(value, version='v1.3'):
    try:
        payload = json.loads(value) if isinstance(value, str) else value
        if not isinstance(payload, dict) or payload.get('schema_version') != (4 if version == 'v1.4' else 3) or set(payload['criteria']) != set(KEYS):
            raise ValueError
        return payload['criteria']
    except (ValueError, TypeError, KeyError) as exc:
        raise ValueError(f'Cần checklist điều kiện schema {4 if version == "v1.4" else 3} cho B1, B2, B3.') from exc


def validate_criterion(key, value, line_count, uncovered_notes='', parser=parse_lines, known=None):
    known = CONDITIONS[key] if known is None else known
    if not isinstance(value, dict) or set(value) - {'conditions', 'evidence', 'extras', 'unmatched', 'level'}:
        raise ValueError(f'{key}: dữ liệu điều kiện không hợp lệ.')
    ids = value.get('conditions')
    evidence, extras = value.get('evidence', {}), value.get('extras', {})
    unmatched = value.get('unmatched')
    if not isinstance(ids, list) or any(not isinstance(s, str) for s in ids) or len(ids) != len(set(ids)) or set(ids) - set(known) or type(unmatched) is not bool:
        raise ValueError(f'{key}: danh sách điều kiện không hợp lệ.')
    if not isinstance(evidence, dict) or not isinstance(extras, dict):
        raise ValueError(f'{key}: bằng chứng/trường phụ phải thuộc điều kiện đã tick.')
    if unmatched:
        if ids or set(evidence) - {'unmatched'} or extras:
            raise ValueError(f'{key}: Không điều kiện nào khớp loại trừ mọi điều kiện khác.')
        level = value.get('level')
        if level not in ('1', '2', '3', '4', *(('N/A',) if key == 'B1' else ())):
            raise ValueError(f'{key}: cần chọn mức cho trường hợp chưa bao phủ.')
        if not isinstance(uncovered_notes, str) or not uncovered_notes.strip():
            raise ValueError('Cần ghi Trường hợp barem chưa bao phủ.')
        lines = evidence.get('unmatched', [])
        if isinstance(lines, str):
            lines = sorted(parser(lines, line_count))
        if not isinstance(lines, list) or any(type(n) is not int or not 1 <= n <= line_count for n in lines):
            raise ValueError(f'{key}: Số dòng bằng chứng không hợp lệ.')
        if level in ('1', '2') and not lines:
            raise ValueError(f'{key}: mức 1–2 phải có số dòng bằng chứng.')
        return {'conditions': [], 'evidence': {'unmatched': sorted(set(lines))}, 'extras': {}, 'unmatched': True, 'level': level}
    if set(evidence) - set(ids) or set(extras) - set(ids):
        raise ValueError(f'{key}: bằng chứng/trường phụ phải thuộc điều kiện đã tick.')
    if not ids:
        raise ValueError(f'{key}: cần tick ít nhất một điều kiện.')
    rows = [known[cid] for cid in ids]
    if any(row['clean'] for row in rows) and len(rows) != 1:
        raise ValueError(f'{key}: điều kiện sạch loại trừ mọi điều kiện khác.')
    level = min((row['level'] for row in rows), key=lambda v: 0 if v == 'N/A' else int(v))
    normalized, fields = {}, {}
    for row in rows:
        cid = row['id']
        lines = evidence.get(cid, [])
        if isinstance(lines, str):
            lines = sorted(parser(lines, line_count))
        if not isinstance(lines, list) or any(type(n) is not int or not 1 <= n <= line_count for n in lines):
            raise ValueError(f'{key}: Số dòng bằng chứng không hợp lệ.')
        if row['evidence_required'] and not lines:
            raise ValueError(f'{cid}: thiếu bằng chứng, phải có số dòng.')
        normalized[cid] = sorted(set(lines))
        extra = extras.get(cid, {})
        if not isinstance(extra, dict) or set(extra) - ({row['extra']} if row['extra'] else set()):
            raise ValueError(f'{cid}: trường phụ không hợp lệ.')
        if row['extra'] and (not isinstance(extra.get(row['extra']), str) or not extra[row['extra']].strip()):
            raise ValueError(f'{cid}: cần {"lý do khó gộp" if row["extra"] == "merge_reason" else "ghi tên"}.')
        fields[cid] = {name: text.strip() for name, text in extra.items()}
    return {'conditions': sorted(ids), 'evidence': normalized, 'extras': fields, 'unmatched': False, 'level': level}


@dataclass(frozen=True)
class PreparedScore:
    form: dict
    checklist: dict


def prepare_score(form, code, parser=parse_lines, version='v1.3'):
    raw = decode(form.get('checklist'), version)
    rubric = load_rubric(version)
    catalog = condition_catalog(rubric)
    known = {key: {c['id']: c for level in catalog[key]['levels'] for c in level['conditions']} for key in KEYS}
    criteria = {key: validate_criterion(key, raw[key], len(code.splitlines()), form.get('uncoveredNotes', ''), parser, known[key]) for key in KEYS}
    mask = None
    if version == 'v1.4':
        incoming = form['checklist']
        incoming = json.loads(incoming) if isinstance(incoming, str) else incoming
        mask = normalize_mask(incoming.get('template_mask'), len(code.splitlines()))
        conflict = mask_lines(mask) & {n for row in criteria.values() for lines in row['evidence'].values() for n in lines}
        if conflict:
            raise ValueError('Template xung đột với bằng chứng ở dòng ' + ', '.join(map(str, sorted(conflict))) + '. Tự gỡ bằng chứng hoặc sửa biên; không có dòng nào bị xóa.')
    result = dict(form)
    for key, row in criteria.items():
        result[f'{key}_level'] = 'NOT_APPLICABLE_BY_RUBRIC' if row['level'] == 'N/A' else row['level']
        result[f'{key}_evidence'] = ','.join(map(str, sorted({n for lines in row['evidence'].values() for n in lines})))
        result[f'{key}_rationale'] = ''
    payload = {'schema_version': 4 if version == 'v1.4' else 3, 'version': version, 'rubric_source_sha256': rubric['source_sha256'], 'criteria': criteria}
    if mask is not None:
        payload['template_mask'] = mask
    return PreparedScore(result, payload)
