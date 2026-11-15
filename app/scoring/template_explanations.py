"""Token-derived template explanations; never infer a mask or a score."""
import ast
from collections import defaultdict

from app.scoring.code_aids import TYPES, declarations, language_name, tokens


def _parse_signal_lines(lexed, language):
    """Recognize decimal append expressions, not unrelated occurrences of * / 10.

    Parse expressions reconstructed from lexer tokens; never execute source.
    Java/C arithmetic uses the same AST shape for these limited expressions.
    """
    result, converted, scaled = set(), set(), {}

    def zero(node):
        return isinstance(node, ast.Constant) and node.value == '0'

    def ordinal(node):
        return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == 'ord' and len(node.args) == 1

    def digit(node):
        if isinstance(node, ast.Name):
            return node.id in converted
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub):
            return zero(node.right) or ordinal(node.left) and ordinal(node.right) and zero(node.right.args[0])
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == 'Character':
            return node.func.attr == 'getNumericValue' and len(node.args) == 1 or node.func.attr == 'digit' and len(node.args) == 2 and isinstance(node.args[1], ast.Constant) and node.args[1].value == 10
        return False

    def scale(node):
        return isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult) and any(isinstance(part, ast.Constant) and part.value == 10 for part in (node.left, node.right))

    def append(node):
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            return scale(node.left) and digit(node.right) or scale(node.right) and digit(node.left)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Sub) and isinstance(node.left, ast.BinOp) and isinstance(node.left.op, ast.Add):
            for base, char in ((node.left.left, node.left.right), (node.left.right, node.left.left)):
                if scale(base) and digit(ast.BinOp(left=char, op=ast.Sub(), right=node.right)):
                    return True
        return False

    for i, (word, line, kind) in enumerate(lexed):
        # Named parsing APIs and actual whitespace/read loops remain signals.
        if kind == 'id' and word in ('parseInt', 'parseLong', 'isWhitespace') and i+1 < len(lexed) and lexed[i+1][0] == '(':
            result.add(line)
        if word == 'while':
            nearby = [w for w, _, k in lexed[i:i+30] if k != 'string' or w == "' '"]
            if any(w in nearby for w in ("' '", '32')) and any(w in nearby for w in ('<', '<=', '==')) and any(w in nearby for w in ('read', 'getchar', 'readline')):
                result.add(line)
        if word not in ('=', '+=', '*=', 'return'):
            continue
        op, lhs = word, lexed[i-1][0] if i else ''
        if word == '=' and i >= 2 and lhs in ('+', '*'):
            op, lhs = lhs+'=', lexed[i-2][0]
        end = i+1
        while end < len(lexed) and lexed[end][0] not in (';', '{', '}'):
            if language == 'PYTHON' and lexed[end][1] != line:
                break
            end += 1
        try:
            tree = ast.parse(' '.join(w for w, _, _ in lexed[i+1:end]), mode='eval').body
        except (SyntaxError, ValueError):
            continue
        if append(tree):
            result.add(line)
        if op == '+=' and lhs in scaled and digit(tree):
            result.update((scaled.pop(lhs), line))
        elif op == '*=' and isinstance(tree, ast.Constant) and tree.value == 10:
            scaled[lhs] = line
        elif op == '=' and scale(tree) and any(isinstance(n, ast.Name) and n.id == lhs for n in (tree.left, tree.right)):
            scaled[lhs] = line
        elif word != 'return':
            scaled.pop(lhs, None)
        if op == '=':
            if digit(tree):
                converted.add(lhs)
            else:
                converted.discard(lhs)
    return result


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
    signals = {'io': set(), 'read': set(), 'parse': _parse_signal_lines(lexed, language) & set(range(start, end+1))}
    for line, row in per_line.items():
        ids = {word for word, kind in row if kind == 'id'}
        values = {word for word, _ in row}
        if ids & {'InputStream', 'BufferedReader', 'DataInputStream', 'OutputStream', 'BufferedWriter', 'stdin'} or any('buffer' in word.lower() for word in ids):
            signals['io'].add(line)
        if ids & {'read', 'readline', 'readLine', 'getchar', 'getchar_unlocked'} and '(' in values:
            signals['read'].add(line)
    labels = {'io': 'Luồng/buffer', 'read': 'Đọc byte/ký tự', 'parse': 'Bỏ khoảng trắng hoặc ghép số'}
    return {'start': start, 'end': end, 'signals': [{'kind': kind, 'label': labels[kind], 'lines': sorted(rows)} for kind, rows in signals.items()],
            'calls': calls, 'external': external, 'warnings': warnings}
