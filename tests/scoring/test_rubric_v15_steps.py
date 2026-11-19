import json

import pytest

from app.scoring.rubric_v15 import SOURCE, compile_steps, prepare_v15, validated_level


@pytest.fixture
def catalog():
    return compile_steps(SOURCE.read_text(encoding="utf-8"))


def test_defects_take_precedence_over_level_four(catalog):
    assert validated_level("B2", {"B2-6": []}, catalog, 20) == "4"
    assert validated_level("B2", {"B2-6": [], "B2-block-2": [4]}, catalog, 20) == "3"
    assert validated_level("B2", {"B2-4": [3], "B2-2": [4, 5]}, catalog, 20) == "1"
    assert validated_level("B3", {"B3-7": []}, catalog, 20) == "3"
    with pytest.raises(ValueError):
        validated_level("B3", {}, catalog, 20)


@pytest.mark.parametrize("criterion", ["B1", "B2", "B3"])
def test_all_defects_require_evidence(catalog, criterion):
    for condition in catalog[criterion]:
        if condition["evidence_required"]:
            with pytest.raises(ValueError):
                validated_level(criterion, {condition["id"]: []}, catalog, 20)


def test_repeat_counts_preserve_adjacent_copy_boundaries(catalog):
    copies = [[1, 2], [3, 4], [5, 6]]
    assert validated_level("B1", {"B1-2": copies}, catalog, 20) == "1"
    with pytest.raises(ValueError):
        validated_level("B1", {"B1-4": copies}, catalog, 20)
    with pytest.raises(ValueError):
        validated_level("B1", {"B1-2": copies}, catalog, 20, {4})



def test_server_counts_distinct_lines_and_separate_dead_code_sites():
    selected = {"B1": {"selected": {"B1-8": []}}, "B2": {"selected": {"B2-2": [4, 4]}},
                "B3": {"selected": {"B3-2": [1, 3]}}}
    code = "# old code\n# prose\n# more old code\nprint(1)\n# old code"
    mask = {"confirmed": [], "kept": []}

    def prepare():
        return prepare_v15({"checklist": json.dumps({"schema_version": 5, "criteria": selected})}, code, mask, "PYTHON")

    with pytest.raises(ValueError, match="hai dòng khác nhau"):
        prepare()
    selected["B2"]["selected"]["B2-2"] = [4, 5]
    with pytest.raises(ValueError, match="hai chỗ"):
        prepare()
    selected["B3"]["selected"]["B3-2"] = [1, 5]
    assert prepare()[1]["criteria"]["B3"]["level"] == "1"
    selected["B1"]["selected"] = {}
    with pytest.raises(ValueError, match="ít nhất một lựa chọn"):
        prepare()
