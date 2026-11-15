"""Generate structured content exclusively from the verbatim Markdown tables."""
import hashlib
import json
import re
from pathlib import Path

from app.scoring.rubric_schema import RubricV13

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/barem/barem_v1.3.md"
OUTPUT = Path(__file__).with_name("scoring_rubric_v1.3.json")


def table(section):
    rows = [list(map(str.strip, line.strip().strip("|").split("|"))) for line in section.splitlines() if line.startswith("|")]
    return [row for row in rows[2:] if not all(re.fullmatch(r"[-:]+", cell) for cell in row)]


def section(text, heading):
    found = re.search(r"^### " + re.escape(heading) + r"[^\n]*\n(.*?)(?=^### |\Z)", text, re.M | re.S)
    if found is None:
        raise ValueError(f"Missing source heading: {heading}")
    return found[1]


def presentation_levels(text):
    levels = []
    parts = re.split(r"^\*\*(N/A[^\n]*|Mức [1-4][^\n]*)\*\*\s*$", text, flags=re.M)
    for heading, body in zip(parts[1::2], parts[2::2], strict=True):
        level = {"id": "N/A" if heading.startswith("N/A") else heading[4], "when": [], "not_when": [], "when_preamble": "", "not_when_preamble": "", "evidence": "", "evidence_required": False}
        current = None
        for line in body.splitlines():
            if line.startswith("  - ") and current:
                level[current].append(line[4:])
            elif line.startswith("- **"):
                label, tail = re.match(r"- \*\*(.+?)\*\*(.*)", line).groups()
                if label.startswith("Chấm khi"):
                    current = "when"
                    level["when_preamble"] = "**" + label + "**" + tail
                elif label.startswith(("Không", "Lưu ý")):
                    current = "not_when"
                    level["not_when_preamble"] = "**" + label + "**"
                    if tail.strip():
                        level[current].append(tail.strip())
                elif label.startswith("Bằng chứng"):
                    current = None
                    level["evidence"] = "**" + label + "**" + tail
                    level["evidence_required"] = "bắt buộc" in line.lower()
        levels.append(level)
    return levels


def compile_source(path=SOURCE):
    path = Path(path)
    version = "v1.4" if path.name == "barem_v1.4.md" else "v1.3"
    content = path.read_text(encoding="utf-8")
    intro = content.split("## B1.", 1)[0]
    data = {
        "version": version, "rubricConfigId": version,
        "source_path": f"docs/barem/barem_{version}.md",
        "source_sha256": hashlib.sha256(content.encode()).hexdigest(),
        "introduction": [block for block in re.split(r"\n\s*\n", intro) if block and not block.startswith(("#", "---"))],
        "parameters": {},
        "criteria": {}, "language_conventions": [], "decisions": [],
        "problem_symbols_source": "seeds/problem_symbols_v1.3.json",
    }
    question_types = {
        "B1": [["number"], ["single_choice", "items_with_lines"], ["boolean"], ["boolean"], ["number", "boolean"], ["boolean"]],
        "B2": [["labeled_names"], ["labeled_names"], ["boolean", "items_with_lines"]],
    }
    for identifier in ("B1", "B2", "B3"):
        match = re.search(r"^## " + identifier + r"\. ([^\n]+)\n(.*?)(?=^## |\Z)", content, re.M | re.S)
        title, body = match.groups()
        scope = section(body, "Phạm vi")
        definitions = []
        for i, row in enumerate(table(section(body, "Định nghĩa")), 1):
            definitions.append({"id": f"{identifier}.D{i}", "term": row[0], "meaning": row[1], "counts": row[1] if len(row) == 3 else "", "does_not_count": row[2] if len(row) == 3 else ""})
        questions, items = [], []
        qsection = section(body, "Câu hỏi")
        if identifier == "B3":
            heading = re.search(r"^### Câu hỏi(?: kiểm tra)? — (.+)$", body, re.M)[1]
            questions = [{"id": "Q1", "text": heading, "answer": heading, "answer_types": ["items_with_lines"]}]
            groups = {"Hệ thống": "systemic", "Cục bộ": "local", "Chỉ ngăn mức 4": "blocks_level_4"}
            for text, group in table(qsection):
                mid, item_text = text.split(". ", 1)
                items.append({"id": mid, "text": item_text, "group": groups[group], "group_text": group})
            for row in table(section(body, "Quy ước kiểu chữ theo ngôn ngữ")):
                data["language_conventions"].append(dict(zip(("language", "variables_functions", "classes", "constants", "notes"), row, strict=True)))
        else:
            for i, row in enumerate(table(qsection)):
                questions.append({"id": row[0], "text": row[1], "answer": row[2], "answer_types": question_types[identifier][i]})
        # Anchors follow the level table without a separate ### heading.
        level_section = section(body, "Mức")
        level_part, anchor_part = level_section.split("**Ví dụ neo", 1)
        levels = presentation_levels(level_part)
        anchors = [{"id": f"{identifier}.A{i}", "example": row[0], "submissions": row[1], "meaning": row[2]} for i, row in enumerate(table(anchor_part), 1)]
        preamble = re.split(r"^\*\*(?:Mức|N/A)", level_part, maxsplit=1, flags=re.M)[0].strip()
        groups = re.split(r"^\*\*(?:Chấm ở B\d:|Không chấm ở B\d:|Lưu ý:)\*\*\s*$", scope, flags=re.M)
        scope_rows = [[line[2:] for line in group.splitlines() if line.startswith("- ")] for group in groups[1:]]
        if len(scope_rows) != 3:
            raise ValueError("Expected scored, not-scored and notes scope groups")
        data["criteria"][identifier] = {
            "id": identifier, "title": title, "scope": {"scored": scope_rows[0], "not_scored": scope_rows[1]},
            "rules": scope_rows[2],
            "definitions": definitions, "questions": questions, "levels": levels, "anchors": anchors, "items": items,
            "level_preamble": preamble,
        }
    data["criteria"]["B4"] = {"id": "B4", "title": "B4", "scope": {"scored": [], "not_scored": [next(line for line in content.splitlines() if line.startswith('- B4 ='))]}, "rules": [], "definitions": [], "questions": [], "levels": [], "anchors": [], "unavailable_reason": "NO_TEST_DATA"}
    decision_section = content.split("## Các điểm đã chốt", 1)[1]
    if version == "v1.4":
        decision_section = decision_section.split("## Thay đổi so với v1.3")[0]
    data["decisions"] = [dict(zip(("id", "topic", "chosen", "rejected"), row, strict=True)) for part in re.split(r"^## ", decision_section, flags=re.M) for row in table(part)]
    decisions = {row["id"]: row["chosen"] for row in data["decisions"]}
    data["parameters"] = {
        "na_max_code_lines": int(re.search(r"≤ (\d+) dòng code", decisions["D1"])[1]),
        "code_line_exclusions": ["blank", "braces_only", "include_import_using_package", "comments_only", "competition_template"],
        "b2_level1_ratio": 1 / int(re.search(r"N/(\d+)", decisions["D2"])[1]),
        "b2_level1_operator": re.search(r"K ([><]) N/", decisions["D2"])[1],
        "b2_level2_min_uninformative_names": int(re.search(r"(\d+) ≤ K", decisions["D2"])[1]),
        "dead_code_level2_max_sites": int(re.search(r"(\d+) chỗ", decisions["D3"])[1]),
        "level_count": int(re.search(r"\d+", decisions["D5"])[0]),
        "template_excluded_from": ["B1", "B2", "B3"] if version == "v1.4" else ["B1_code_lines", "B3_dead_code"],
        "misleading_name_level": int(re.search(r"mức (\d+)", decisions["D7"])[1]),
        "hard_expression_criterion": re.search(r"B\d", decisions["D8"])[0],
        "hard_expression_level": int(re.search(r"mức (\d+)", decisions["D8"])[1]),
    }
    return RubricV13.model_validate(data)


def generate(version='v1.3'):
    value = compile_source(ROOT / f'docs/barem/barem_{version}.md')
    output = Path(__file__).with_name(f'scoring_rubric_{version}.json')
    output.write_text(json.dumps(value.model_dump(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--version', choices=('v1.3', 'v1.4'), default='v1.3')
    generate(parser.parse_args().version)
