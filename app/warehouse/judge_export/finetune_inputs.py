"""Read and resolve the three frozen evaluation holdouts."""

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, ValidationError

from app.warehouse.judge_export.models import ExportValidationError, ProblemKey
from app.warehouse.judge_export.references_selection import resolve_scope


class HoldoutEntry(BaseModel):
    """One testgen holdout ID in the source namespace."""

    problem_id: Annotated[
        str,
        StringConstraints(strict=True, pattern=r"^(p[0-9]{5}|cf[0-9]+[a-z][a-z0-9]*)$"),
    ]


class Holdout50(BaseModel):
    """The nonempty problems array of evaluation_holdout_50.json."""

    problems: Annotated[list[HoldoutEntry], Field(min_length=1)]


@dataclass
class FinetuneScope:
    """Per-holdout matches and unresolved input IDs."""

    excluded: dict[str, set[str]]
    unmatched: dict[str, list[str]]
    digests: dict[str, str]


def read_eval_50(path: Path) -> tuple[dict[str, str], str]:
    """Return normalized IDs mapped to original IDs, with a SHA-256 digest."""
    data = path.read_bytes()
    try:
        holdout = Holdout50.model_validate_json(data)
    except ValidationError as error:
        location = ".".join(map(str, error.errors()[0]["loc"])) or "file"
        raise ExportValidationError(
            f"{path}: invalid or empty eval-50 at {location}"
        ) from error
    ids: dict[str, str] = {}
    for entry in holdout.problems:
        original = entry.problem_id
        normalized = re.sub(
            r"^cf([0-9]+)([a-z][a-z0-9]*)$",
            lambda match: f"{match[1]}/{match[2].upper()}",
            original,
        )
        if normalized in ids:
            raise ExportValidationError(f"{path}: duplicate problem_id {original!r}")
        ids[normalized] = original
    return ids, hashlib.sha256(data).hexdigest()


def resolve_finetune_scope(
    problems: list[ProblemKey],
    codegen: tuple[list[str], str],
    hint: tuple[list[str], str],
    eval_50: tuple[dict[str, str], str],
) -> FinetuneScope:
    """Resolve source IDs via the references exporter and preserve unmatched IDs."""
    cohort_ids, cohort_digest = eval_50
    eval_scope = resolve_scope(problems, codegen[0], hint[0])
    cohort_scope = resolve_scope(problems, list(cohort_ids), [])
    return FinetuneScope(
        excluded={
            "eval_codegen": set(eval_scope.codegen),
            "eval_hint": set(eval_scope.excluded),
            "eval_50": set(cohort_scope.codegen),
        },
        unmatched={
            "eval_codegen": eval_scope.unmatched_codegen,
            "eval_hint": eval_scope.unmatched_hint,
            "eval_50": sorted(
                cohort_ids[key] for key in cohort_scope.unmatched_codegen
            ),
        },
        digests={
            "eval_codegen": codegen[1],
            "eval_hint": hint[1],
            "eval_50": cohort_digest,
        },
    )
