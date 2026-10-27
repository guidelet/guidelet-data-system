"""Presentation only: never normalize submission text or enforce rubric rules."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from markupsafe import Markup
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.lexers.special import TextLexer
from pygments.styles.default import DefaultStyle
from pygments.token import Comment, Whitespace
from pygments.util import ClassNotFound

RUBRIC = json.loads(
    Path(__file__).with_name("scoring_rubric.json").read_text(encoding="utf-8")
)


class ScoringStyle(DefaultStyle):
    background_color = "#ffffff"
    styles = {**DefaultStyle.styles, Whitespace: "#666666", Comment: "#27605d"}


FORMATTER = HtmlFormatter(nowrap=True, style=ScoringStyle)


def highlighted_code(code: str, language: object) -> Markup:
    name = getattr(language, "value", language)
    alias = {"C": "c", "CPP": "cpp", "JAVA": "java", "PYTHON": "python"}.get(name)
    try:
        lexer = get_lexer_by_name(alias) if alias else TextLexer()
    except ClassNotFound:
        lexer = TextLexer()
    # get_tokens_unprocessed bypasses Pygments' newline/tab preprocessing.
    # HtmlFormatter consumes the exact token stream; it escapes all token text.
    tokens = [(token, value) for _, token, value in lexer.get_tokens_unprocessed(code)]
    output = io.StringIO()
    FORMATTER.format(tokens, output)
    rendered = output.getvalue()
    # Formatter always terminates its last line; remove that added newline only.
    if not code.endswith("\n") and rendered.endswith("\n"):
        rendered = rendered[:-1]
    return Markup(rendered.replace("\r", "&#13;"))


def mixed_indentation(code: str) -> bool:
    prefixes = re.findall(r"^[ \t]+", code, re.MULTILINE)
    return any("\t" in p for p in prefixes) and any(" " in p for p in prefixes)
