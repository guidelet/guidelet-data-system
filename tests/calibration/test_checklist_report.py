import json
from copy import deepcopy

import pytest

from pipelines.calibration.checklist_report import extended_descriptives
from pipelines.calibration.inputs import InputError
from pipelines.calibration.question_metric import ExactQuestionAgreement


def answers():
    return {"version": "v1.3", "answers": {
        "B1": {"code_lines": 20, "repeat_count": 0, "mergeable": False, "mixed": False, "units": 1, "reused": False, "inconsistent": False, "blank_changes": False},
        "B2": {"names": [], "hard_expression": False},
        "B3": {"dead_sites": 0, "consistent": False, "comments_appropriate": False, "items": {f"M{i}": {"present": False, "lines": ""} for i in range(1, 12)}}}}


def sample(n):
    a = {str(i): {"source": "CODENET" if i < n else "CODEFORCES", "B1_level": str(i%4+1), "B2_level": str(i%4+1), "B3_level": str(i%4+1), "checklist": json.dumps(answers())} for i in range(n+3)}
    return a, deepcopy(a), list(a)


def test_source_strata_suppress_kappa_below_twenty_and_keep_metric():
    a, b, ids = sample(20)
    result = extended_descriptives(a, b, ids)
    code, cf = result["source_descriptives"]
    assert code["n_submissions"] == 20 and cf["n_submissions"] == 3
    assert code["criteria"]["B1"]["linear_kappa"] == 1
    assert cf["criteria"]["B1"]["linear_kappa"] is None
    assert "n < 20" in cf["criteria"]["B1"]["kappa_reason"]


def test_question_agreement_missing_data_and_name_order():
    a, b, ids = sample(2)
    different = answers()
    different["answers"]["B1"]["mixed"] = True
    b["0"]["checklist"] = json.dumps(different)
    b["1"]["checklist"] = ""
    results = {r["question"]: r for r in extended_descriptives(a, b, ids)["question_agreement"]}
    assert results["B1.Q4"] == {"question": "B1.Q4", "n": 4, "missing_pairs": 1, "same": 3, "agreement_pct": 75}
    assert results["B3.M1"]["agreement_pct"] == 100
    assert ExactQuestionAgreement().compute([]) is None
    assert ExactQuestionAgreement().compute([(1, 1), (1, 2)]) == .5


def test_source_mismatch_and_malformed_checklist_fail_explicitly():
    a, b, ids = sample(2)
    b["0"]["source"] = "CODEFORCES"
    with pytest.raises(InputError, match="source"):
        extended_descriptives(a, b, ids)
    b["0"]["source"] = "CODENET"
    b["0"]["checklist"] = "{bad"
    with pytest.raises(InputError, match="checklist JSON"):
        extended_descriptives(a, b, ids)


def test_legacy_inputs_do_not_change_old_report_contract():
    a, b, ids = sample(2)
    for row in list(a.values())+list(b.values()):
        row.pop("source")
        row.pop("checklist")
    assert extended_descriptives(a, b, ids) == {}
