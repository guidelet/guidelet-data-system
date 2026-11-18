"""Only addresses change; original evidence and scoring decisions stay auditable."""
import copy

import pytest

from app.warehouse.doubled_newlines import inspect_doubled_lf
from app.warehouse.normalization_mapping import convert_record


def test_both_evidence_representations_and_template_masks_without_score_changes():
    record = {
        "quality_score": {"id": "test-score", "rubricConfigId": "v1.3", "weightedTotal": .5},
        "criterion_scores": [{"criterionId": "B3", "score": 1}],
        "evidence": [{"qualityScoreId": "test-score", "criterionId": "B3", "lineNumber": n} for n in [1, 2, 7]],
        "calibration_records": [{"id": "test-cal", "checklist": {"schema_version": 3, "version": "v1.3",
            "criteria": {"B3": {"level": "1", "conditions": ["M2"], "evidence": {"M2": [1, 2, 7]}}},
            "template_mask": {"confirmed": [{"start": 9, "end": 15, "source": "manual"}, {"start": 16, "end": 19, "source": "manual"}],
                              "kept": ["manual:21:25", "27:29", "30:31"]}}}],
    }
    before = copy.deepcopy(record)
    new, pending = convert_record(record, 40)
    assert record == before
    assert [r["lineNumber"] for r in new["evidence"]] == [1, 4]
    checklist = new["calibration_records"][0]["checklist"]
    assert checklist["criteria"]["B3"]["evidence"] == {"M2": [1, 4]}
    assert checklist["template_mask"] == {"confirmed": [{"start": 5, "end": 8, "source": "manual"}], "kept": ["manual:11:13", "14:15"]}
    assert new["quality_score"] == before["quality_score"]
    assert new["criterion_scores"] == before["criterion_scores"]
    assert checklist["criteria"]["B3"]["level"] == "1"
    assert {p["line"] for p in pending if "line" in p} == {2}
    assert any(p.get("template_region", {}).get("start") == 16 for p in pending)
    assert any(p.get("kept_template") == "30:31" for p in pending)


def test_legacy_record_with_no_checklist_and_all_even_evidence_keeps_level():
    record = {"quality_score": {"id": "q", "rubricConfigId": "v1.1"},
              "criterion_scores": [{"criterionId": "B3", "score": 1}],
              "evidence": [{"criterionId": "B3", "lineNumber": 2}],
              "calibration_records": [{"id": "c", "checklist": None}]}
    new, pending = convert_record(record, 20)
    assert new["evidence"] == []
    assert new["criterion_scores"] == record["criterion_scores"]
    assert pending[0]["line"] == 2


@pytest.mark.parametrize("lines", [[0], [21], [True], [1.5]])
def test_bad_addresses_fail_closed(lines):
    with pytest.raises(ValueError):
        convert_record({"quality_score": {"id": "q"}, "criterion_scores": [], "calibration_records": [],
                        "evidence": [{"criterionId": "B3", "lineNumber": n} for n in lines]}, 20)


def test_short_inputs_are_neither_flagged_nor_excluded():
    info = inspect_doubled_lf("x\n\nx")
    assert info.group == "unaffected" and not info.selection_excluded


def test_partial_patterns_excluded_only_with_at_least_ten_even_lines():
    assert inspect_doubled_lf("x\n\n" * 8 + "x\ny\n" * 2).selection_excluded
    assert not inspect_doubled_lf("x\n\n" * 10).selection_excluded
