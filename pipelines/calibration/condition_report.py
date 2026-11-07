"""Descriptive condition/line agreement for schema 3, separate from kappa."""
import json

from app.scoring.conditions import CONDITIONS, decode, validate_criterion
from pipelines.calibration.inputs import InputError


def condition_payload(row):
    try:
        value = json.loads(row.get('checklist') or 'null')
        if not isinstance(value, dict) or value.get('schema_version') != 3:
            return None
        if value.get('version') != 'v1.3':
            raise ValueError('unknown rubric version')
        criteria = decode(value)
        result = {}
        for key, criterion in criteria.items():
            evidence = criterion.get('evidence', {})
            if not isinstance(evidence, dict) or any(not isinstance(lines, list) for lines in evidence.values()):
                raise ValueError('invalid evidence')
            numbers = [line for lines in evidence.values() for line in lines]
            if any(type(n) is not int or n < 1 for n in numbers):
                raise ValueError('invalid line')
            result[key] = validate_criterion(key, criterion, max(numbers, default=1), row.get('uncoveredNotes', ''))
        return result
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InputError('checklist điều kiện JSON không hợp lệ trong CSV') from exc


def condition_agreement(a, b, ids):
    pairs = [(condition_payload(a[sid]), condition_payload(b[sid])) for sid in ids]
    pairs = [(x, y) for x, y in pairs if x is not None and y is not None]
    if not pairs:
        return {}
    rows = []
    for key, conditions in CONDITIONS.items():
        for cid in conditions:
            both = only_a = only_b = neither = exact = intersection = union = 0
            for x, y in pairs:
                ax, by = cid in x[key]['conditions'], cid in y[key]['conditions']
                both += ax and by
                only_a += ax and not by
                only_b += by and not ax
                neither += not ax and not by
                if ax and by:
                    left, right = set(x[key]['evidence'][cid]), set(y[key]['evidence'][cid])
                    exact += left == right
                    intersection += len(left & right)
                    union += len(left | right)
            rows.append({'condition': cid, 'n': len(pairs), 'missing_pairs': len(ids)-len(pairs), 'both_selected': both,
                         'only_a': only_a, 'only_b': only_b, 'neither': neither,
                         'agreement_pct': 100*(both+neither)/len(pairs),
                         'selected_union_agreement_pct': 100*both/(both+only_a+only_b) if both+only_a+only_b else None,
                         'line_n': both, 'line_exact_agreement_pct': 100*exact/both if both else None,
                         'line_jaccard_pct': 100*intersection/union if union else None})
    return {'condition_agreement': rows}
