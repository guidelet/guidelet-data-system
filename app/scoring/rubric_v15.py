"""The v1.5 step catalog and its ordered scoring rules."""
import hashlib
import json
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "docs/barem/barem_v1.5.md"

# Row positions identify the source text without duplicating it.
DEFECT_ROWS = {"B1": {1, 2, 3, 4, 5}, "B2": {0, 1, 2, 3, 4}, "B3": {0, 1, 2, 3, 4}}
BLOCKERS = {
    "B2": ("1 tên không mang thông tin", "che tên có sẵn", "1 chỗ biểu thức khó đọc"),
    "B3": ("magic number", "lỗi nhỏ lặp lại"),
}
MIN_LINES = {"B2-1", "B2-2", "B2-3", "B2-5", "B3-5", "B3-block-1"}
REPEAT_COUNTS = {"B1-2": (3, None), "B1-4": (2, 2), "B1-5": (2, None)}


def compile_steps(content: str) -> dict:
    catalog = {}
    for criterion in DEFECT_ROWS:
        match = re.search(rf"^## {criterion}\. [^\n]+\n(.*?)(?=^## |\Z)", content, re.M | re.S)
        if match is None:
            raise ValueError(f"Missing criterion {criterion}")
        steps = match[1].split("### Các bước\n", 1)[1].split("\n### ", 1)[0]
        rows = [line.strip("|").split("|") for line in steps.splitlines() if line.startswith("|")][2:]
        expected_count = {"B1": 8, "B2": 7, "B3": 7}[criterion]
        if len(rows) != expected_count:
            raise ValueError(f"Unexpected step count for {criterion}")
        catalog[criterion] = [
            {
                "id": f"{criterion}-{index + 1}",
                "step": step.strip(),
                "text": description.strip(),
                "level": level.strip().strip("*"),
                "evidence_required": index in DEFECT_ROWS[criterion],
            }
            for index, (step, description, level) in enumerate(rows)
        ]
        catalog[criterion].extend(
            {"id": f"{criterion}-block-{index}", "step": "—", "text": label, "level": "3", "evidence_required": True}
            for index, label in enumerate(BLOCKERS.get(criterion, ()), 1)
        )
    return catalog


def repeat_evidence(identifier, ranges, line_count, excluded=frozenset()):
    """Keep copy boundaries, including adjacent copies, for display and audit."""
    minimum, maximum = REPEAT_COUNTS[identifier]
    if not isinstance(ranges, list) or len(ranges) < minimum or (maximum is not None and len(ranges) > maximum):
        raise ValueError(f"{identifier}: số khoảng dòng không đúng số bản.")
    seen = set()
    for pair in ranges:
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(type(n) is not int for n in pair)
            or not 1 <= pair[0] <= pair[1] <= line_count
        ):
            raise ValueError(f"{identifier}: khoảng dòng không hợp lệ.")
        lines = set(range(pair[0], pair[1] + 1))
        if lines & (seen | excluded):
            raise ValueError(f"{identifier}: các bản trùng dòng hoặc nằm trong template.")
        seen.update(lines)
    return sorted(seen)


def validated_level(criterion, selected, catalog, line_count, excluded=frozenset()):
    """Validate all selected defects, including those that only prevent level 4."""
    conditions = {condition["id"]: condition for condition in catalog[criterion]}
    if not isinstance(selected, dict) or selected.keys() - conditions.keys():
        raise ValueError("Điều kiện v1.5 không hợp lệ.")
    if not selected:
        raise ValueError(f"{criterion}: cần ít nhất một lựa chọn.")
    for identifier, lines in selected.items():
        if identifier in REPEAT_COUNTS:
            lines = repeat_evidence(identifier, lines, line_count, excluded)
        if not isinstance(lines, list) or any(type(n) is not int or not 1 <= n <= line_count or n in excluded for n in lines):
            raise ValueError(f"{identifier}: dòng bằng chứng không hợp lệ.")
        if conditions[identifier]["evidence_required"] and not lines:
            raise ValueError(f"{identifier}: cần dòng bằng chứng.")
        if identifier in MIN_LINES and len(set(lines)) < 2:
            raise ValueError(f"{identifier}: cần ít nhất hai dòng khác nhau.")
    if criterion == "B1" and "B1-1" in selected:
        if any(conditions[key]["evidence_required"] for key in selected):
            raise ValueError("B1: N/A không đi cùng lỗi cấu trúc.")
        return "N/A"
    defects = [int(conditions[key]["level"]) for key in selected if conditions[key]["evidence_required"]]
    if defects:
        return str(min(defects))
    return "4" if any(conditions[key]["level"] == "4" for key in selected) else "3"


def load_v15():
    content = SOURCE.read_text(encoding="utf-8")
    return {
        "version": "v1.5",
        "rubricConfigId": "v1.5",
        "source_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "parameters": {"level_count": 4},
        "criteria": compile_steps(content),
    }


def score_version(current, config, default):
    if current:
        return current[1].rubricConfigId
    return config.rubric_id if config else default


def prepare_v15(form, code, mask, language):
    from app.scoring.template_regions import dead_sites, mask_lines

    rubric = load_v15()
    catalog = rubric["criteria"]
    excluded = mask_lines(mask)
    count = len(code.splitlines())
    prepared = dict(form)
    try:
        payload = json.loads(form.get("checklist", ""))
        if payload["schema_version"] != 5 or not isinstance(payload["criteria"], dict) or set(payload["criteria"]) != set(catalog):
            raise ValueError
        entries = payload["criteria"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError("Checklist v1.5 không hợp lệ.") from exc
    selected_by_criterion = {}
    reason = ""
    for criterion in catalog:
        entry = entries[criterion]
        if not isinstance(entry, dict):
            raise ValueError("Điều kiện v1.5 không hợp lệ.")
        selected = entry.get("selected")
        level = validated_level(criterion, selected, catalog, count, excluded)
        evidence = set()
        for identifier, lines in selected.items():
            if identifier in REPEAT_COUNTS:
                lines = repeat_evidence(identifier, lines, count, excluded)
            evidence.update(lines)
        if criterion == "B3" and "B3-2" in selected and len(dead_sites(code, language, selected["B3-2"])) < 2:
            raise ValueError("B3: bằng chứng code chết phải có ít nhất hai chỗ.")
        if "B1-5" in selected:
            reason = payload.get("repeat_reason", "")
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("B1: cần ghi lý do đoạn lặp không gộp được.")
        prepared[f"{criterion}_level"] = "NOT_APPLICABLE_BY_RUBRIC" if level == "N/A" else level
        prepared[f"{criterion}_evidence"] = ",".join(map(str, sorted(evidence)))
        selected_by_criterion[criterion] = {"selected": selected, "level": level}
    return prepared, {
        "schema_version": 5,
        "version": "v1.5",
        "rubric_source_sha256": rubric["source_sha256"],
        "criteria": selected_by_criterion,
        "repeat_reason": reason.strip(),
        "template_mask": mask,
    }


def workbench_catalog(render):
    result = {}
    for key, conditions in load_v15()["criteria"].items():
        levels = {}
        for condition in conditions:
            level = condition["level"]
            identifier = condition["id"]
            row = {
                **condition, "html": [render(condition["text"])], "tag": "",
                "clean": not condition["evidence_required"], "repeat": REPEAT_COUNTS.get(identifier),
                "min_lines": 2 if identifier in MIN_LINES else 1,
                "extra": "merge_reason" if identifier == "B1-5" else None,
            }
            levels.setdefault(level, []).append(row)
        result[key] = {"title": {"B1": "Cấu trúc", "B2": "Đặt tên", "B3": "Trình bày"}[key],
                       "scope": {"scored": [], "not_scored": []},
                       "levels": [{"id": level, "conditions": rows} for level, rows in levels.items()]}
    return result
