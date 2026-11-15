"""Conservative template candidates and per-record human-confirmed masks.

Candidates never exclude source. Only a validated confirmed range does.
"""
import ast
import re

from app.scoring.code_aids import KEYWORDS, SUPPORT, TYPES, language_name, tokens


def masked_source(code, language):
    from pygments.lexers import get_lexer_by_name
    from pygments.token import Comment, String

    lexer = get_lexer_by_name({'CPP': 'cpp', 'C': 'c', 'JAVA': 'java', 'PYTHON': 'python'}[language])
    return ''.join(''.join(c if c in '\r\n' else ' ' for c in value) if kind in Comment or kind in String else value
                   for _, kind, value in lexer.get_tokens_unprocessed(code))


def template_candidates(code, language):
    language = language_name(language)
    result = []
    lines = code.splitlines()

    def add(first, last, reason):
        if any(first <= row['end'] and last >= row['start'] for row in result):
            return
        result.append({'id': f'{first}:{last}', 'start': first, 'end': last, 'reason': reason})

    if language == 'PYTHON':
        try:
            tree = ast.parse(code)
        except SyntaxError:
            return []
        aliases = set()
        solving = False

        def io_wrapper(node, params):
            used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
            allowed = aliases | params | {'sys', 'input', 'int', 'float', 'str', 'map', 'list', 'tuple'}
            return (used <= allowed and not any(isinstance(n, ast.BinOp) for n in ast.walk(node))
                    and all(n.attr in {'split', 'strip', 'read', 'readline', 'stdin', 'buffer'} for n in ast.walk(node) if isinstance(n, ast.Attribute))
                    and any(isinstance(n, ast.Call) and ast.unparse(n.func) in aliases | {'input', 'sys.stdin.readline', 'sys.stdin.buffer.readline'} for n in ast.walk(node)))

        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Attribute):
                value = ast.unparse(node.value)
                if not solving and value in ('sys.stdin.readline', 'sys.stdin.buffer.readline', 'sys.stdin.read', 'sys.stdin.buffer.read') and all(isinstance(t, ast.Name) for t in node.targets):
                    aliases.update(t.id for t in node.targets)
                    add(node.lineno, node.end_lineno, 'Alias đọc nhanh từ stdin')
                    continue
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Lambda) and not solving and all(isinstance(t, ast.Name) for t in node.targets):
                if io_wrapper(node.value, {a.arg for a in node.value.args.args}):
                    aliases.update(t.id for t in node.targets)
                    add(node.lineno, node.end_lineno, 'Hàm lambda bọc I/O một dòng')
                    continue
            if isinstance(node, ast.FunctionDef) and node.name not in ('main', 'solve') and not solving:
                if len(node.body) == 1 and isinstance(node.body[0], ast.Return):
                    params = {a.arg for a in node.args.args}
                    if io_wrapper(node, params):
                        add(node.lineno, node.end_lineno, 'Hàm bọc I/O một lệnh trả về')
                        aliases.add(node.name)
                        continue
            solving = True
        return result
    if language not in ('CPP', 'C', 'JAVA'):
        return []
    clean = masked_source(code, language)
    # Match braces on tokens outside comments and strings. Unbalanced files are
    # uncertain: leave the entire file for manual selection.
    stack, blocks = [], []
    for m in re.finditer(r'[{}]', clean):
        if m[0] == '{':
            stack.append(m.start())
        elif not stack:
            return []
        else:
            blocks.append((stack.pop(), m.start()))
    if stack:
        return []
    entry = re.search(r'\b(?:main|solve)\s*\(', clean)
    before = entry.start() if entry else len(clean)
    for opening, closing in sorted(blocks):
        boundary = max(clean.rfind(';', 0, opening), clean.rfind('}', 0, opening), clean.rfind('{', 0, opening)) + 1
        header = clean[boundary:opening].strip()
        first_pos = boundary + len(clean[boundary:opening]) - len(clean[boundary:opening].lstrip())
        first = clean.count('\n', 0, first_pos) + 1
        last = clean.count('\n', 0, closing) + 1
        # Never swallow live code sharing the first/last source line.
        if clean[clean.rfind('\n', 0, first_pos)+1:first_pos].strip() or clean[closing+1:clean.find('\n', closing) if '\n' in clean[closing:] else len(clean)].strip(' \t\r;'):
            continue
        body = clean[opening:closing+1]
        if re.search(r'\b(?:main|solve)\s*\(', header + body):
            continue
        if language == 'JAVA':
            # Functional evidence, independent of class name: stream/buffer,
            # byte/character reading, whitespace handling, numeric parsing.
            io = re.search(r'\b(?:InputStream|BufferedReader|DataInputStream|OutputStream|BufferedWriter)\b', header + body)
            reading = re.search(r'\.read\s*\(|\.readLine\s*\(|\.write\s*\(', body)
            parsing = re.search(r'\b(?:parseInt|parseLong|isWhitespace)\b|(?:<=|==|>)\s*32\b|[\'\"]0[\'\"]|\*\s*10\b', code[first_pos:closing+1])
            # Adjusting a parsed index is problem-specific. A low-level EOF
            # `return -1` remains valid I/O; `return parsed - 1` does not.
            adjusted_index = re.search(r'\breturn\s+(?!-)[^;]*\w\s*-\s*1\b', body)
            if io and reading and parsing and not adjusted_index and (re.search(r'\bclass\s+\w+', header) or ')' in header):
                # Reject helpers touching obvious foreign problem state.
                ids = {w for w, _, k in tokens(header + body, language) if k == 'id'}
                declared = set(re.findall(r'\b(?:int|long|byte|char|boolean|String|InputStream|BufferedReader|DataInputStream|OutputStream|BufferedWriter)\s*(?:\[\s*\])?\s*(\w+)', header + body))
                members = set(re.findall(r'\.\s*(\w+)', header + body))
                declared.update(re.findall(r'\bclass\s+(\w+)', header))
                functions = set(re.findall(r'\b(?:int|long|byte|char|void|String|boolean)\s+(\w+)\s*\(', header + body)) | declared
                allowed = KEYWORDS | TYPES | declared | members | functions | {'throws', 'IOException', 'Exception', 'InputStream', 'BufferedReader', 'DataInputStream', 'OutputStream', 'BufferedWriter', 'System', 'StringBuilder', 'this', 'super'}
                if ids <= allowed:
                    add(first, last, 'I/O: luồng/buffer, đọc byte/ký tự và xử lý khoảng trắng hoặc số')
        elif first_pos < before:
            function = re.search(r'\b(\w+)\s*\(([^()]*)\)\s*(?:const\s*)?$', header)
            if not function:
                continue
            if function[1] not in SUPPORT['template_helpers']:
                before = min(before, first_pos)
                continue
            params = set(re.findall(r'\b[A-Za-z_]\w*\b', function[2])) - KEYWORDS - TYPES
            local = set(re.findall(r'\b(?:int|long|auto|bool|char|double|float|size_t)\s+([A-Za-z_]\w*)', body))
            used = {w for w, _, kind in tokens(body, language) if kind == 'id'}
            if used <= KEYWORDS | TYPES | params | local | {function[1], 'std', 'swap', 'min', 'max'}:
                add(first, last, 'Hàm tiện ích chỉ dùng tham số và biến cục bộ')
    if language in ('C', 'CPP'):
        for n, line in enumerate(clean.splitlines(), 1):
            if sum(len(s)+1 for s in lines[:n-1]) >= before:
                break
            if re.match(r'\s*(?:typedef\b|using\s+\w+\s*=|#\s*define\b)', line) and not line.rstrip().endswith('\\'):
                add(n, n, 'Macro hoặc bí danh kiểu trước phần giải')
    return sorted(result, key=lambda row: row['start'])


def normalize_mask(value, line_count):
    if value is None:
        value = {'confirmed': [], 'kept': []}
    if not isinstance(value, dict) or set(value) != {'confirmed', 'kept'}:
        raise ValueError('Mặt nạ template không hợp lệ.')
    confirmed, kept = value['confirmed'], value['kept']
    if not isinstance(confirmed, list) or not isinstance(kept, list) or any(not isinstance(k, str) for k in kept):
        raise ValueError('Danh sách template không hợp lệ.')
    occupied = set()
    rows = []
    for row in confirmed:
        if not isinstance(row, dict) or set(row) != {'start', 'end', 'source'}:
            raise ValueError('Khoảng template không hợp lệ.')
        a, b = row['start'], row['end']
        if type(a) is not int or type(b) is not int or not 1 <= a <= b <= line_count or row['source'] not in ('candidate', 'manual'):
            raise ValueError('Biên hoặc nguồn template không hợp lệ.')
        region = set(range(a, b+1))
        if region & occupied:
            raise ValueError('Các khoảng template chồng nhau.')
        occupied |= region
        rows.append(dict(row))
    return {'confirmed': sorted(rows, key=lambda row: row['start']), 'kept': sorted(set(kept))}


def mask_lines(mask):
    return {n for row in mask['confirmed'] for n in range(row['start'], row['end']+1)}


def dead_sites(code, language, evidence):
    """Group human evidence; blank/prose-comment gaps do not split a site."""
    language = language_name(language)
    executable = {line for _, line, _ in tokens(code, language)}
    groups = []
    for line in sorted(set(evidence)):
        if groups and not any(n in executable for n in range(groups[-1][-1]+1, line)):
            groups[-1].append(line)
        else:
            groups.append([line])
    return groups
