import csv
import io
import json
from pathlib import Path

import pytest
from scoring_helpers import (
    checklist_answers,
    compact_answers,
    login,
    score_form,
    score_path,
    token,
)
from sqlalchemy import text

from app.scoring.checklist import (
    SUGGESTERS,
    B1Suggester,
    B2Suggester,
    B3Suggester,
    parameters,
    validate_answers,
)
from app.scoring.code_aids import analyze_code
from app.scoring.export import export_scores_csv
from app.scoring.service import ScoringRejected, save_score

FIXTURES = Path(__file__).parents[1] / "fixtures/checklist"


@pytest.mark.parametrize("file,language", [("names.c", "C"), ("names.cpp", "CPP"), ("Names.java", "JAVA"), ("names.py", "PYTHON")])
def test_language_aids_count_declarations_unused_and_comments(file, language):
    source = (FIXTURES / file).read_text()
    aid = analyze_code(source, language)
    assert {"count", "unused"} <= {row["name"] for row in aid["declarations"]}
    assert "unused" in {row["name"] for row in aid["unused"]}
    assert "count" not in {row["name"] for row in aid["unused"]}
    assert aid["commented_code"]
    assert all(1 <= row["line"] <= len(source.splitlines()) for row in aid["declarations"])
    assert aid["code_lines"] == len(aid["included"])
    assert set(aid["included"]).isdisjoint({row["line"] for row in aid["excluded"]})
    assert len(aid["included"]) + len(aid["excluded"]) == len(source.splitlines())
    assert {"include_import_using_package", "braces_only" if language != "PYTHON" else "comments_only"} <= {row["reason"] for row in aid["excluded"]}


def test_cpp_template_is_exposed_excluded_and_not_dead_code():
    source = (FIXTURES / "template.cpp").read_text()
    aid = analyze_code(source, "CPP")
    template = {r["line"] for r in aid["excluded"] if r["reason"] == "competition_template"}
    assert {2, 3, 4, 5, 6, 7, 9, 10} <= template
    assert aid["code_lines"] == 5
    assert {r["name"] for r in aid["unused"]} == {"unused"}
    assert next(r for r in aid["declarations"] if r["name"] == "chmin")["template"]
    assert "chmin" not in {r["name"] for r in aid["unused"]}


def test_normalized_duplicate_pairs_ignore_literals_names_and_single_io_lines():
    aid = analyze_code('int main(){\n int a=1;\n a += 2;\n int b=3;\n b += 4;\n}', "CPP")
    assert {"first": [2, 3], "second": [4, 5]} in aid["duplicates"]
    assert not analyze_code('x=input()\ny=input()\nz=input()', "PYTHON")["duplicates"]


def test_builtin_collision_and_encoding_are_only_advice():
    aid = analyze_code('max=1\nprint(max) # ????\n', "PYTHON")
    assert next(r for r in aid["declarations"] if r["name"] == "max")["builtin"]
    assert aid["encoding_lines"] == [2]
    assert "suggested" not in aid
    assert analyze_code('print x', "PYTHON")["warnings"]  # Python 2 is not silently treated as no declarations.


def test_all_conditions_required_for_level_four_and_thresholds_are_parameters():
    a = checklist_answers()
    a["B1"].update(code_lines=30, units=2, reused=True)
    assert B1Suggester().suggest(a["B1"]).level == "4"
    a["B1"]["inconsistent"] = True
    assert B1Suggester().suggest(a["B1"]).level == "2"
    p = parameters()
    p["na_max_code_lines"] = 35
    assert B1Suggester(params=p).suggest(a["B1"]).level == "N/A"
    assert B2Suggester().suggest(a["B2"]).level == "3"
    a["B2"]["names"] = [{"name": "maxProfit", "line": 1, "label": "clear", "domain": True}]
    assert B2Suggester().suggest(a["B2"]).level == "4"
    a["B2"]["hard_expression"] = True
    assert B2Suggester().suggest(a["B2"]).level == "2"
    assert B3Suggester().suggest(a["B3"]).level == "3"
    dead = checklist_answers()["B3"]
    dead["dead_sites"] = 2
    assert B3Suggester().suggest(dead).level == "1"
    custom = parameters()
    custom["dead_code_level2_max_sites"] = 2
    assert B3Suggester(params=custom).suggest(dead).level == "2"
    a["B3"].update(consistent=True, comments_appropriate=True)
    assert B3Suggester().suggest(a["B3"]).level == "4"
    a["B3"]["items"]["M8"]["present"] = True
    assert B3Suggester().suggest(a["B3"]).level == "3"


def test_ratio_boundary_and_misleading_override():
    a = checklist_answers()["B2"]
    a["names"] = [{"name": "a", "line": 1, "label": "uninformative", "domain": False}, {"name": "total", "line": 2, "label": "clear", "domain": False}]
    assert B2Suggester().suggest(a).level == "2"  # K == N/2
    a["names"].pop()
    assert B2Suggester().suggest(a).level == "1"
    a["names"][0]["label"] = "misleading"
    assert B2Suggester().suggest(a).level == "1"


@pytest.mark.parametrize("bad", [None, "{}", "{bad", {"B1": {}}, {"answers": []}])
def test_incomplete_answers_are_rejected(bad):
    with pytest.raises(ValueError):
        validate_answers(bad, 20)


def test_override_and_forged_suggestions_are_validated_on_server(web):
    form = score_form()
    form.pop("B1_override_reason")
    with pytest.raises(ScoringRejected, match="khác mức gợi ý"):
        save_score(web.session, web.set_id, web.identifiers[0], "hau", form)
    form = score_form()
    forged = {"answers": compact_answers(), "criteria": {"B1": {"suggested": "3"}}}
    form["checklist"] = json.dumps(forged)
    record = save_score(web.session, web.set_id, web.identifiers[0], "hau", form)
    assert record.checklist["criteria"]["B1"]["suggested"] == "N/A"
    assert record.checklist["criteria"]["B1"]["selected"] == "3"
    assert record.checklist["criteria"]["B1"]["override_reason"]
    row = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, "hau", "hau").decode("utf-8-sig"))))[0]
    assert row["B1_suggested"] == "N/A" and json.loads(row["checklist"]) == record.checklist
    assert row["source"]


def test_evidence_item_lines_and_complete_questions_are_mandatory(web):
    form = score_form(B1_level="1", B1_evidence="")
    with pytest.raises(ScoringRejected, match="bằng chứng"):
        save_score(web.session, web.set_id, web.identifiers[0], "hau", form)
    a = checklist_answers()
    a["B3"]["items"].pop("M11")
    with pytest.raises(ValueError, match="đủ mọi mục"):
        validate_answers(a, 20)
    a = checklist_answers()
    a["B3"]["dead_sites"] = 2
    with pytest.raises(ValueError, match="không khớp"):
        validate_answers(a, 20)
    a = compact_answers()
    a["B3"]["items"]["M1"] = {"present": True, "lines": "999"}
    with pytest.raises(ScoringRejected, match="Số dòng"):
        save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form(checklist=json.dumps(a)))


def test_http_suggestions_never_write_and_definition_session_default(web):
    login(web)
    before = web.session.scalar(text("SELECT count(*) FROM calibration_record"))
    first = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'class="compact-barem" open' in first
    second = web.client.get(score_path(web, 1)).get_data(as_text=True)
    assert 'class="compact-barem" open' not in second
    assert first.index('id="B1-3"') < first.index('id="B1-2"') < first.index('id="B1-1"') < first.index('id="B1-4"') < first.index('id="B1-na"')
    response = web.client.post(score_path(web)+"/suggest", data={"csrf_token": token(web.client), "checklist": json.dumps(compact_answers())})
    assert response.status_code == 200 and response.json["B1"]["level"] == "N/A"
    assert web.session.scalar(text("SELECT count(*) FROM calibration_record")) == before


def test_checklist_new_column_is_nullable_for_legacy_records(web, legacy_v11_score):
    record = legacy_v11_score(web.session, web.set_id, web.identifiers[0], "hau", score_form())
    assert record.checklist is None
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert "checklist-data" not in page and "Bản ghi theo barem v1.1" in page
    exported = export_scores_csv(web.session, web.set_id, "hau", "hau").decode("utf-8-sig")
    row = list(csv.DictReader(io.StringIO(exported)))[0]
    assert row["rubricVersion"] == "v1.1" and row["checklist"] == ""


ANCHORS = json.loads((FIXTURES / "anchors.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", ANCHORS, ids=[row["anchor"] for row in ANCHORS])
def test_each_rubric_anchor_has_code_fixture_and_expected_human_strategy(case):
    from app.scoring.rubric import CURRENT_RUBRIC
    anchor = next(row for row in CURRENT_RUBRIC["criteria"][case["criterion"]]["anchors"] if row["id"] == case["anchor"])
    assert anchor["example"] and case["code"].strip()
    if case["criterion"] == "B1":
        assert case["answers"]["code_lines"] == analyze_code(case["code"], case["language"])["code_lines"]
    assert SUGGESTERS[case["criterion"]]().suggest(case["answers"]).level == case["expected"]


def test_anchor_fixture_coverage_is_complete():
    from app.scoring.rubric import CURRENT_RUBRIC
    assert {row["anchor"] for row in ANCHORS} == {a["id"] for key in SUGGESTERS for a in CURRENT_RUBRIC["criteria"][key]["anchors"]}


@pytest.mark.parametrize("language,code,name", [
    ("PYTHON", "list=1\nprint(list)", "list"),
    ("C", "int getchar(int n){return n;}", "getchar"),
    ("CPP", "int max(int n){return n;}", "max"),
    ("JAVA", "class Demo { int Math=1; int String=2; }", "Math"),
    ("JAVA", "class Demo { int String=2; }", "String"),
])
def test_builtin_name_hints_come_from_language_data(language, code, name):
    assert next(r for r in analyze_code(code, language)["declarations"] if r["name"] == name)["builtin"]


def test_multiple_units_on_one_physical_line_are_valid_answers():
    answers = checklist_answers()
    answers["B1"].update(code_lines=1, units=3)
    assert validate_answers(answers, 1)["B1"]["units"] == 3


def test_python_docstring_is_comment_but_assigned_multiline_string_counts():
    code = '\"\"\"Documentation\nnot code\n\"\"\"\nimport sys\nmessage = \"\"\"first\nsecond\nthird\"\"\"\nprint(message)'
    aid = analyze_code(code, "PYTHON")
    assert aid["included"] == [5, 6, 7, 8]
    assert {row["line"] for row in aid["excluded"]} == {1, 2, 3, 4}
    assert not aid["duplicates"]


def test_d6_template_scope_is_read_from_parameters(monkeypatch):
    from app.scoring.rubric import CURRENT_RUBRIC
    code = (FIXTURES / "template.cpp").read_text()
    normal = analyze_code(code, "CPP")
    monkeypatch.setitem(CURRENT_RUBRIC["parameters"], "template_excluded_from", [])
    changed = analyze_code(code, "CPP")
    assert changed["code_lines"] > normal["code_lines"]
    assert "chmin" in {row["name"] for row in changed["unused"]}
