"""Additive source descriptions and per-question agreement; kappa is unchanged."""
import json

from pipelines.calibration.condition_report import (
    condition_agreement,
    condition_payload,
)
from pipelines.calibration.inputs import InputError
from pipelines.calibration.metrics import (
    confusion_matrix,
    describe,
    paired_levels,
    weighted_kappa,
)
from pipelines.calibration.question_metric import ExactQuestionAgreement
from pipelines.calibration.schemas import CRITERIA


def question_answers(row):
    raw = row.get("checklist", "")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
        if payload is None:
            return {}
        if payload.get("schema_version") == 3:
            condition_payload(row)
            return {}
        if payload["version"] != "v1.3":
            raise ValueError("unknown checklist version")
        a, b, c = (payload["answers"][key] for key in CRITERIA)
        if payload.get("schema_version") == 2:
            result = {
                "B1.Q1": a["code_lines"], "B1.Q2": a["repeat_count"],
                "B1.Q4": a["mixed"], "B1.inconsistent": a["inconsistent"],
                "B2.Q1": sorted((name["name"], name["line"]) for name in b["names"]),
                "B2.Q2": sorted((name["name"], name["line"], name["label"], name["domain"]) for name in b["names"]),
                "B2.Q3": b["hard_expression"],
                # Schema 1 Q1 included three removed controls: do not compare it to schema 2.
                "B3.Q1.compact": sorted((key, item["present"]) for key, item in c["items"].items()),
            }
            if "mergeable" in a:
                result["B1.Q3"] = a["mergeable"]
            if "units" in a:
                result["B1.Q5"] = [a["units"], a["reused"], a["inconsistent"]]
            result.update({f"B3.{key}": item["present"] for key, item in c["items"].items()})
            return result
        result = {
            "B1.Q1": a["code_lines"], "B1.Q2": a["repeat_count"], "B1.Q3": a["mergeable"],
            "B1.Q4": a["mixed"], "B1.Q5": [a["units"], a["reused"], a["inconsistent"]], "B1.Q6": a["blank_changes"],
            "B2.Q1": sorted((name["name"], name["line"]) for name in b["names"]),
            "B2.Q2": sorted((name["name"], name["line"], name["label"], name["domain"]) for name in b["names"]),
            "B2.Q3": b["hard_expression"],
            "B3.Q1": [sorted((key, item["present"]) for key, item in c["items"].items()), c["dead_sites"], c["consistent"], c["comments_appropriate"]],
        }
        result.update({f"B3.{key}": item["present"] for key, item in c["items"].items()})
        return result
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise InputError("checklist JSON không hợp lệ trong CSV") from exc


def extended_descriptives(a, b, ids):
    sources = []
    present = any(a[sid].get("source") or b[sid].get("source") for sid in ids)
    if present:
        for sid in ids:
            if a[sid].get("source") != b[sid].get("source") or not a[sid].get("source"):
                raise InputError(f"Bài {sid}: source phải có và khớp ở cả hai người")
        for source in ("CODENET", "CODEFORCES"):
            subset = [sid for sid in ids if a[sid]["source"] == source]
            criteria = {}
            for criterion in CRITERIA:
                pairs = paired_levels(a, b, subset, criterion)
                result = describe(pairs)
                kappa = weighted_kappa(confusion_matrix(pairs)) if len(pairs) >= 20 else None
                result.update(linear_kappa=kappa, kappa_reason="n < 20: không báo kappa" if len(pairs) < 20 else "Kỳ vọng bất đồng bằng 0" if kappa is None else None)
                criteria[criterion] = result
            sources.append({"source": source, "n_submissions": len(subset), "criteria": criteria})
    answers = {sid: (question_answers(a[sid]), question_answers(b[sid])) for sid in ids}
    keys = sorted({key for pair in answers.values() for row in pair for key in row})
    questions = []
    for key in keys:
        pairs = [(x[key], y[key]) for x, y in answers.values() if key in x and key in y]
        same = sum(x == y for x, y in pairs)
        agreement = ExactQuestionAgreement().compute(pairs)
        questions.append({"question": key, "n": len(pairs), "missing_pairs": len(ids)-len(pairs), "same": same, "agreement_pct": 100*agreement if agreement is not None else None})
    other = {source: sum(a[sid].get("source") == source for sid in ids) for source in sorted({a[sid].get("source", "") for sid in ids} - {"CODENET", "CODEFORCES", ""})}
    return {**condition_agreement(a, b, ids), **({"source_descriptives": sources, "other_source_counts": other} if present else {}), **({"question_agreement": questions} if keys else {})}
