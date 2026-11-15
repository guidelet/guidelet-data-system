"""Conservative source hints. No helper writes scores, labels or evidence."""
import ast
import io
import re
import tokenize
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass

from app.scoring.checklist import SUPPORT, parameters

TOKEN = re.compile(r'(?P<comment>//[^\n]*|/\*[\s\S]*?\*/)|(?P<string>"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|(?P<id>\b[A-Za-z_]\w*\b)|(?P<number>\b\d+(?:\.\d+)?\b)|(?P<op>==|!=|<=|>=|\+\+|--|&&|\|\||::|\S)')
KEYWORDS = set('if else for while do return break continue switch case class struct enum public private protected static final const volatile signed unsigned short long int float double char void bool boolean byte new auto def import from try except with yield lambda true false None null using typedef namespace template typename include package'.split())
TYPES = set('int float double char void bool boolean byte short long auto String var size_t string Integer List Map Set vector'.split())


@dataclass(frozen=True)
class Declaration:
    name: str
    line: int
    kind: str
    builtin: bool = False


def language_name(language):
    return str(getattr(language, "value", language)).upper().replace("C++", "CPP")


def tokens(code, language):
    if language == "PYTHON":
        result = []
        docstrings = set()
        try:
            for parent in ast.walk(ast.parse(code)):
                body = getattr(parent, "body", None)
                if isinstance(body, list) and body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                    docstrings.add((body[0].value.lineno, body[0].value.col_offset))
        except SyntaxError:
            pass
        try:
            for token in tokenize.generate_tokens(io.StringIO(code).readline):
                if token.type in (tokenize.NAME, tokenize.NUMBER, tokenize.STRING, tokenize.OP):
                    if token.type == tokenize.STRING and token.start in docstrings:
                        continue
                    rows = range(token.start[0], token.end[0]+1) if token.type == tokenize.STRING else [token.start[0]]
                    result.extend((token.string, row, "id" if token.type == tokenize.NAME else "number" if token.type == tokenize.NUMBER else "string" if token.type == tokenize.STRING else "op") for row in rows)
        except (tokenize.TokenError, IndentationError, SyntaxError):
            pass
        return result
    return [(m.group(), code.count("\n", 0, m.start()) + 1, m.lastgroup) for m in TOKEN.finditer(code) if m.lastgroup != "comment"]


def declarations(code, language, lexed):
    result = []
    warnings = []
    if language == "PYTHON":
        try:
            tree = ast.parse(code)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    result.append((node.name, node.lineno, "class" if isinstance(node, ast.ClassDef) else "function"))
                elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                    result.append((node.id, node.lineno, "variable"))
                elif isinstance(node, ast.arg):
                    result.append((node.arg, node.lineno, "parameter"))
        except SyntaxError:
            warnings.append("Python ast không đọc được (có thể là Python 2/lỗi cú pháp); kiểm tên thủ công, không dùng sự thiếu tên để suy ra điểm.")
    else:
        for i, (word, line, kind) in enumerate(lexed):
            if kind != "id" or word in KEYWORDS:
                continue
            prev = lexed[i-1][0] if i else ""
            previous = [t[0] for t in lexed[max(0, i-5):i]]
            nxt = lexed[i+1][0] if i+1 < len(lexed) else ""
            if prev in {"class", "struct", "enum"}:
                result.append((word, line, "class"))
            elif prev in TYPES or prev in {"*", "&", ">"} and any(w in TYPES for w in previous):
                result.append((word, line, "function" if nxt == "(" else "variable"))
            elif prev == ",":
                # Same declaration (not function-call arguments).
                start = i-2
                while start >= 0 and lexed[start][0] not in {";", "{", "}", "("}:
                    start -= 1
                if any(t[0] in TYPES for t in lexed[start+1:i]):
                    result.append((word, line, "variable"))
            elif prev == "define":
                result.append((word, line, "constant"))
    seen = set()
    names = []
    for name, line, kind in sorted(result, key=lambda r: (r[1], r[0])):
        if (name, line) not in seen:
            names.append(Declaration(name, line, kind, name in SUPPORT["builtins"].get(language, [])))
            seen.add((name, line))
    return names, warnings


def template_lines(code, language):
    """Expose heuristic exclusions so raters can correct the final count."""
    lines = code.splitlines()
    excluded = set()
    helpers = set(SUPPORT.get("template_helpers", []))
    before_entry = True
    in_utility = False
    depth = 0
    continuation = False
    for number, line in enumerate(lines, 1):
        text = line.strip()
        if re.search(r"\b(?:main|solve)\s*\(", text):
            before_entry = False
        if language in {"C", "CPP"}:
            utility = before_entry and (text.startswith(("#define", "typedef ", "using ", "template")) or any(re.search(r"\b"+re.escape(name)+r"\s*\(", text) for name in helpers))
            if utility or in_utility or continuation:
                excluded.add(number)
                depth += text.count("{") - text.count("}")
                in_utility = depth > 0 or text.startswith("template") and "{" not in text
                continuation = text.endswith("\\")
        if re.search(r"(?:ios(?:::|\.)sync_with_stdio|ios_base::sync_with_stdio|cin\.tie|cout\.tie|sys\.setrecursionlimit)", text):
            excluded.add(number)
        if language == "PYTHON" and before_entry and re.match(r"(?:input|readline)\s*=\s*sys\.stdin\.", text):
            excluded.add(number)
    return excluded


def analyze_code(code, language, confirmed=None):
    language = language_name(language)
    lines = code.splitlines()
    lexed = tokens(code, language)
    names, warnings = declarations(code, language, lexed)
    template = template_lines(code, language) if confirmed is None else set(confirmed)
    count_template = template if confirmed is not None or 'B1_code_lines' in parameters()['template_excluded_from'] else set()
    dead_template = template if confirmed is not None or 'B3_dead_code' in parameters()['template_excluded_from'] else set()
    if confirmed is not None:
        lexed = [row for row in lexed if row[1] not in template]
        names = [name for name in names if name.line not in template]
    per_line = defaultdict(list)
    for word, line, kind in lexed:
        per_line[line].append((word, kind))
    excluded = []
    included = []
    for number, raw in enumerate(lines, 1):
        words = per_line[number]
        text = raw.strip()
        reason = ("competition_template" if number in count_template else "blank" if not text else
                  "include_import_using_package" if re.match(r"(?:#\s*include\b|import\b|from\b|package\b|using\s+namespace\b)", text) else
                  "comments_only" if not words else "braces_only" if all(word in {"{", "}", ";"} for word, _ in words) else None)
        if reason and reason in parameters()["code_line_exclusions"]:
            excluded.append({"line": number, "reason": reason, "text": raw})
        else:
            included.append(number)
    signatures = defaultdict(list)
    width = parameters()["repeat_min_lines"]
    for index in range(len(included) - width + 1):
        group = included[index:index+width]
        if all(all(kind == "string" for _, kind in per_line[n]) for n in group):
            continue
        if all(re.search(r"(?:\b(?:scanf|printf|print|input|puts)\s*\(|\b(?:cin|cout)\s*(?:>>|<<)|System\.out\.)", lines[n-1]) for n in group):
            continue
        signature = tuple(tuple(word if kind == "op" or word in KEYWORDS else "CONST" if kind in {"string", "number"} else "NAME" for word, kind in per_line[n]) for n in group)
        if all(signature):
            signatures[signature].append(group)
    duplicates = []
    for groups in signatures.values():
        for first, second in zip(groups, groups[1:], strict=False):
            if first[-1] < second[0]:
                duplicates.append({"first": first, "second": second})
    uses = Counter(word for word, _, kind in lexed if kind == "id")
    declared = Counter(name.name for name in names)
    unused = [asdict(name) for name in names if name.line not in dead_template and name.name not in SUPPORT["ignored_declarations"].get(language, []) and uses[name.name] <= declared[name.name]]
    comments = []
    if language == "PYTHON":
        candidates = [(n, line.split("#", 1)[1]) for n, line in enumerate(lines, 1) if "#" in line and line.lstrip().startswith("#")]
    else:
        candidates = [(code.count("\n", 0, m.start()) + 1 + i, text) for m in TOKEN.finditer(code) if m.lastgroup == "comment" for i, text in enumerate(m.group().splitlines())]
    for number, comment in candidates:
        if number not in dead_template and not re.search(r"\bTODO\b", comment) and re.search(r"(?:\b(?:return|printf|scanf|print|System\.out)\b|\w+\s*=(?!=)|[{};])", comment):
            comments.append({"line": number, "text": comment})
    dead_lines = sorted({row["line"] for row in unused + comments})
    sites = sum(index == 0 or line > dead_lines[index-1] + 1 for index, line in enumerate(dead_lines))
    return {"language": language, "code_lines": len(included), "included": included, "excluded": excluded,
            "executable_lines": sorted({line for _, line, _ in tokens(code, language)}),
            "duplicates": duplicates, "declarations": [{**asdict(name), "template": name.line in template} for name in names],
            "unused": unused, "commented_code": comments, "dead_sites": sites,
            "encoding_lines": [n for n, line in enumerate(lines, 1) if re.search(r"\?{2,}", line)], "warnings": warnings}
