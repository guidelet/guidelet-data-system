"""Source fidelity, explicit decisions and version-isolated scoring pages."""
import hashlib
import html
import re
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError
from scoring_helpers import login, score_form, score_path

from app.models.label import QualityScore
from app.scoring.export import export_scores_csv
from app.scoring.rubric import CURRENT_RUBRIC, load_rubric
from app.scoring.rubric_schema import RubricV13
from app.scoring.rubric_source import OUTPUT, SOURCE, compile_source
from app.scoring.service import RUBRIC, save_score
from app.scoring.symbols import read_lookup


def test_json_regenerates_exactly_and_every_source_row_matches_by_id():
    content = SOURCE.read_text(encoding="utf-8")
    data = RubricV13.model_validate_json(OUTPUT.read_text(encoding="utf-8"))
    assert data == compile_source()
    assert data.source_sha256 == hashlib.sha256(content.encode()).hexdigest()
    # Pin the entire original Appendix A, including metadata, decisions and tables.
    assert data.source_sha256 == "2ca81c4531b490c20cbed319311e00ea9f157704f3c9f2bb9cef2b66739d2a5d"
    for key in ("B1", "B2", "B3"):
        section = content.split("## " + key + ".", 1)[1].split("\n## ", 1)[0]
        criterion = data.criteria[key]
        for level in criterion.levels:
            assert all(value in section for value in level.when + level.not_when)
            assert level.when_preamble in section and level.not_when_preamble in section
            assert level.evidence in section
            assert level.evidence_required == ("bắt buộc" in level.evidence.lower())
        for number, definition in enumerate(criterion.definitions, 1):
            assert definition.id == f"{key}.D{number}"
            columns = [definition.term, definition.meaning]
            if definition.does_not_count:
                columns.append(definition.does_not_count)
                assert definition.counts == definition.meaning
            assert "| " + " | ".join(columns) + " |" in section
        for question in criterion.questions:
            if key == "B3":
                assert f"### Câu hỏi kiểm tra — {question.text}" in section
            else:
                assert f"| {question.id} | {question.text} | {question.answer} |" in section
        for item in criterion.items:
            assert f"| {item.id}. {item.text} | {item.group_text} |" in section
        for number, anchor in enumerate(criterion.anchors, 1):
            assert anchor.id == f"{key}.A{number}"
            assert f"| {anchor.example} | {anchor.submissions} | {anchor.meaning} |" in section
        assert all("- " + rule in section for rule in criterion.rules)
    assert len(data.criteria["B1"].questions) == 6
    assert len(data.criteria["B2"].questions) == 3
    assert len(data.criteria["B3"].items) == 11
    for decision in data.decisions:
        assert f"| {decision.id} | {decision.topic} | {decision.chosen} | {decision.rejected} |" in content


def test_named_decisions_and_groups_live_in_data():
    data = RubricV13.model_validate(CURRENT_RUBRIC)
    p = data.parameters
    import json
    assert p.model_dump() == json.loads((Path(__file__).parents[1] / 'fixtures/rubric_v13_parameters_before_display.json').read_text(encoding='utf-8'))
    assert p.na_max_code_lines == 15
    assert set(p.code_line_exclusions) == {"blank", "braces_only", "include_import_using_package", "comments_only", "competition_template"}
    assert p.b2_level1_ratio == 0.5 and p.b2_level1_operator == ">"
    assert p.b2_level2_min_uninformative_names == 1
    assert p.dead_code_level2_max_sites == 1
    assert p.level_count == 4
    assert p.template_excluded_from == ["B1_code_lines", "B3_dead_code"]
    assert p.misleading_name_level == 1
    assert (p.hard_expression_criterion, p.hard_expression_level) == ("B2", 2)
    assert {m.id for m in data.criteria["B3"].items if m.group == "systemic"} == {"M1", "M2"}
    assert {m.id for m in data.criteria["B3"].items if m.group == "local"} == {"M3", "M4", "M5", "M6", "M7"}
    assert {m.id for m in data.criteria["B3"].items if m.group == "blocks_level_4"} == {"M8", "M9", "M10", "M11"}
    assert {c.language for c in data.language_conventions} == {"Java", "Python", "C/C++"}
    assert data.criteria["B4"].unavailable_reason == "NO_TEST_DATA"


@pytest.mark.parametrize("field", ["levels", "questions", "items"])
def test_schema_rejects_duplicate_ids(field):
    value = deepcopy(CURRENT_RUBRIC)
    value["criteria"]["B3"][field].append(deepcopy(value["criteria"]["B3"][field][0]))
    with pytest.raises(ValidationError):
        RubricV13.model_validate(value)


def test_problem_lookup_is_separate_unverified_and_matches_appendix():
    content = SOURCE.read_text(encoding="utf-8")
    rows = read_lookup()
    assert len(rows) == 12
    for row in rows:
        assert not row.verified and row.source_reference
        assert f"| {row.problem_id.removeprefix('codenet-')} | {row.title} | {row.source_text} |" in content
        assert all(symbol in row.source_text for symbol in row.symbols)
    assert next(row for row in rows if row.problem_id == "codenet-p02417").symbols == []


def test_v13_is_default_and_reference_is_read_only_without_a_score_form(web):
    record = save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form())
    assert web.session.get(QualityScore, record.qualityScoreId).rubricConfigId == "v1.3"
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    assert 'href="/score/rubric/v1.3"' in page
    assert "Xem barem hiện hành (v1.3)" in page
    assert "Nội dung tham khảo hiện hành" not in page
    assert "không quá 15 dòng code" in page
    response = web.client.get("/score/rubric/v1.3")
    assert response.status_code == 200
    reference = response.get_data(as_text=True)
    # base.html has a logout form. A reference page must have no forms at all.
    assert "<form" not in reference
    assert "Barem v1.3" in reference
    assert "<strong>Không có tên nào</strong>" in reference
    from test_scoring_display import text as visible_text
    rendered_text = visible_text(reference)
    for criterion in CURRENT_RUBRIC["criteria"].values():
        for level in criterion["levels"]:
            for condition in level["when"] + level["not_when"]:
                assert condition.replace('**','').replace('*','').replace('`','') in rendered_text
        for anchor in criterion["anchors"]:
            assert anchor["submissions"].replace('`','') in rendered_text
    assert web.client.get("/score/rubric/unknown").status_code == 404
    assert web.client.post("/score/rubric/v1.3").status_code in (400, 404, 405)


def test_v12_record_uses_v12_content_retains_id_version_and_csv(web, monkeypatch):
    with monkeypatch.context() as previous:
        previous.setitem(RUBRIC, "rubricConfigId", "v1.2")
        record = save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form())
    identifier = record.id, record.qualityScoreId
    login(web)
    page = web.client.get(score_path(web)).get_data(as_text=True)
    old = load_rubric("v1.2")
    assert old["criteria"]["B2"]["notes"][0] in page
    assert html.escape(CURRENT_RUBRIC["criteria"]["B1"]["questions"][5]["text"]) not in page
    assert "Bản ghi theo barem v1.2" in page
    assert 'href="/score/rubric/v1.3"' in page
    updated = save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form(freeNotes="Edited v1.2"))
    assert (updated.id, updated.qualityScoreId) == identifier
    assert web.session.get(QualityScore, updated.qualityScoreId).rubricConfigId == "v1.2"
    import csv
    import io
    rows = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, "hau", "hau").decode("utf-8-sig"))))
    assert {row["rubricVersion"] for row in rows} == {"v1.2"}


def test_v11_archive_content_is_derived_from_historical_source():
    source = (Path(__file__).parents[1] / "fixtures/barem_v1_1_merged.md").read_text(encoding="utf-8")
    old = load_rubric("v1.1")
    assert old["source_notice"] in source
    for key in ("B1", "B2", "B3"):
        section = next(s for s in re.split(r"^## ", source, flags=re.M) if s.startswith(key + " "))
        assert old["criteria"][key]["notes"] == [n.replace("`", "") for n in re.findall(r"^- (.+)$", section, re.M)]
        assert old["criteria"][key]["levels"] == {level: text.replace("`", "") for level, text in re.findall(r"^\| (4|3|2|1) \| (.*?) \|$", section, re.M)}


def test_historical_v11_and_v12_csv_versions_remain_exact(web, monkeypatch):
    import csv
    import io
    for version, identifier in zip(("v1.1", "v1.2"), web.identifiers, strict=True):
        with monkeypatch.context() as old:
            old.setitem(RUBRIC, "rubricConfigId", version)
            save_score(web.session, web.set_id, identifier, "hau", score_form())
    rows = list(csv.DictReader(io.StringIO(export_scores_csv(web.session, web.set_id, "hau", "hau").decode("utf-8-sig"))))
    assert {row["rubricVersion"] for row in rows} == {"v1.1", "v1.2"}
