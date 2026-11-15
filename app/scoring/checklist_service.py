"""Build advisory view data; the web layer never queries notation tables."""
import json
from dataclasses import asdict, dataclass

from app.models.types import SourcePlatform
from app.scoring.checklist import SUPPORT
from app.scoring.code_aids import analyze_code
from app.scoring.compact import CONFIG
from app.scoring.conditions_view import advisory_names, advisory_numbers
from app.scoring.indentation import analyze_indentation, indentation_summary
from app.scoring.repository import ScoringRepository
from app.scoring.rubric import load_rubric
from app.scoring.template_explanations import explain_template
from app.scoring.template_regions import mask_lines, normalize_mask, template_candidates


@dataclass(frozen=True)
class ChecklistView:
    rubric: dict
    support: dict
    aids: dict
    answers: dict
    notation: dict | None
    compact: bool = False
    criteria: dict | None = None


def checklist_view(session, submission, problem, version, values, compact=False):
    if version not in ("v1.3", "v1.4"):
        return None
    try:
        saved = json.loads(values.get("checklist", "{}"))
        answers = saved.get("answers", saved) if isinstance(saved, dict) else {}
    except (ValueError, TypeError):
        saved = {}
        answers = {}
    reference = ScoringRepository(session).verified_symbols(problem.id) if problem.sourcePlatform == SourcePlatform.CODENET else None
    notation = None if reference is None else {"symbols": reference.symbols, "source_reference": reference.source_reference, "verified_by": reference.verified_by, "verified_at": reference.verified_at}
    support = SUPPORT
    if compact:
        support = {**SUPPORT, "groups": CONFIG["groups"], "fields": {key: [{**field, "question": "Q4"} if key == "B1" and field["key"] == "inconsistent" else field for field in rows if field["key"] != "blank_changes"] if key != "B3" else [] for key, rows in SUPPORT["fields"].items()}}
    criteria = saved.get("criteria", {}) if isinstance(saved, dict) else {}
    if compact:
        criteria = {key: dict(criteria.get(key, {})) for key in ("B1", "B2", "B3")}
        for key, row in criteria.items():
            if values.get(f"{key}_selection_mode") in ("manual", "suggested"):
                row["selection_mode"] = values[f"{key}_selection_mode"]
            try:
                if f"{key}_evidence_overrides" in values:
                    row["evidence_overrides"] = json.loads(values[f"{key}_evidence_overrides"])
            except (ValueError, TypeError):
                pass
    try:
        mask = normalize_mask(saved.get('template_mask') if isinstance(saved, dict) else None, len(submission.code.splitlines())) if version == 'v1.4' else None
    except ValueError:
        # Invalid POSTs still render the rejection page, never a server error.
        mask = normalize_mask(None, len(submission.code.splitlines()))
    confirmed = mask_lines(mask) if mask is not None else None
    aids = analyze_code(submission.code, submission.originalLanguage, confirmed)
    aids["short_names"] = advisory_names(submission.code, aids["language"], aids["declarations"], notation)
    aids["numbers"] = advisory_numbers(submission.code, aids["language"], confirmed)
    if mask is not None:
        aids['template_mask'] = mask
        aids['template_candidates'] = template_candidates(submission.code, submission.originalLanguage)
        for candidate in aids['template_candidates']:
            candidate['explanation'] = explain_template(submission.code, submission.originalLanguage, candidate['start'], candidate['end'])
        aids['indentation'] = indentation_summary(submission.code, submission.originalLanguage, confirmed)
        aids['indentation_findings'] = [asdict(finding) for finding in analyze_indentation(submission.code, submission.originalLanguage) if finding.line not in confirmed]
    return ChecklistView(load_rubric(version), support, aids, answers, notation, compact, criteria)
