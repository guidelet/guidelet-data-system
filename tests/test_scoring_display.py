"""Presentation regressions against the frozen original v1.1 source."""

import html
import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, render_template

from app.scoring_display import FORMATTER, RUBRIC, highlighted_code, mixed_indentation
from app.scoring_routes import scoring

SOURCE = (Path(__file__).parent / "fixtures/rubric_v1_1.html").read_text(
    encoding="utf-8"
)
EXPECTED = {
    "R1": ["B1:4", "B1:3"],
    "R2": ["B1:na"],
    "R3": ["B3:general", "B2:4"],
    "R4": ["B3:3", "B3:2"],
    "R5": ["B2:2", "B2:1"],
    "R6": ["general"],
    "R7": ["B2:2"],
    "R8": ["B3:4"],
    "R9": ["B3:2", "B3:4", "B1:general"],
    "R10": ["B1:1", "B1:2", "B1:general"],
}


class Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def text(markup):
    parser = Text()
    parser.feed(str(markup))
    return "".join(parser.parts)


def render_screen(
    code="\n    print(1)\n\n", language="PYTHON", opened=True, values=None
):
    app = Flask(
        __name__, template_folder=str(Path(__file__).parents[1] / "app/templates")
    )
    app.secret_key = "test"
    app.register_blueprint(scoring)
    with app.test_request_context():
        return render_template(
            "scoring/score.html",
            eval_set=SimpleNamespace(id="CAL-A"),
            submission=SimpleNamespace(
                id="sample", code=code, originalLanguage=SimpleNamespace(value=language)
            ),
            problem=SimpleNamespace(title="Sample", statement="<p>Task</p>"),
            highlighted=highlighted_code(code, language),
            mixed_indent=mixed_indentation(code),
            line_numbers=range(1, code.count("\n") + 2),
            rubric=RUBRIC,
            highlight_css=FORMATTER.get_style_defs(".source-code"),
            opened=opened,
            values=values or {},
            submitted=False,
            error=None,
            csrf_token=lambda: "test",
            current_rater="hau",
        )


@pytest.mark.parametrize(
    "code",
    [
        "\n    def f():\n        pass\n\n",
        "\n\tdef f():\n\t\tpass\n\n",
        "\n\tdef f():\n    pass\n\n",
        "",
        "x",
        "x\r\n\t y\r\n",
        "<script>alert('x & y')</script>\n",
        "\n\n",
        "x\r",
        "á = 1\n",
    ],
)
@pytest.mark.parametrize("language", ["PYTHON", "CPP", "unknown"])
def test_code_text_is_verbatim(code, language):
    assert text(highlighted_code(code, language)) == code
    page = render_screen(code, language)
    block = re.search(r'<pre class="source-code"[^>]*>(.*?)</pre>', page, re.S)[1]
    assert text(block) == code
    # An element before a leading newline prevents the HTML pre parser dropping it.
    assert block.startswith("<span></span>")


def test_lexers_and_escape():
    assert 'class="k"' in highlighted_code("def f(): pass", "PYTHON")
    assert 'class="k' in highlighted_code("struct Item { int x; };", "CPP")
    assert "<span" not in highlighted_code("def f(): pass", "alien")
    value = highlighted_code("<script>&</script>", "PYTHON")
    assert "<script>" not in value
    assert "&lt;" in value and "&amp;" in value


@pytest.mark.parametrize(
    "code,expected",
    [
        ("    x\n    y", False),
        ("\tx\n\ty", False),
        ("\tx\n    y", True),
        (" \tx", True),
        ("x = ' \t'", False),
    ],
)
def test_indentation_warning(code, expected):
    assert mixed_indentation(code) is expected
    assert ("Thụt lề trộn:" in render_screen(code)) is expected


def test_rubric_source_text_unchanged():
    paras = re.findall(r"<p>(.*?)</p>", SOURCE, re.S)
    assert RUBRIC["legend"] == text(paras[0])
    assert RUBRIC["mandatory"] == text(paras[1])
    for index, paragraph in enumerate(paras[2:], 1):
        assert f"R{index}: " + RUBRIC["rules"][str(index)] == text(paragraph)
    rows = re.findall(r"<tr>(.*?)</tr>", SOURCE, re.S)[1:]
    for criterion, row in zip(["B1", "B2", "B3"], rows, strict=True):
        cells = re.findall(r"<t[hd]>(.*?)</t[hd]>", row, re.S)
        data = RUBRIC["criteria"][criterion]
        assert data["title"] == text(cells[0])
        for level, cell in zip(["4", "3", "2", "1"], cells[1:5], strict=True):
            assert data["levels"][level]["text"] == text(cell)
        assert data["na"]["text"] == text(cells[5])
    assert RUBRIC["version"] == "v1.1-merged"


def test_every_rendered_rule_has_exact_position_and_text():
    page = render_screen()
    occurrences = re.findall(
        r'<p class="rubric-rule" data-rule="(R\d+)" data-position="([^"]+)">(.*?)</p>',
        page,
        re.S,
    )
    assert Counter((r, pos) for r, pos, _ in occurrences) == Counter(
        (r, pos) for r, positions in EXPECTED.items() for pos in positions
    )
    source_rules = {
        f"R{i}": text(p)
        for i, p in enumerate(re.findall(r"<p>(.*?)</p>", SOURCE, re.S)[2:], 1)
    }
    for rule, _, body in occurrences:
        assert text(body) == source_rules[rule]
    mandatory = re.search(r'<div class="mandatory-rules">(.*?)</div>', page, re.S)[1]
    assert text(mandatory) == RUBRIC["mandatory"]
    assert page.index('class="mandatory-rules"') < page.index('class="criterion"')
    for data in RUBRIC["criteria"].values():
        for level in data["levels"].values():
            assert html.escape(level["text"]) in page


def test_notes_gate_still_hides_rubric():
    page = render_screen(opened=False)
    assert "data-rule=" not in page
    assert 'name="B1_level"' not in page


def test_kappa_matches_pre_g2a_report(tmp_path):
    import json

    from pipelines.calibration.kappa import build_report, parse_args

    fixture = Path(__file__).parent / "fixtures"
    report = build_report(
        parse_args(
            [
                "--rater-a",
                str(fixture / "g2a_hau_CAL-A.csv"),
                "--rater-b",
                str(fixture / "g2a_khoi_CAL-A.csv"),
                "--phase",
                "CAL-A",
                "--out",
                str(tmp_path / "unused"),
            ]
        )
    )
    for source in report["parameters"]["sources"]:
        source["path"] = Path(source["path"]).name
    baseline = json.loads(
        (fixture / "g2a_kappa_before.json").read_text(encoding="utf-8")
    )
    assert report == baseline
