import pytest

from app.scoring.rubric_v15 import SOURCE, compile_steps, validated_level


@pytest.fixture
def catalog():
    return compile_steps(SOURCE.read_text(encoding="utf-8"))


def test_defects_take_precedence_over_level_four(catalog):
    assert validated_level("B2", {"B2-6": []}, catalog, 20) == "4"
    assert validated_level("B2", {"B2-6": [], "B2-block-2": [4]}, catalog, 20) == "3"
    assert validated_level("B2", {"B2-4": [3], "B2-2": [4, 5]}, catalog, 20) == "1"
    assert validated_level("B3", {}, catalog, 20) == "3"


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
