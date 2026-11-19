"""Read-only v1.5 navigation hints. A hit never selects a condition."""
import ast
import builtins
import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation

from app.scoring.code_aids import analyze_code, declarations, language_name, tokens

COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
EXEMPT_NUMBERS = {-1, 0, 1, 2, 10, 26, 128, 256}
NATIVE_NAMES = {
    "C": {"getchar", "putchar", "printf", "scanf", "malloc", "free", "strlen", "size_t", "FILE"},
    "CPP": {"getchar", "putchar", "printf", "scanf", "size_t", "string", "vector", "map", "set", "sort", "min", "max", "cin", "cout"},
    "JAVA": {"String", "Math", "System", "Object", "Integer", "Long", "Double", "Boolean", "Thread", "Class", "Character"},
}


def python_expressions(code):
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    result = set()
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.IfExp) and any(isinstance(child, ast.IfExp) for child in ast.walk(node) if child is not node):
            result.add(("K1", node.lineno))
        if isinstance(node, COMPREHENSIONS):
            parent = parents.get(node)
            while parent is not None and not isinstance(parent, COMPREHENSIONS):
                parent = parents.get(parent)
            if len(node.generators) >= 2 or sum(len(g.ifs) for g in node.generators) >= 2 or parent is not None:
                result.add(("K2", node.lineno))
        if isinstance(node, ast.Lambda) and any(isinstance(child, (ast.IfExp, ast.Lambda, *COMPREHENSIONS)) for child in ast.walk(node.body)):
            result.add(("K3", node.lineno))
        if isinstance(node, ast.BoolOp):
            parent = parents.get(node)
            selector = isinstance(node.op, ast.Or) and any(
                isinstance(child, ast.BoolOp) and isinstance(child.op, ast.And) for child in node.values
            )
            if (isinstance(parent, ast.Expr) and any(isinstance(child, ast.Call) for value in node.values[1:] for child in ast.walk(value))) or (
                selector and isinstance(parent, (ast.Assign, ast.AnnAssign, ast.Return))
            ):
                result.add(("K4", node.lineno))
        if isinstance(node, ast.NamedExpr):
            result.add(("K5", node.lineno))
    return result


def native_expressions(lexed):
    result = set()
    statement = []

    def examine(parts):
        if not parts:
            return
        words = [word for word, _ in parts]
        line = parts[0][1]
        if words.count("?") >= 2:
            result.add(("K1", line))
        if "&&" in words and "=" not in words and words[0] not in {"if", "while", "for", "return"}:
            suffix = words[words.index("&&") + 1:]
            if len(suffix) > 1 and suffix[1] == "(":
                result.add(("K4", line))
        for index, word in enumerate(words):
            if word in {"++", "--"}:
                if len(words) > 2:
                    result.add(("K5", parts[index][1]))
            if word == "=" and "(" in words[:index] and ")" in words[index + 1:]:
                if words[0] == "while" and "getchar" in words and "EOF" in words:
                    continue
                if words[:1] in (["if"], ["while"], ["return"], ["("]) or "=" in words[:index]:
                    result.add(("K5", parts[index][1]))

    depth = 0
    skipped_for_depth = 0
    iterator = iter(enumerate(lexed))
    for index, (word, line, _) in iterator:
        if skipped_for_depth:
            skipped_for_depth += (word == "(") - (word == ")")
            continue
        if word == "for" and index + 1 < len(lexed) and lexed[index + 1][0] == "(":
            next(iterator)
            skipped_for_depth = 1
            examine(statement)
            statement = []
            continue
        if word in {";", "{", "}"} and not depth:
            examine(statement)
            statement = []
        else:
            statement.append((word, line))
            if word == "(":
                depth += 1
            elif word == ")":
                depth = max(0, depth - 1)
    examine(statement)
    return result


def hard_expressions(code, language):
    return python_expressions(code) if language == "PYTHON" else native_expressions(tokens(code, language))


NUMBER = re.compile(r"(?:0[xX][0-9a-fA-F]+|0[bB][01]+|(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)")


def numeric_places(code, lexed, excluded):
    # Token lines identify comments and string literals without executing source.
    eligible = {line for _, line, kind in lexed if kind == "number"}
    groups = defaultdict(list)
    for line, source in enumerate(code.splitlines(), 1):
        if line in excluded or line not in eligible:
            continue
        clean = re.sub(r""" "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' """, "", source, flags=re.X)
        clean = re.split(r"//|#", clean, maxsplit=1)[0]
        if re.search(r"\b(?:final|const|constexpr)\b|^\s*[A-Z][A-Z_0-9]*\s*=", clean):
            continue
        matches = list(NUMBER.finditer(clean))
        index = 0
        while index < len(matches):
            match = matches[index]
            literal = match[0]
            prefix = clean[:match.start()]
            if prefix and (prefix[-1].isalnum() or prefix[-1] == "_"):
                index += 1
                continue
            try:
                value = Decimal(int(literal, 0)) if literal.lower().startswith(("0x", "0b")) else Decimal(literal)
                if prefix.endswith("-") and (not prefix[:-1].rstrip() or prefix[:-1].rstrip()[-1] in "(=,[{:+*/%"):
                    value = -value
                if "e" in literal.lower() and index + 1 < len(matches):
                    following = matches[index + 1]
                    op = clean[match.end():following.start()].strip()
                    if op in ("+", "-") and following[0].isdigit():
                        value += int(following[0]) * (1 if op == "+" else -1)
                        index += 1
                if value not in EXEMPT_NUMBERS:
                    groups[value].append(line)
            except (ValueError, InvalidOperation, OverflowError):
                pass
            index += 1
    return groups


def navigation_hints(code, language, excluded):
    language = language_name(language)
    lexed = tokens(code, language)
    names, _ = declarations(code, language, lexed)
    builtin_names = set(vars(builtins)) | {"raw_input", "xrange", "unicode", "long"} if language == "PYTHON" else NATIVE_NAMES.get(language, set())
    b2 = [{"line": line, "label": kind} for kind, line in sorted(hard_expressions(code, language)) if line not in excluded]
    b2.extend({"line": name.line, "label": f"Che tên có sẵn · {name.name}"} for name in names if name.name in builtin_names and name.line not in excluded)
    b3 = [{"line": item["line"], "label": f"Định danh chưa dùng · {item['name']}"} for item in analyze_code(code, language, excluded)["unused"]]
    for value, places in numeric_places(code, lexed, excluded).items():
        if len(places) >= 2:
            b3.extend({"line": line, "label": f"Hằng số {value}"} for line in sorted(set(places)))
    return {"B2": b2, "B3": b3}
