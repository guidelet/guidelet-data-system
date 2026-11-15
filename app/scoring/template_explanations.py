"""Token-derived template explanations; never infer a mask or a score."""
from collections import defaultdict

from app.scoring.code_aids import TYPES, declarations, language_name, tokens


def explain_template(code, language, start, end):
    language = language_name(language)
    if type(start) is not int or type(end) is not int or not 1 <= start <= end <= len(code.splitlines()):
        raise ValueError('Khoảng dòng không hợp lệ.')
    lexed = tokens(code, language)
    names, warnings = declarations(code, language, lexed)
    declared = {(n.name, n.line, n.kind) for n in names}
    if language != 'PYTHON':
        # Typed fields/locals can use user-defined or qualified class names.
        # This does not change the detector or the naming/dead-code analyzers.
        for i, (word, _, kind) in enumerate(lexed):
            if kind != 'id' or not (word in TYPES or word[:1].isupper()):
                continue
            j = i+1
            if j < len(lexed) and lexed[j][0] == '<':
                depth = 1
                j += 1
                while j < len(lexed) and depth:
                    depth += lexed[j][0] == '<'
                    depth -= lexed[j][0] == '>'
                    j += 1
            while j < len(lexed) and lexed[j][0] in ('[', ']', '*', '&'):
                j += 1
            if j < len(lexed) and lexed[j][2] == 'id':
                declared.add((lexed[j][0], lexed[j][1], 'function' if j+1 < len(lexed) and lexed[j+1][0] == '(' else 'variable'))
    # The existing declaration hints do not extract Java's `int[] name` form.
    # Extend only this explanatory view, leaving all scoring hints unchanged.
    for i, (word, line, kind) in enumerate(lexed):
        if kind != 'id' or i == 0:
            continue
        if lexed[i-1][0] == ']':
            j = i-2
            while j >= 0 and lexed[j][0] in ('[', ']'):
                j -= 1
            if j >= 0 and lexed[j][0] in TYPES:
                declared.add((word, line, 'variable'))
    definitions = {(name, line, kind) for name, line, kind in declared if start <= line <= end and kind in ('class', 'function')}
    definition_tokens = set()
    parameter_owners = []
    for i, (word, line, kind) in enumerate(lexed):
        if kind != 'id' or i+1 >= len(lexed) or lexed[i+1][0] != '(':
            continue
        depth, j = 0, i+1
        while j < len(lexed):
            depth += lexed[j][0] == '('
            depth -= lexed[j][0] == ')'
            if depth == 0:
                break
            j += 1
        tail = j+1
        if tail < len(lexed) and lexed[tail][0] == 'throws':
            while tail < len(lexed) and lexed[tail][0] not in ('{', ';'):
                tail += 1
        previous = lexed[i-1][0] if i else ''
        typed = previous in TYPES or previous in (']', '>', '*', '&', 'def') or previous[:1].isupper()
        if tail < len(lexed) and lexed[tail][0] in ('{', ':', ';') and (word, line, 'function') in declared and typed:
            definition_tokens.add(i)
            if lexed[tail][0] == '{':
                parameter_owners.append((i+1, j, tail+1))
    calls = []
    for name, line, kind in sorted(definitions, key=lambda r: (r[1], r[0])):
        if kind == 'function' and any(n == name and k == 'class' for n, _, k in definitions):
            continue
        sites = sorted({n for i, (word, n, token_kind) in enumerate(lexed)
                        if word == name and token_kind == 'id' and not start <= n <= end and i not in definition_tokens
                        and i+1 < len(lexed) and lexed[i+1][0] == '('})
        existing = next((row for row in calls if row['name'] == name and row['kind'] == kind), None)
        if existing:
            existing['declarations'].append(line)
        else:
            calls.append({'name': name, 'kind': kind, 'line': line, 'declarations': [line], 'calls': sites})
    inside_names = {name for name, line, _ in declared if start <= line <= end}
    scopes, stack = [], []
    for i, (word, _, _) in enumerate(lexed):
        scopes.append(tuple(stack))
        if word == '{':
            stack.append(i+1)
        elif word == '}' and stack:
            stack.pop()
    variable_scopes = defaultdict(list)
    variable_tokens = set()
    for i, (name, line, kind) in enumerate(lexed):
        if kind != 'id' or not any((name, line, k) in declared for k in ('variable', 'parameter', 'constant')):
            continue
        previous = lexed[i-1][0] if i else ''
        if not (previous in TYPES or previous in (']', '>', '*', '&', ',', 'define') or previous[:1].isupper()):
            continue
        owner = scopes[i]
        for first, last, body in parameter_owners:
            if first < i < last:
                owner = (*scopes[body-1], body)
                break
        variable_scopes[(name, line)].append(owner)
        variable_tokens.add(i)
    external = []
    for name, line, kind in sorted(declared, key=lambda row: (row[1], row[0])):
        if start <= line <= end or kind not in ('variable', 'parameter', 'constant'):
            continue
        if language == 'PYTHON':
            uses = sorted({n for word, n, token_kind in lexed if word == name and token_kind == 'id' and start <= n <= end}) if name not in inside_names else []
        else:
            uses = []
            for i, (word, n, token_kind) in enumerate(lexed):
                if word != name or token_kind != 'id' or not start <= n <= end or i in variable_tokens:
                    continue
                use_scope = scopes[i]
                if not any(use_scope[:len(owner)] == owner for owner in variable_scopes[(name, line)]):
                    continue
                shadowed = any(use_scope[:len(owner)] == owner for (local_name, local_line), owners in variable_scopes.items()
                               if local_name == name and start <= local_line <= end for owner in owners)
                if not shadowed:
                    uses.append(n)
            uses = sorted(set(uses))
        if uses:
            external.append({'name': name, 'declared_at': line, 'lines': uses})
    per_line = defaultdict(list)
    for word, line, kind in lexed:
        if start <= line <= end:
            per_line[line].append((word, kind))
    signals = {'io': set(), 'read': set(), 'parse': set()}
    for line, row in per_line.items():
        ids = {word for word, kind in row if kind == 'id'}
        values = {word for word, _ in row}
        if ids & {'InputStream', 'BufferedReader', 'DataInputStream', 'OutputStream', 'BufferedWriter', 'stdin'} or any('buffer' in word.lower() for word in ids):
            signals['io'].add(line)
        if ids & {'read', 'readline', 'readLine', 'getchar', 'getchar_unlocked'} and '(' in values:
            signals['read'].add(line)
        if values & {"'0'", "'9'", "' '", '32'} or ids & {'parseInt', 'parseLong', 'isWhitespace'} or {'*', '10'} <= values:
            signals['parse'].add(line)
    labels = {'io': 'Luồng/buffer', 'read': 'Đọc byte/ký tự', 'parse': 'Bỏ khoảng trắng hoặc ghép số'}
    return {'start': start, 'end': end, 'signals': [{'kind': kind, 'label': labels[kind], 'lines': sorted(rows)} for kind, rows in signals.items()],
            'calls': calls, 'external': external, 'warnings': warnings}
