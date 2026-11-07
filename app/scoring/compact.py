"""Compact checklist schema 2; legacy checklist and B1/B2 Strategies stay unchanged."""
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from app.scoring.checklist import (
    SUPPORT,
    SUPPORT_SHA256,
    B1Suggester,
    B2Suggester,
    LevelSuggester,
    parameters,
)
from app.scoring.rubric import CURRENT_RUBRIC

_CONFIG_BYTES = Path(__file__).with_name("scoring_compact_v1.3.json").read_bytes()
CONFIG = json.loads(_CONFIG_BYTES)
GROUPS = tuple((row["id"], row["label"], tuple(row["items"])) for row in CONFIG["groups"])
SCHEMA_VERSION = 2


class B3Suggester(LevelSuggester):
    criterion = "B3"

    def suggest(self, a):
        groups = {row["group"] for row in self.rubric["criteria"]["B3"]["items"] if a["items"][row["id"]]["present"]}
        return self.result(1 if "systemic" in groups else 2 if "local" in groups else 3 if groups else 4)


SUGGESTERS = {"B1": B1Suggester, "B2": B2Suggester, "B3": B3Suggester}


def uses_compact(current):
    return current is None or isinstance(current[0].checklist, dict) and current[0].checklist.get("schema_version") == SCHEMA_VERSION


def b1_active_fields(a):
    active = {"code_lines", "repeat_count", "mixed", "inconsistent"}
    repeat = a.get("repeat_count")
    if type(repeat) is int and repeat > 0:
        active |= {"repeat_lines", "mergeable"}
        if a.get("mergeable") is False:
            active.add("merge_reason")
    na = type(a.get("code_lines")) is int and a["code_lines"] <= parameters()["na_max_code_lines"] and repeat == 0
    error = a.get("mixed") is True or a.get("inconsistent") is True or type(repeat) is int and repeat > 0
    ready = type(a.get("code_lines")) is int and type(repeat) is int and type(a.get("mixed")) is bool and type(a.get("inconsistent")) is bool
    if ready and not na and not error:
        active |= {"units", "reused"}
    return active


def decode(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError) as exc:
            raise ValueError("Checklist JSON không hợp lệ.") from exc
    if not isinstance(value, dict):
        raise ValueError("Cần câu trả lời checklist.")
    answers = value.get("answers", value)
    if not isinstance(answers, dict) or set(answers) != set(SUGGESTERS):
        raise ValueError("Cần checklist B1, B2, B3.")
    return answers


def validate_criterion(key, a, line_count, parse_lines):
    if not isinstance(a, dict):
        raise ValueError(f"{key}: câu trả lời không hợp lệ.")
    if key == "B3":
        if set(a) - {"items", "reviewed_groups"}:
            raise ValueError("B3: chỉ nhận các mục và nhóm đã xét.")
        reviewed = a.get("reviewed_groups")
        if not isinstance(reviewed, list) or any(not isinstance(g, str) for g in reviewed) or len(reviewed) != len(GROUPS) or set(reviewed) != {g[0] for g in GROUPS}:
            raise ValueError("B3: cần xác nhận Đã xét nhóm này ở đủ 6 nhóm.")
        items = a.get("items", {})
        allowed = {r["id"] for r in CURRENT_RUBRIC["criteria"]["B3"]["items"]}
        if not isinstance(items, dict) or set(items) - allowed:
            raise ValueError("B3: mục không hợp lệ.")
        normalized = {}
        for mid in sorted(allowed):
            item = items.get(mid, {"present": False, "lines": ""})
            if not isinstance(item, dict) or set(item) - {"present", "lines"} or type(item.get("present")) is not bool:
                raise ValueError("B3: ô tick không hợp lệ.")
            if item["present"]:
                if not isinstance(item.get("lines"), str) or not parse_lines(item["lines"], line_count):
                    raise ValueError(f"B3 {mid}: cần dòng khi tick.")
                normalized[mid] = {"present": True, "lines": item["lines"]}
            else:
                normalized[mid] = {"present": False, "lines": ""}
        return {"items": normalized, "reviewed_groups": sorted(reviewed)}
    fields = {row["key"]: row for row in SUPPORT["fields"][key] if row["key"] != "blank_changes"}
    allowed = set(fields) | ({"names"} if key == "B2" else set())
    if set(a) - allowed:
        raise ValueError(f"{key}: trường không hợp lệ.")
    active = b1_active_fields(a) if key == "B1" else set(fields) - ({"expression_lines"} if a.get("hard_expression") is not True else set())
    result = {}
    for name in active:
        value = a.get(name)
        kind = fields[name]["type"]
        valid = (type(value) is bool if kind == "boolean" else
                 type(value) is int and value >= 0 and (name != "code_lines" or value <= line_count) if kind == "number" else isinstance(value, str))
        if not valid:
            raise ValueError(f"{key}: cần trả lời {fields[name]['label']}.")
        result[name] = value
    if key == "B1":
        if result["repeat_count"]:
            if result["repeat_count"] < parameters()["repeat_level2_count"]:
                raise ValueError("B1: đoạn lặp cần ít nhất hai bản.")
            if not parse_lines(result["repeat_lines"], line_count):
                raise ValueError("B1: cần dòng của các bản lặp.")
            if not result["mergeable"] and not result["merge_reason"].strip():
                raise ValueError("B1: cần lý do khó gộp.")
        return result
    if not result["names_reviewed"]:
        raise ValueError("B2: cần xác nhận danh sách tên.")
    names = a.get("names")
    if not isinstance(names, list):
        raise ValueError("B2: cần danh sách tên.")
    seen = set()
    for name in names:
        if not isinstance(name, dict) or not isinstance(name.get("name"), str) or not name["name"].strip() or type(name.get("line")) is not int or not 1 <= name["line"] <= line_count or name.get("label") not in SUPPORT["name_labels"] or type(name.get("domain")) is not bool:
            raise ValueError("B2: mỗi tên cần tên, dòng, nhãn và ý nghĩa nghiệp vụ.")
        identity = (name["name"], name["line"])
        if identity in seen:
            raise ValueError("B2: trùng tên tại cùng dòng.")
        seen.add(identity)
        if (name["label"] == "problem" or name["label"] == "uninformative" and len(name["name"]) <= parameters()["short_name_length"]) and not result["statement_reviewed"]:
            raise ValueError("B2: cần đối chiếu đề trước khi đánh giá tên ngắn.")
        if name["domain"] and name["label"] != "clear":
            raise ValueError("B2: tên nghiệp vụ cần rõ vai trò.")
    result["names"] = json.loads(json.dumps(names))
    if result["hard_expression"] and not parse_lines(result["expression_lines"], line_count):
        raise ValueError("B2: cần dòng biểu thức khó đọc.")
    return result


def parse_lines(value, line_count):
    # Shared grammar without importing the scoring service back into this core.
    import re
    result = set()
    if not isinstance(value, str):
        raise ValueError("Bằng chứng phải là số dòng.")
    if not value.strip():
        return result
    for part in value.split(","):
        match = re.fullmatch(r"\s*(\d+)(?:\.\.(\d+))?\s*", part)
        if not match or not 1 <= int(match[1]) <= int(match[2] or match[1]) <= line_count:
            raise ValueError("Số dòng bằng chứng không hợp lệ.")
        result.update(range(int(match[1]), int(match[2] or match[1])+1))
    return result


def evidence_lines(key, a, line_count, parser=parse_lines):
    values = [a.get("repeat_lines", "")] if key == "B1" else [a.get("expression_lines", "")] if key == "B2" else [item["lines"] for item in a["items"].values() if item["present"]]
    return set().union(*(set(parser(value, line_count)) for value in values))


def preview(value, code):
    raw = decode(value)
    results = {}
    for key, strategy in SUGGESTERS.items():
        try:
            a = validate_criterion(key, raw[key], len(code.splitlines()), parse_lines)
            results[key] = {"suggestion": strategy().suggest(a), "evidence": sorted(evidence_lines(key, a, len(code.splitlines())))}
        except ValueError as exc:
            results[key] = {"error": str(exc)}
    return results


@dataclass(frozen=True)
class PreparedScore:
    form: dict
    checklist: dict


def prepare_score(form, code, parser=parse_lines):
    raw = decode(form.get("checklist"))
    count = len(code.splitlines())
    answers = {key: validate_criterion(key, raw[key], count, parser) for key in SUGGESTERS}
    prepared = dict(form)
    criteria = {}
    for key, strategy in SUGGESTERS.items():
        suggestion = strategy().suggest(answers[key])
        selected = form.get(f"{key}_level")
        mode = form.get(f"{key}_selection_mode") or ("manual" if f"{key}_level" in form else "suggested")
        if mode not in ("manual", "suggested"):
            raise ValueError("Chế độ chọn mức không hợp lệ.")
        if mode == "suggested":
            selected = "NOT_APPLICABLE_BY_RUBRIC" if suggestion.level == "N/A" else suggestion.level
        prepared[f"{key}_level"] = selected
        canonical = "N/A" if selected == "NOT_APPLICABLE_BY_RUBRIC" else str(selected)
        reason = form.get(f"{key}_override_reason", "")
        if not isinstance(reason, str) or canonical != suggestion.level and not reason.strip():
            raise ValueError(f"{key}: chọn khác mức gợi ý phải nhập lý do.")
        auto = evidence_lines(key, answers[key], count, parser)
        delta = {"added": [], "removed": []}
        if form.get(f"{key}_evidence_mode") == "linked":
            try:
                delta = json.loads(form.get(f"{key}_evidence_overrides", '{"added":[],"removed":[]}'))
            except (TypeError, ValueError) as exc:
                raise ValueError("Điều chỉnh bằng chứng không hợp lệ.") from exc
            if not isinstance(delta, dict) or set(delta) != {"added", "removed"} or any(not isinstance(value, list) or any(type(line) is not int or not 1 <= line <= count for line in value) for value in delta.values()):
                raise ValueError("Điều chỉnh bằng chứng không hợp lệ.")
            evidence = (auto | set(delta["added"])) - set(delta["removed"])
        else:
            evidence = set(parser(form[f"{key}_evidence"], count)) if f"{key}_evidence" in form else auto
            delta = {"added": sorted(evidence-auto), "removed": sorted(auto-evidence)}
        prepared[f"{key}_evidence"] = ",".join(map(str, sorted(evidence)))
        prepared[f"{key}_rationale"] = ""
        criteria[key] = {"suggested": suggestion.level, "selected": canonical, "selection_mode": mode,
                         "reasons": suggestion.reasons, "override_reason": reason.strip() if canonical != suggestion.level else "",
                         "evidence_overrides": {k: sorted(set(v)) for k, v in delta.items()}}
    checklist = {"version": "v1.3", "schema_version": SCHEMA_VERSION, "rubric_source_sha256": CURRENT_RUBRIC["source_sha256"],
                 "support_sha256": SUPPORT_SHA256, "compact_sha256": hashlib.sha256(_CONFIG_BYTES).hexdigest(),
                 "parameters": parameters(), "answers": answers, "criteria": criteria}
    return PreparedScore(prepared, checklist)
