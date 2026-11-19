"""Versioned rubric resources and a compatibility view for the existing screen."""

import json
import re
from pathlib import Path

from app.scoring.rubric_schema import RubricV13

RUBRIC = json.loads(
    Path(__file__).with_name("scoring_rubric.json").read_text(encoding="utf-8")
)

CURRENT_RUBRIC = RubricV13.model_validate_json(
    Path(__file__).with_name("scoring_rubric_v1.3.json").read_text(encoding="utf-8")
).model_dump()


LATEST_RUBRIC = RubricV13.model_validate_json(
    Path(__file__).with_name("scoring_rubric_v1.4.json").read_text(encoding="utf-8")
).model_dump()


def load_rubric(version):
    """No fallback: a historical id must never silently receive current content."""
    if version == "v1.5":
        from app.scoring.rubric_v15 import load_v15

        return load_v15()
    if version == "v1.4":
        return LATEST_RUBRIC
    if version == "v1.3":
        return CURRENT_RUBRIC
    filenames = {"v1.1": "scoring_rubric_v1.1.json", "v1.2": "scoring_rubric.json"}
    if version not in filenames:
        raise ValueError(f"Unknown rubric version: {version}")
    return json.loads(Path(__file__).with_name(filenames[version]).read_text(encoding="utf-8"))


def rubric_view(version):
    """Adapt v1.3 data to existing radio controls; checklist UI belongs to PR 4."""
    data = load_rubric(version)
    if version not in ("v1.3", "v1.4"):
        return data
    criteria = {}
    for key in ("B1", "B2", "B3"):
        item = data["criteria"][key]
        levels = {row["id"]: row for row in item["levels"]}
        notes = [*item["rules"]]
        if item["level_preamble"]:
            notes.append(item["level_preamble"])
        notes.extend(f"{d['term']}: {d['meaning']}" + (f"; {d['does_not_count']}" if d['does_not_count'] else "") for d in item["definitions"])
        notes.extend(f"{q['id']}. {q['text']} — {q['answer']}" for q in item["questions"])
        notes.extend(f"{m['id']}. {m['text']} — {m['group_text']}" for m in item["items"])
        notes.extend(f"{a['example']} — {a['submissions']} — {a['meaning']}" for a in item["anchors"])
        if key == "B3":
            notes.extend(" · ".join(c.values()) for c in data["language_conventions"])
        criteria[key] = {
            "title": f"{key} {item['title']}",
            "scope": " · ".join(item["scope"]["scored"] + item["scope"]["not_scored"]),
            "scope_data": item["scope"], "rules": item["rules"],
            "level_details": levels,
            "level_intro": re.sub(r"\s*\(Q[1-6]\)", "", item["level_preamble"]),
            "notes": notes,
            "levels": {level: " ".join([levels[level]["when_preamble"], *levels[level]["when"]]) for level in ("1", "2", "3", "4")},
            "level_notes": {level: " ".join([levels[level]["not_when_preamble"], *levels[level]["not_when"]]) for level in ("1", "2", "3", "4")},
            "na": " ".join(levels["N/A"]["when"]) if key == "B1" else next(rule for rule in item["rules"] if "N/A" in rule),
        }
    return {"version": version, "rubricConfigId": version, "legend": next(p for p in data["introduction"] if "4 mức:" in p), "global_rules": [], "criteria": criteria}
