"""Build advisory view data; the web layer never queries notation tables."""
import json
from dataclasses import dataclass

from app.models.types import SourcePlatform
from app.scoring.checklist import SUPPORT
from app.scoring.code_aids import analyze_code
from app.scoring.repository import ScoringRepository
from app.scoring.rubric import CURRENT_RUBRIC


@dataclass(frozen=True)
class ChecklistView:
    rubric: dict
    support: dict
    aids: dict
    answers: dict
    notation: dict | None


def checklist_view(session, submission, problem, version, values):
    if version != "v1.3":
        return None
    try:
        saved = json.loads(values.get("checklist", "{}"))
        answers = saved.get("answers", saved) if isinstance(saved, dict) else {}
    except (ValueError, TypeError):
        answers = {}
    reference = ScoringRepository(session).verified_symbols(problem.id) if problem.sourcePlatform == SourcePlatform.CODENET else None
    notation = None if reference is None else {"symbols": reference.symbols, "source_reference": reference.source_reference, "verified_by": reference.verified_by, "verified_at": reference.verified_at}
    return ChecklistView(CURRENT_RUBRIC, SUPPORT, analyze_code(submission.code, submission.originalLanguage), answers, notation)
