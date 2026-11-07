"""Mandatory human answers and one level Strategy per criterion; never auto-score."""
import hashlib
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import Field

from app.scoring.rubric import CURRENT_RUBRIC
from app.scoring.rubric_schema import DataModel


class SupportParameters(DataModel):
    repeat_min_lines: int = Field(gt=0)
    repeat_level2_count: int = Field(gt=0)
    repeat_level1_count: int = Field(gt=0)
    level4_min_units: int = Field(ge=1)
    misleading_min_count: int = Field(ge=1)
    level4_min_domain_names: int = Field(ge=1)
    short_name_length: int = Field(ge=1)


class QuestionField(DataModel):
    key: str
    question: str
    type: Literal["number", "boolean", "text"]
    label: str


class ChecklistSupport(DataModel):
    version: Literal["v1.3"]
    source: str
    parameters: SupportParameters
    template_helpers: list[str]
    ignored_declarations: dict[str, list[str]]
    exclusion_labels: dict[str, str]
    declaration_kinds: dict[str, str]
    builtins: dict[str, list[str]]
    name_labels: dict[str, str]
    fields: dict[str, list[QuestionField]]


_SUPPORT_BYTES = Path(__file__).with_name("scoring_checklist_v1.3.json").read_bytes()
SUPPORT = ChecklistSupport.model_validate_json(_SUPPORT_BYTES).model_dump()
SUPPORT_SHA256 = hashlib.sha256(_SUPPORT_BYTES).hexdigest()


def parameters():
    return {**SUPPORT["parameters"], **CURRENT_RUBRIC["parameters"]}


@dataclass(frozen=True)
class Suggestion:
    level: str
    reasons: list[str]


class LevelSuggester(ABC):
    criterion: str

    def __init__(self, rubric=CURRENT_RUBRIC, params=None):
        self.rubric = rubric
        self.params = parameters() if params is None else params

    def result(self, level):
        row = next(r for r in self.rubric["criteria"][self.criterion]["levels"] if r["id"] == str(level))
        return Suggestion(str(level), row["when"])

    @abstractmethod
    def suggest(self, answers): ...


class B1Suggester(LevelSuggester):
    criterion = "B1"

    def suggest(self, a):
        p = self.params
        if a["code_lines"] <= p["na_max_code_lines"] and not a["repeat_count"]:
            return self.result("N/A")
        if a["mixed"] or a["repeat_count"] >= p["repeat_level1_count"] and a["mergeable"]:
            return self.result(1)
        if a["repeat_count"] >= p["repeat_level2_count"] or a["inconsistent"]:
            return self.result(2)
        if a["units"] >= p["level4_min_units"] and a["reused"]:
            return self.result(4)
        return self.result(3)


class B2Suggester(LevelSuggester):
    criterion = "B2"

    def suggest(self, a):
        names = a["names"]
        k = sum(n["label"] == "uninformative" for n in names)
        h = sum(n["label"] == "misleading" for n in names)
        if h >= self.params["misleading_min_count"]:
            return self.result(self.params["misleading_name_level"])
        if k > len(names) * self.params["b2_level1_ratio"]:
            return self.result(1)
        if a["hard_expression"]:
            return self.result(self.params["hard_expression_level"])
        if k >= self.params["b2_level2_min_uninformative_names"]:
            return self.result(2)
        if sum(n["domain"] and n["label"] == "clear" for n in names) >= self.params["level4_min_domain_names"]:
            return self.result(4)
        return self.result(3)


class B3Suggester(LevelSuggester):
    criterion = "B3"

    def suggest(self, a):
        groups = {r["group"] for r in self.rubric["criteria"]["B3"]["items"] if a["items"][r["id"]]["present"]}
        if a["dead_sites"] > self.params["dead_code_level2_max_sites"]:
            groups.add("systemic")
        elif a["dead_sites"] > 0:
            groups.add("local")
        if "systemic" in groups:
            return self.result(1)
        if "local" in groups:
            return self.result(2)
        if not groups and a["consistent"] and a["comments_appropriate"]:
            return self.result(4)
        return self.result(3)


SUGGESTERS = {"B1": B1Suggester, "B2": B2Suggester, "B3": B3Suggester}


def preview_checklist(value, code):
    """Business entry point for read-only suggestions; no persistence."""
    answers = validate_answers(value, len(code.splitlines()))
    return {key: strategy().suggest(answers[key]) for key, strategy in SUGGESTERS.items()}


def validate_answers(value, line_count):
    """Reject missing/forged answers; JSON booleans must actually be booleans."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError) as exc:
            raise ValueError("Checklist JSON không hợp lệ.") from exc
    if not isinstance(value, dict):
        raise ValueError("Phải trả lời đầy đủ checklist.")
    answers = value.get("answers", value)
    if not isinstance(answers, dict) or set(answers) != set(SUGGESTERS):
        raise ValueError("Phải trả lời checklist B1, B2, B3.")
    for criterion, fields in SUPPORT["fields"].items():
        a = answers[criterion]
        if not isinstance(a, dict):
            raise ValueError(f"{criterion}: câu trả lời không hợp lệ.")
        expected = {field["key"] for field in fields} | ({"names"} if criterion == "B2" else {"items"} if criterion == "B3" else set())
        if set(a) != expected:
            raise ValueError(f"{criterion}: checklist thiếu/thừa trường trả lời.")
        for field in fields:
            val = a.get(field["key"])
            kind = field["type"]
            valid = (type(val) is bool if kind == "boolean" else
                     type(val) is int and val >= 0 and (field["key"] != "code_lines" or val <= line_count) if kind == "number" else isinstance(val, str))
            if not valid:
                raise ValueError(f"{criterion}: cần trả lời {field['label']}.")
    b1, b2, b3 = (answers[k] for k in SUGGESTERS)
    if b1["repeat_count"] and b1["repeat_count"] < parameters()["repeat_level2_count"]:
        raise ValueError("Đoạn lặp phải có ít nhất hai bản.")
    if b1["repeat_count"] and (not b1["repeat_lines"].strip() or not b1["mergeable"] and not b1["merge_reason"].strip()):
        raise ValueError("Cần dòng từng bản lặp và lý do nếu không gộp được.")
    if not b2["names_reviewed"]:
        raise ValueError("B2: cần rà danh sách tên.")
    names = b2.get("names")
    if not isinstance(names, list):
        raise ValueError("B2: cần danh sách tên có nhãn.")
    identities = set()
    for name in names:
        if not isinstance(name, dict) or not isinstance(name.get("name"), str) or not name["name"].strip() or type(name.get("line")) is not int or not 1 <= name["line"] <= line_count or name.get("label") not in SUPPORT["name_labels"] or type(name.get("domain")) is not bool:
            raise ValueError("B2: mỗi tên cần tên, dòng, nhãn và xác nhận ý nghĩa nghiệp vụ.")
        identity = (name["name"], name["line"])
        if identity in identities:
            raise ValueError("B2: trùng tên khai báo tại cùng dòng.")
        identities.add(identity)
        if (name["label"] == "problem" or name["label"] == "uninformative" and len(name["name"]) <= parameters()["short_name_length"]) and not b2["statement_reviewed"]:
            raise ValueError("B2: mở và đối chiếu đề trước khi đánh giá tên ngắn/lấy từ đề.")
        if name["domain"] and name["label"] != "clear":
            raise ValueError("B2: tên nghiệp vụ phải được đánh giá rõ vai trò.")
    if b2["hard_expression"] and not b2["expression_lines"].strip():
        raise ValueError("B2: cần dòng biểu thức khó đọc.")
    items = b3.get("items")
    expected = {r["id"] for r in CURRENT_RUBRIC["criteria"]["B3"]["items"]}
    if not isinstance(items, dict) or set(items) != expected:
        raise ValueError("B3: trả lời đủ mọi mục.")
    for item in items.values():
        if not isinstance(item, dict) or set(item) != {"present", "lines"} or type(item.get("present")) is not bool or not isinstance(item.get("lines"), str) or item["present"] and not item["lines"].strip():
            raise ValueError("B3: mỗi mục cần Có/Không và dòng khi Có.")
    if items["M2"]["present"] != (b3["dead_sites"] > parameters()["dead_code_level2_max_sites"]) or items["M4"]["present"] != (0 < b3["dead_sites"] <= parameters()["dead_code_level2_max_sites"]):
        raise ValueError("B3: số chỗ code chết không khớp các mục đã chọn.")
    # Return only declared answers, never accept client-provided suggestions.
    return json.loads(json.dumps(answers, ensure_ascii=False))


def build_checklist(form, line_count):
    answers = validate_answers(form.get("checklist"), line_count)
    criteria = {}
    for key, strategy in SUGGESTERS.items():
        suggestion = strategy().suggest(answers[key])
        selected = str(form.get(f"{key}_level"))
        if selected == "NOT_APPLICABLE_BY_RUBRIC":
            selected = "N/A"
        reason = form.get(f"{key}_override_reason", "")
        if not isinstance(reason, str) or selected != suggestion.level and not reason.strip():
            raise ValueError(f"{key}: chọn khác mức gợi ý phải nhập lý do.")
        criteria[key] = {"suggested": suggestion.level, "selected": selected, "reasons": suggestion.reasons, "override_reason": reason.strip()}
    return {"version": "v1.3", "rubric_source_sha256": CURRENT_RUBRIC["source_sha256"],
            "support_sha256": SUPPORT_SHA256,
            "parameters": parameters(), "answers": answers, "criteria": criteria}
