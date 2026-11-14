"""Validated checklist data; thresholds belong to the rubric, not UI logic."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DataModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Scope(DataModel):
    scored: list[str]
    not_scored: list[str]


class Definition(DataModel):
    id: str
    term: str
    meaning: str
    counts: str = ""
    does_not_count: str = ""


class Question(DataModel):
    id: str
    text: str
    answer: str
    answer_types: list[Literal["number", "boolean", "single_choice", "labeled_names", "items_with_lines"]]


class RubricLevel(DataModel):
    id: str
    when: list[str]
    not_when: list[str]
    when_preamble: str = ""
    not_when_preamble: str = ""
    evidence_required: bool
    evidence: str


class Anchor(DataModel):
    id: str
    example: str
    submissions: str
    meaning: str


class ChecklistItem(DataModel):
    id: str
    text: str
    group: Literal["systemic", "local", "blocks_level_4"]
    group_text: str


class CriterionData(DataModel):
    id: str
    title: str
    scope: Scope
    rules: list[str]
    definitions: list[Definition]
    questions: list[Question]
    levels: list[RubricLevel]
    anchors: list[Anchor]
    items: list[ChecklistItem] = Field(default_factory=list)
    level_preamble: str = ""
    unavailable_reason: Literal["NO_TEST_DATA"] | None = None


class LanguageConvention(DataModel):
    language: str
    variables_functions: str
    classes: str
    constants: str
    notes: str


class Decision(DataModel):
    id: str
    topic: str
    chosen: str
    rejected: str


class Parameters(DataModel):
    na_max_code_lines: int = Field(ge=0)
    code_line_exclusions: list[Literal["blank", "braces_only", "include_import_using_package", "comments_only", "competition_template"]]
    b2_level1_ratio: float = Field(gt=0, lt=1)
    b2_level1_operator: Literal[">"]
    b2_level2_min_uninformative_names: int = Field(ge=1)
    dead_code_level2_max_sites: int = Field(ge=1)
    level_count: int = Field(ge=1)
    template_excluded_from: list[Literal["B1_code_lines", "B3_dead_code", "B1", "B2", "B3"]]
    misleading_name_level: int = Field(ge=1)
    hard_expression_criterion: Literal["B2"]
    hard_expression_level: int = Field(ge=1)


class RubricV13(DataModel):
    version: Literal["v1.3", "v1.4"]
    rubricConfigId: Literal["v1.3", "v1.4"]
    source_path: str
    source_sha256: str
    introduction: list[str]
    parameters: Parameters
    criteria: dict[str, CriterionData]
    language_conventions: list[LanguageConvention]
    decisions: list[Decision]
    problem_symbols_source: str

    @model_validator(mode="after")
    def complete_contract(self):
        if set(self.criteria) != {"B1", "B2", "B3", "B4"}:
            raise ValueError("Exactly B1–B4 are required")
        for key, criterion in self.criteria.items():
            if criterion.id != key:
                raise ValueError("Criterion id must match its key")
            expected = {"1", "2", "3", "4"} | ({"N/A"} if key == "B1" else set())
            if key != "B4" and {level.id for level in criterion.levels} != expected:
                raise ValueError("All four levels (and B1 N/A) are required")
            for collection in (criterion.definitions, criterion.questions, criterion.levels, criterion.anchors, criterion.items):
                if len({row.id for row in collection}) != len(collection):
                    raise ValueError("Duplicate rubric ids")
        if self.criteria["B4"].unavailable_reason != "NO_TEST_DATA":
            raise ValueError("B4 remains NO_TEST_DATA")
        if [item.id for item in self.criteria["B3"].items] != [f"M{i}" for i in range(1, 12)]:
            raise ValueError("B3 requires M1–M11 in order")
        if self.version != self.rubricConfigId:
            raise ValueError("Rubric version must match config id")
        expected_decisions = {"D1", "D2", "D3", "D5", "D6", "D7", "D8"} | ({"D9", "D10"} if self.version == "v1.4" else set())
        if {d.id for d in self.decisions} != expected_decisions:
            raise ValueError("Use exactly the decisions present in Appendix A (no D4)")
        return self
