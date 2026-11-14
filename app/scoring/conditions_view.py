"""Presentation adapters and advisory hints; never choose conditions or evidence."""
import ast
import html
import json
import re
from copy import deepcopy
from html.parser import HTMLParser

from markupsafe import Markup

from app.scoring.code_aids import template_lines, tokens
from app.scoring.conditions import CATALOG, CONDITIONS, condition_catalog
from app.scoring.rendering import rubric_markdown, rubric_plain
from app.scoring.rubric import load_rubric


def condition_view(values):
    try:
        payload = json.loads(values.get('checklist', '{}'))
        criteria = payload.get('criteria', {}) if isinstance(payload, dict) else {}
        if not isinstance(criteria, dict):
            return {}
        result = {}
        for key, known in CONDITIONS.items():
            row = criteria.get(key)
            if not isinstance(row, dict):
                continue
            ids = row.get('conditions', [])
            ids = [cid for cid in ids if isinstance(cid, str) and cid in known] if isinstance(ids, list) else []
            evidence = row.get('evidence', {})
            extras = row.get('extras', {})
            result[key] = {
                'conditions': list(dict.fromkeys(ids)), 'unmatched': row.get('unmatched') is True,
                'level': row.get('level') if row.get('level') in ('1', '2', '3', '4', 'N/A') else None,
                'evidence': {cid: lines if isinstance(lines, str) or isinstance(lines, list) and all(type(n) is int for n in lines) else '' for cid, lines in evidence.items()} if isinstance(evidence, dict) else {},
                'extras': {cid: value if isinstance(value, dict) else {} for cid, value in extras.items()} if isinstance(extras, dict) else {},
            }
        return result
    except (ValueError, TypeError):
        return {}


class DefinedTerms(HTMLParser):
    def __init__(self, definitions):
        super().__init__(convert_charrefs=True)
        self.output = []
        self.definitions = definitions
        self.pattern = re.compile('|'.join(re.escape(term) for term in sorted(definitions, key=len, reverse=True)), re.I)

    def handle_starttag(self, tag, attrs):
        self.output.append('<'+tag+''.join(f' {name}="{html.escape(value or "", quote=True)}"' for name, value in attrs)+'>')

    def handle_endtag(self, tag):
        self.output.append('</'+tag+'>')

    def handle_data(self, data):
        start = 0
        for match in self.pattern.finditer(data):
            self.output.append(html.escape(data[start:match.start()]))
            definition = html.escape(self.definitions[match.group().casefold()], quote=True)
            self.output.append(f'<dfn tabindex="0" title="{definition}" data-definition="{definition}">{html.escape(match.group())}</dfn>')
            start = match.end()
        self.output.append(html.escape(data[start:]))


def catalog_view(version="v1.3"):
    catalog = condition_catalog(load_rubric(version))
    terms = {rubric_plain(d['term']).casefold(): rubric_plain(d['meaning']) + (' Không tính: '+rubric_plain(d['does_not_count']) if d.get('does_not_count') else '') for criterion in catalog.values() for d in criterion['definitions']}
    terms['tên quan trọng'] = terms['tên ở chỗ quan trọng']
    result = deepcopy(catalog)
    for criterion in result.values():
        for level in criterion['levels']:
            for row in level['conditions']:
                row['html'] = []
                for text in row['text']:
                    parser = DefinedTerms(terms)
                    parser.feed(str(rubric_markdown(text)))
                    row['html'].append(Markup(''.join(parser.output)))
    return result


def advisory_names(code, language, declarations, notation):
    counters = set()
    if language == 'PYTHON':
        try:
            for node in ast.walk(ast.parse(code)):
                if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and isinstance(node.iter, ast.Call) and isinstance(node.iter.func, ast.Name) and node.iter.func.id in ('range', 'xrange'):
                    counters.add(node.target.id)
                if isinstance(node, (ast.For, ast.While)):
                    for inner in ast.walk(node):
                        if isinstance(inner, ast.AugAssign) and isinstance(inner.target, ast.Name) and isinstance(inner.op, (ast.Add, ast.Sub)) and isinstance(inner.value, ast.Constant) and inner.value.value == 1:
                            counters.add(inner.target.id)
        except SyntaxError:
            pass
    else:
        counters.update(re.findall(r'\bfor\s*\(\s*(?:\w+\s+)?(\w+)\s*=[^;]*;', code))
    symbols = set((notation or {}).get('symbols', []))
    return [row for row in declarations if len(row['name']) == 1 and row['name'] not in counters | symbols and not row['template']]


def advisory_numbers(code, language, confirmed=None):
    # Show literals, not a magic-number judgement; the rater checks the statement.
    template = template_lines(code, language) if confirmed is None else set(confirmed)
    definition = next(d for d in CATALOG['B3']['definitions'] if d['id'] == 'B3.D4')
    common = set(re.findall(r'\b\d+\b', definition['does_not_count']))
    return [{'value': word, 'line': line} for word, line, kind in tokens(code, language) if kind == 'number' and line not in template and word not in common]
