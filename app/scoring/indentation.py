"""Conservative, token based reading hints, independent of Flask and persistence.

Line zero is a diagnostic for the whole file, never a source-line finding.
These hints do not implement rubric rules or infer scores.
"""

from __future__ import annotations

import re
from collections import Counter

from pygments.lexers import get_lexer_by_name
from pygments.lexers.special import TextLexer
from pygments.token import Comment, Error, String

from app.scoring.schemas import IndentationFinding

ALIASES = {"C": "c", "CPP": "cpp", "JAVA": "java", "PYTHON": "python"}
MESSAGES = {
    "MIXED": "Thụt lề trộn: tab và dấu cách không nhất quán",
    "UNIT": "Độ thụt không là bội của bước thụt chủ đạo",
    "DEPTH": "Độ thụt không khớp cấu trúc khối",
}


def _masked(code, lexer):
    masked = []
    error_lines = set()
    string_lines = set()
    line = 1
    for _, token, value in lexer.get_tokens_unprocessed(code):
        if token in Error:
            error_lines.add(line)
        if token in Comment or token in String:
            # A string is an expression, while a comment alone is not code.
            marker = "s" if token in String else " "
            if token in String:
                string_lines.update(range(line + 1, line + value.count("\n") + 1))
            masked.append("".join(c if c in "\r\n" else marker for c in value))
        else:
            masked.append(value)
        line += value.count("\n")
    return "".join(masked).split("\n"), error_lines, string_lines


def analyze_indentation(code: str, language: object) -> list[IndentationFinding]:
    """Return advisory findings; malformed structure disables DEPTH globally."""
    name = str(getattr(language, "value", language)).upper()
    code = code.replace("\r\n", "\n").replace("\r", "\n")
    alias = ALIASES.get(name)
    lexer = get_lexer_by_name(alias) if alias else TextLexer()
    clean, error_lines, string_lines = _masked(code, lexer)
    invalid = False
    rows = []
    delimiters = []
    continued = False
    logical_end_lines = set()
    preprocessor_continuation = False
    previous_code = None
    mixed_rows = []
    for number, (raw, masked) in enumerate(zip(code.split("\n"), clean, strict=True), 1):
        body = masked.strip()
        if name != "PYTHON" and (preprocessor_continuation or raw.lstrip().startswith("#")):
            preprocessor_continuation = raw.rstrip().endswith("\\")
            continue
        if not body:
            continue
        invalid |= number in error_lines
        prefix = re.match(r"[ \t]*", raw)[0]
        width = len(prefix.expandtabs(4))
        skip = continued or bool(delimiters) or number in string_lines
        if not skip:
            mixed_rows.append((number, prefix))
        if name in {"C", "CPP", "JAVA"} and previous_code is not None:
            skip |= not previous_code.endswith((";", "{", "}", ":"))
            # An Allman opening brace starts a block, not an expression line.
            if body == "{":
                skip = False
        for char in body:
            if char in ("([{" if name == "PYTHON" else "(["):
                delimiters.append(char)
            elif char in (")]}" if name == "PYTHON" else ")]"):
                if not delimiters or delimiters.pop() != {")": "(", "]": "[", "}": "{"}[char]:
                    invalid = True
        continued = bool(re.search(r"(?:\\|[+*/%=,&|^?<>!-])$", body))
        if not delimiters and not continued:
            logical_end_lines.add(number)
        rows.append((number, prefix, width, body, skip))
        previous_code = body
    invalid |= bool(delimiters) or continued
    findings = []

    def add(line, kind):
        findings.append(IndentationFinding(line, kind, MESSAGES[kind]))

    styles = Counter("tab" if "\t" in p else "space" for _, p in mixed_rows if p and not (" " in p and "\t" in p))
    minority = {style for style, count in styles.items() if count == min(styles.values())} if len(styles) == 2 else set()
    mixed_file = len(styles) == 2 or any(" " in prefix and "\t" in prefix for _, prefix in mixed_rows)
    for number, prefix in mixed_rows:
        if (mixed_file and "\t" in prefix) or (prefix and ("tab" if "\t" in prefix else "space") in minority):
            add(number, "MIXED")
    # Tab widths are ambiguous in a mixed file. Still update block structure,
    # but do not compare those rows' widths or infer the unit from them.
    rows = [(n, p, width, body, skip or (mixed_file and "\t" in p)) for n, p, width, body, skip in rows]
    relevant = [row for row in rows if not row[4]]
    increases = []
    previous = 0
    for _, _, width, _, _ in relevant:
        if width > previous:
            increases.append(width - previous)
        previous = width
    counts = Counter(increases)
    unit = counts.most_common(1)[0][0] if counts else 4
    if len(increases) >= 3:
        for number, _, width, _, _ in relevant:
            if width % unit:
                add(number, "UNIT")
    if not alias:
        return findings
    depth_findings = []
    if name == "PYTHON":
        levels = [0]
        previous_body = ""
        for number, _, width, body, skip in rows:
            if skip:
                if number in logical_end_lines:
                    previous_body = body
                continue
            bad = False
            if width > levels[-1]:
                bad = not previous_body.endswith(":")
                levels.append(width)
            elif width < levels[-1]:
                while levels and levels[-1] > width:
                    levels.pop()
                bad = not levels or levels[-1] != width
                if bad:
                    levels.append(width)
            if bad:
                depth_findings.append(number)
            previous_body = body
    else:
        stack = []
        pending = False
        case_style = None
        for number, _, width, body, skip in rows:
            leading = len(body) - len(body.lstrip("}"))
            expected = max(0, len(stack) - leading)
            switch = next((item for item in reversed(stack) if item[0] == "switch"), None)
            is_case = bool(re.match(r"(?:case\b.*|default)\s*:", body))
            if switch:
                closes_switch = leading >= len(stack) - next(i for i, item in enumerate(stack) if item is switch)
                if is_case and not skip:
                    style = width // unit - (len(stack) - 1)
                    if width % unit or style not in (0, 1) or (case_style is not None and case_style != style):
                        depth_findings.append(number)
                    else:
                        case_style = style
                        switch[1] = style
                if switch[1] == 0 and not closes_switch:
                    expected -= 1
                if not is_case and switch[1] is not None and not closes_switch:
                    expected += 1
            if not skip and not is_case and width != max(0, expected + (1 if pending and not body.startswith("{") else 0)) * unit:
                # Labels and access specifiers have intentionally flexible alignment.
                if not re.match(r"(?:\w+|public|private|protected)\s*:", body):
                    depth_findings.append(number)
            if not skip or body.endswith(";") or "{" in body:
                pending = False
            for char in body:
                if char == "{":
                    stack.append(["switch" if re.search(r"\bswitch\s*\(", body) else "block", None])
                elif char == "}":
                    if stack:
                        stack.pop()
                    else:
                        invalid = True
            if re.match(r"(?:if|for|while|else)\b", body) and "{" not in body and not body.endswith(";"):
                pending = True
        invalid |= bool(stack)
    if invalid:
        findings.append(IndentationFinding(0, "DEPTH", "Không phân tích được cấu trúc khối"))
    else:
        for number in sorted(set(depth_findings)):
            add(number, "DEPTH")
    return sorted(findings, key=lambda finding: (finding.line, finding.kind))
