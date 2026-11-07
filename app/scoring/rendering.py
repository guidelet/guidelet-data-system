"""Sanitized rubric Markdown and sandboxed, offline-math problem documents."""

import html
import re
from html.parser import HTMLParser
from uuid import uuid4

import mistune
import nh3
from markupsafe import Markup

MARKDOWN = mistune.create_markdown(escape=False, plugins=["table"])
TAGS = {
    "p",
    "br",
    "strong",
    "em",
    "b",
    "i",
    "code",
    "pre",
    "ul",
    "ol",
    "li",
    "blockquote",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "hr",
    "a",
    "div",
    "span",
    "sub",
    "sup",
    "var",
    "dl",
    "dt",
    "dd",
}
ATTRIBUTES = {
    "a": {"href", "title"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan", "scope"},
    "ol": {"start"},
}
SOURCE_WARNING = "Đề lấy từ open-r1, số mũ có thể bị mất (ví dụ 105 = 10^5)"
MATH = re.compile(
    r"\$\$\$.*?\$\$\$|\$\$.*?\$\$|\$[^$]+?\$|\\\(.*?\\\)|\\\[.*?\\\]", re.S
)


def sanitize(value):
    return nh3.clean(
        value,
        tags=TAGS,
        attributes=ATTRIBUTES,
        clean_content_tags={"script", "style", "iframe", "object", "svg", "math"},
        url_schemes={"http", "https", "mailto"},
    )


def rubric_markdown(value):
    output = sanitize(MARKDOWN(str(value or "")))
    # Preserve the existing inline spans for historical rubric controls.
    if (
        output.startswith("<p>")
        and output.endswith("</p>\n")
        and output.count("<p>") == 1
    ):
        output = output[3:-5]
    return Markup(output)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def rubric_plain(value):
    parser = PlainText()
    parser.feed(str(rubric_markdown(value)))
    return " ".join("".join(parser.parts).split())


def statement_document(statement, source, static_url):
    source = getattr(source, "value", source)
    preserved = {}
    prefix = "GUIDELETMATH" + uuid4().hex

    def protect(match):
        key = prefix + str(len(preserved)) + "END"
        # HTML statements can encode a TeX comparison as $i &lt; j$.
        # Decode once here, then escape exactly once when restoring the token.
        preserved[key] = html.unescape(match[0])
        return key

    body = MATH.sub(protect, statement)
    if source == "CODEFORCES":
        body = MARKDOWN(body)
    body = sanitize(body)
    for key, value in preserved.items():
        body = body.replace(key, html.escape(value))
    warning = (
        f'<p class="source-warning">{html.escape(SOURCE_WARNING)}</p>'
        if source == "CODEFORCES"
        else ""
    )
    base = html.escape(static_url.rstrip("/"), quote=True)
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="stylesheet" href="{base}/vendor/katex/katex.min.css">
<link rel="stylesheet" href="{base}/statement.css">
<script defer src="{base}/vendor/katex/katex.min.js"></script>
<script defer src="{base}/vendor/katex/contrib/auto-render.min.js"></script>
<script defer src="{base}/statement-math.js"></script>
</head><body>{warning}<main>{body}</main></body></html>'''
