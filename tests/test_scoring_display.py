"""Presentation regressions against the frozen original v1.1 source."""

import html
import re
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from flask import Flask, render_template

from app.scoring_display import FORMATTER, RUBRIC, highlighted_code, mixed_indentation
from app.scoring_routes import scoring

SOURCE = (Path(__file__).parents[1] / "docs/barem/barem_v1.1-merged.md").read_text(
    encoding="utf-8"
)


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


def test_merged_rubric_matches_markdown_source_and_rendered_text():
    sections = re.split(r"^## ", SOURCE, flags=re.M)
    general = next(
        section for section in sections if section.startswith("Quy tắc chung")
    )
    rules = re.findall(r"^\d+\. (.+)$", general, re.M)
    assert RUBRIC["global_rules"] == rules
    assert RUBRIC["version"] == "v1.1-merged"
    assert RUBRIC["legend"] == next(
        line for line in SOURCE.splitlines() if line.startswith("Mức:")
    )
    assert set(RUBRIC) == {"version", "legend", "global_rules", "criteria"}
    page = render_screen()
    block = re.search(
        r'<details class="global-rules" open>(.*?)</details>', page, re.S
    )[1]
    assert [text(item) for item in re.findall(r"<li>(.*?)</li>", block, re.S)] == rules
    assert page.index('class="global-rules"') < page.index('class="criterion"')
    for criterion in ["B1", "B2", "B3"]:
        source = next(
            section for section in sections if section.startswith(criterion + " ")
        )
        data = RUBRIC["criteria"][criterion]
        assert set(data) == {"title", "levels", "na", "notes"}
        assert set(data["levels"]) == {"4", "3", "2", "1"}
        assert data["title"] == source.splitlines()[0]
        # Inline code delimiters are Markdown formatting, not characters in rendered prose.
        rows = re.findall(r"^\| (4|3|2|1|N/A) \| (.*?) \|$", source, re.M)
        for level, description in rows:
            expected = description.replace("`", "")
            if level == "N/A":
                assert data["na"] == expected
                level_id = "na"
            else:
                assert data["levels"][level] == expected
                level_id = level
            displayed = re.search(
                rf'id="{criterion}-{level_id}-description">(.*?)</p>', page, re.S
            )[1]
            assert text(displayed) == expected
        expected_notes = [
            note.replace("`", "") for note in re.findall(r"^- (.+)$", source, re.M)
        ]
        assert data["notes"] == expected_notes
        criterion_block = re.search(
            rf"<summary>{re.escape(html.escape(data['title']))}</summary>(.*?)</details>",
            page,
            re.S,
        )[1]
        notes_block = re.search(
            r'<div class="criterion-notes">(.*?)</div>', criterion_block, re.S
        )[1]
        assert [
            text(item) for item in re.findall(r"<li>(.*?)</li>", notes_block, re.S)
        ] == expected_notes
        assert criterion_block.index('class="criterion-notes"') < criterion_block.index(
            f'name="{criterion}_evidence"'
        )
        if criterion != "B1":
            assert data["na"] == "Luôn phải cho điểm"
            assert "Luôn phải cho điểm." in source
            assert '<p class="criterion-na">Luôn phải cho điểm.</p>' in criterion_block
            assert 'value="NOT_APPLICABLE_BY_RUBRIC"' not in criterion_block


def test_short_radio_labels_and_no_legacy_rule_codes():
    page = render_screen()
    for number in range(1, 11):
        assert f"R{number}" not in page
    assert "data-rule=" not in page
    assert "rubric-rule" not in page
    labels = re.findall(r'<label class="choice"[^>]*>(.*?)</label>', page, re.S)
    assert len(labels) == 13
    assert [text(label).strip() for label in labels] == [
        *[f"Mức {level}" for level in [1, 2, 3, 4]],
        "N/A",
        *[f"Mức {level}" for level in [1, 2, 3, 4]],
        *[f"Mức {level}" for level in [1, 2, 3, 4]],
    ]
    assert all("level-description" not in label for label in labels)
    template = (
        Path(__file__).parents[1] / "app/templates/scoring/score.html"
    ).read_text(encoding="utf-8")
    assert "show_rules" not in template
    assert "scoring/rubric.html" not in template


def test_original_rubric_is_archived_verbatim():
    root = Path(__file__).parents[1]
    assert (root / "docs/barem/v1.1-original.html").read_text(encoding="utf-8") == (
        root / "tests/fixtures/rubric_v1_1.html"
    ).read_text(encoding="utf-8")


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
