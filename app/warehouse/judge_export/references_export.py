"""Read the frozen selections and publish references-v1 and its manifest."""

import hashlib
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints, ValidationError
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.warehouse.judge_export.models import ExportValidationError, WorkingSubmission
from app.warehouse.judge_export.references_repository import ReferencesRepository
from app.warehouse.judge_export.references_selection import (
    RANKING,
    RankedReference,
    ReferenceScope,
    reference_pipeline,
    resolve_scope,
    retain_reference,
)
from app.warehouse.judge_export.service import resolve_git_sha, validate_output_path


@dataclass(frozen=True)
class ReferencesOptions:
    """Paths and limits for one references-v1 export."""

    out: Path
    eval_codegen: Path
    exclude_problems: Path
    per_problem: int = 5
    batch_size: int = 1000
    git_sha: str | None = None


class SelectionEntry(BaseModel):
    """Problem identity from a frozen snapshot selection entry."""

    id: Annotated[str, StringConstraints(strict=True, pattern=r"^\S+$")]


class EvalSelection(BaseModel):
    """Nonempty list of problem identities from selection.json."""

    selection: Annotated[list[SelectionEntry], Field(min_length=1)]


def read_selection(path: Path) -> tuple[list[str], str]:
    """Validate a snapshot selection, rejecting duplicate IDs, and hash its bytes."""
    data = path.read_bytes()
    try:
        selection = EvalSelection.model_validate_json(data)
    except ValidationError as error:
        location = ".".join(map(str, error.errors()[0]["loc"])) or "file"
        raise ExportValidationError(
            f"{path}: invalid or empty eval selection at {location}"
        ) from error
    ids: set[str] = set()
    for entry in selection.selection:
        if entry.id in ids:
            raise ExportValidationError(f"{path}: duplicate problem_id {entry.id!r}")
        ids.add(entry.id)
    return sorted(ids), hashlib.sha256(data).hexdigest()


def _collect(
    repository: ReferencesRepository, scope: ReferenceScope, options: ReferencesOptions
) -> tuple[dict[str, list[RankedReference]], list[dict[str, object]], int]:
    pipeline = reference_pipeline()
    human_scored_submissions = 0
    ranked: dict[str, list[RankedReference]] = defaultdict(list)
    for batch in repository.reference_batches(
        sorted(scope.output_ids), options.batch_size
    ):
        kept = []
        for record in batch:
            item = WorkingSubmission(record, record.code, "")
            if pipeline.process(item)[0]:
                kept.append(item)
        scores = repository.human_scores([item.record.submission_id for item in kept])
        human_scored_submissions += len(scores)
        for item in kept:
            warehouse_id = item.record.problem_id
            retain_reference(
                ranked[warehouse_id],
                item,
                scope.output_ids[warehouse_id],
                scores.get(item.record.submission_id),
                options.per_problem,
            )
    return (
        ranked,
        [metric.to_dict() for metric in pipeline.metrics],
        human_scored_submissions,
    )


def _coverage(
    scope: ReferenceScope, ranked: dict[str, list[RankedReference]], limit: int
) -> dict[str, object]:
    full = sum(len(rows) == limit for rows in ranked.values())
    return {
        "zero": len(scope.output_ids) - len(ranked),
        "partial": len(ranked) - full,
        "full": full,
        "eval_codegen_zero": sorted(
            eval_id
            for warehouse_id, eval_id in scope.codegen.items()
            if warehouse_id in scope.output_ids and warehouse_id not in ranked
        ),
    }


def _publish(
    out: Path,
    manifest_path: Path,
    scope: ReferenceScope,
    ranked: dict[str, list[RankedReference]],
    manifest: dict[str, object],
) -> int:
    out.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    count = 0
    with TemporaryDirectory(prefix=".references-", dir=out.parent) as directory:
        staged_output = Path(directory) / "references.jsonl"
        staged_manifest = Path(directory) / "manifest.json"
        with staged_output.open("wb") as stream:
            for warehouse_id in sorted(ranked, key=scope.output_ids.__getitem__):
                for entry in ranked[warehouse_id]:
                    line = (json.dumps(entry.row, ensure_ascii=False) + "\n").encode(
                        "utf-8"
                    )
                    stream.write(line)
                    digest.update(line)
                    count += 1
        manifest.update(sha256=digest.hexdigest(), row_count=count, file=out.name)
        staged_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staged_output.replace(out)
        staged_manifest.replace(manifest_path)
    return count


def run_references_export(
    session: Session, options: ReferencesOptions, *, enforce_read_only: bool = True
) -> int:
    """Validate inputs, read Warehouse in a READ ONLY transaction, and publish rows.

    Return the exported row count. Invalid inputs raise ExportValidationError or OSError.
    """
    out = options.out
    manifest_path = out.with_name(out.name + ".manifest.json")
    inputs = (options.eval_codegen, options.exclude_problems)
    for target in (out, manifest_path):
        validate_output_path(target)
        if target.resolve() in {path.resolve() for path in inputs}:
            raise ExportValidationError(
                f"Output cannot overwrite a selection file: {target}"
            )
        if target.is_dir():
            raise ExportValidationError(f"Output must be a file: {target}")
    if options.per_problem < 1 or not 1 <= options.batch_size <= 10000:
        raise ExportValidationError(
            "Limits must be positive and batch size at most 10000"
        )
    codegen, codegen_sha = read_selection(options.eval_codegen)
    hint, hint_sha = read_selection(options.exclude_problems)
    git_sha = resolve_git_sha(options.git_sha)
    with UnitOfWork(session):
        repository = ReferencesRepository(session, enforce_read_only=enforce_read_only)
        repository.read_only()
        scope = resolve_scope(repository.list_problems(), codegen, hint)
        ranked, steps, human_scored_submissions = _collect(repository, scope, options)
    manifest = {
        "schema_version": "references-v1",
        "git_sha": git_sha,
        "exported_at": datetime.now(UTC).isoformat(),
        "parameters": {
            "out": str(out),
            "eval_codegen": str(options.eval_codegen),
            "exclude_problems": str(options.exclude_problems),
            "per_problem": options.per_problem,
            "batch_size": options.batch_size,
            "git_sha": git_sha,
        },
        "inputs": {
            "eval_codegen": {"sha256": codegen_sha},
            "exclude_problems": {"sha256": hint_sha},
        },
        "filter_steps": steps,
        "human_scored_submissions": human_scored_submissions,
        "problem_coverage": _coverage(scope, ranked, options.per_problem),
        "unmatched_problems": {
            "eval_codegen": scope.unmatched_codegen,
            "eval_hint": scope.unmatched_hint,
        },
        "excluded_eval_hint": [
            {"problem_id": eval_id, "warehouse_problem_id": warehouse_id}
            for warehouse_id, eval_id in sorted(scope.excluded.items())
        ],
        "ranking": RANKING,
    }
    return _publish(out, manifest_path, scope, ranked, manifest)
