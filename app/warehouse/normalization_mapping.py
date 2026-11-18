"""Lossless audit planning: only odd source addresses enter the new coordinate frame."""
import copy
import re


def convert_record(record, line_count):
    result = copy.deepcopy(record)
    pending = []
    qid = record["quality_score"]["id"]

    def line(n):
        if type(n) is not int or not 1 <= n <= line_count:
            raise ValueError("Invalid source line in scoring record")
        return (n + 1) // 2 if n % 2 else None

    def evidence(numbers, criterion, condition, location):
        converted = []
        for n in numbers:
            new = line(n)
            if new is None:
                pending.append({"quality_score_id": qid, "criterion": criterion, "condition": condition, "line": n, "location": location})
            else:
                converted.append(new)
        return sorted(set(converted))

    result["evidence"] = []
    for row in record["evidence"]:
        mapped = evidence([row["lineNumber"]], row["criterionId"], None, "evidence_line")
        if mapped:
            result["evidence"].append({**row, "lineNumber": mapped[0]})

    def mask(value, location):
        if set(value) != {"confirmed", "kept"}:
            raise ValueError("Unknown template mask shape")
        out = {"confirmed": [], "kept": []}
        for region in value["confirmed"]:
            a, b = region["start"], region["end"]
            if a > b:
                raise ValueError("Reversed template region")
            na, nb = line(a), line(b)
            if na is None or nb is None:
                pending.append({"quality_score_id": qid, "location": location, "template_region": region})
            else:
                out["confirmed"].append({**region, "start": na, "end": nb})
        for key in value["kept"]:
            match = re.fullmatch(r"(manual:)?(\d+):(\d+)", key)
            if not match:
                raise ValueError("Unknown kept template identifier")
            a, b = int(match[2]), int(match[3])
            if a > b:
                raise ValueError("Reversed kept template region")
            na, nb = line(a), line(b)
            if na is None or nb is None:
                pending.append({"quality_score_id": qid, "location": location, "kept_template": key})
            else:
                out["kept"].append(f"{match[1] or ''}{na}:{nb}")
        return out

    for cal in result["calibration_records"]:
        checklist = cal.get("checklist")
        if checklist is None:
            continue
        if checklist.get("schema_version") not in (3, 4):
            raise ValueError("Unsupported checklist schema; review before converting")
        for criterion, entry in checklist["criteria"].items():
            for condition, numbers in entry["evidence"].items():
                entry["evidence"][condition] = evidence(numbers, criterion, condition, "checklist:" + cal["id"])
        if "template_mask" in checklist:
            checklist["template_mask"] = mask(checklist["template_mask"], "checklist:" + cal["id"])
    return result, pending
