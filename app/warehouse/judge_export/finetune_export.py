"""Export leakage-filtered wrong submissions as finetune-v1 JSONL."""

import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypedDict

from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.warehouse.judge_export.filters import FilterPipeline
from app.warehouse.judge_export.finetune_inputs import (
    FinetuneScope,
    read_eval_50,
    resolve_finetune_scope,
)
from app.warehouse.judge_export.finetune_repository import FinetuneRepository
from app.warehouse.judge_export.finetune_selection import (
    FailingTest,
    FinetuneReference,
    FinetuneSubmission,
    HasReferenceFilter,
    ReferencePool,
    StatementCompletenessFilter,
    StatementLengthFilter,
    WrongVerdictFilter,
)
from app.warehouse.judge_export.flag_sources import (
    load_openr1_raw_flags,
    load_problem_flags_file,
)
from app.warehouse.judge_export.models import ExportValidationError, WorkingSubmission
from app.warehouse.judge_export.references_export import read_selection
from app.warehouse.judge_export.references_selection import RANKING, reference_pipeline
from app.warehouse.judge_export.service import (
    build_bulk_pipeline,
    resolve_git_sha,
    validate_output_path,
)


@dataclass(frozen=True)
class FinetuneOptions:
    """Files and thresholds for one finetune-v1 export."""

    out: Path
    eval_codegen: Path
    eval_hint: Path
    eval_50: Path
    problem_flags: Path
    openr1_raw: Path | None = None
    max_references: int = 3
    max_statement_chars: int = 8000
    batch_size: int = 1000
    git_sha: str | None = None


class FinetuneRow(TypedDict):
    """One wrong submission, stored failing test and eligible references."""

    problem_id: str
    source: str
    source_submission_id: str
    language: str
    verdict: str
    code: str
    statement: str
    failing_test: FailingTest | None
    references: list[FinetuneReference]


@dataclass
class OutputMetrics:
    """Counts over published finetune rows."""

    row_count: int = 0
    with_failing_test: int = 0
    by_verdict: Counter[str] = field(default_factory=Counter)
    by_language: Counter[str] = field(default_factory=Counter)
    by_source: Counter[str] = field(default_factory=Counter)
    by_reference_count: Counter[int] = field(default_factory=Counter)

    def record(self, row: FinetuneRow) -> None:
        """Count one row and its attached context."""
        self.row_count += 1
        self.with_failing_test += row["failing_test"] is not None
        self.by_verdict[row["verdict"]] += 1
        self.by_language[row["language"]] += 1
        self.by_source[row["source"]] += 1
        self.by_reference_count[len(row["references"])] += 1


class OutputSpool:
    """Stage one ordered stream per problem without holding code in memory."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.paths: dict[str, Path] = {}
        self.metrics = OutputMetrics()

    def append(self, rows: list[FinetuneRow]) -> None:
        """Append natural-key ordered rows to each problem's staged stream."""
        grouped: dict[str, list[FinetuneRow]] = defaultdict(list)
        for row in rows:
            self.metrics.record(row)
            grouped[row["problem_id"]].append(row)
        for problem_id, group in grouped.items():
            path = self.paths.setdefault(
                problem_id, self.directory / f"problem-{len(self.paths)}"
            )
            with path.open("ab") as stream:
                for row in group:
                    stream.write(
                        (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
                    )

    def finish(self, path: Path) -> str:
        """Join problem streams in problem ID order and return the output digest."""
        digest = hashlib.sha256()
        with path.open("wb") as stream:
            for _, problem_path in sorted(self.paths.items()):
                with problem_path.open("rb") as part:
                    while chunk := part.read(1024 * 1024):
                        stream.write(chunk)
                        digest.update(chunk)
        return digest.hexdigest()


def _collect_references(
    repository: FinetuneRepository, options: FinetuneOptions
) -> ReferencePool:
    pipeline = reference_pipeline()
    pool = ReferencePool(options.max_references)
    for batch in repository.reference_batches(
        repository.problem_ids, options.batch_size
    ):
        kept = []
        for record in batch:
            item = WorkingSubmission(record, record.code, "")
            if pipeline.process(item)[0]:
                kept.append(item)
        ids = [item.record.submission_id for item in kept]
        if not ids:
            continue
        scores = repository.human_scores(ids)
        learners = repository.learners(ids)
        for item in kept:
            sub_id = item.record.submission_id
            pool.add(item, learners[sub_id], scores.get(sub_id))
    return pool


def _collect_wrong(
    repository: FinetuneRepository,
    options: FinetuneOptions,
    pipeline: FilterPipeline,
    pool: ReferencePool,
    spool: OutputSpool,
) -> list[dict[str, object]]:
    filters = FilterPipeline(
        [
            WrongVerdictFilter(),
            *pipeline.steps,
            StatementCompletenessFilter(),
            StatementLengthFilter(options.max_statement_chars),
            HasReferenceFilter(pool),
        ]
    )
    for batch in repository.finetune_batches(options.batch_size):
        kept = []
        for record, learner_id in batch:
            item = FinetuneSubmission(record, record.code, "", learner_id=learner_id)
            if filters.process(item)[0]:
                kept.append(item)
        if kept:
            failures = repository.failing_tests(
                [item.record.submission_id for item in kept]
            )
            spool.append(
                [
                    _make_row(item, failures.get(item.record.submission_id))
                    for item in kept
                ]
            )
    return [metric.to_dict() for metric in filters.metrics]


def _make_row(item: FinetuneSubmission, failure: FailingTest | None) -> FinetuneRow:
    record = item.record
    assert record.source_status_norm is not None
    return FinetuneRow(
        problem_id=record.problem_id,
        source=record.source,
        source_submission_id=record.source_submission_id,
        language=record.language,
        verdict=record.source_status_norm,
        code=item.code,
        statement=record.statement,
        failing_test=failure,
        references=item.references,
    )


def _validate_outputs(options: FinetuneOptions, manifest_path: Path) -> None:
    inputs = {
        path.resolve()
        for path in (
            options.eval_codegen,
            options.eval_hint,
            options.eval_50,
            options.problem_flags,
        )
    }
    for target in (options.out, manifest_path):
        validate_output_path(target)
        resolved = target.resolve()
        if resolved in inputs or (
            options.openr1_raw is not None
            and resolved.is_relative_to(options.openr1_raw.resolve())
        ):
            raise ExportValidationError(f"Output cannot overwrite an input: {target}")
        if target.is_dir():
            raise ExportValidationError(f"Output must be a file: {target}")
    if (
        min(options.max_references, options.max_statement_chars) < 1
        or not 1 <= options.batch_size <= 10000
    ):
        raise ExportValidationError(
            "Limits must be positive and batch size at most 10000"
        )


def _manifest(
    options: FinetuneOptions,
    git_sha: str,
    scope: FinetuneScope,
    flags: dict[str, object],
    filter_steps: list[dict[str, object]],
    spool: OutputSpool,
    output_digest: str,
) -> dict[str, object]:
    return {
        "schema_version": "finetune-v1",
        "git_sha": git_sha,
        "exported_at": datetime.now(UTC).isoformat(),
        "parameters": {
            **{
                key: str(value) if isinstance(value, Path) else value
                for key, value in asdict(options).items()
            },
            "git_sha": git_sha,
        },
        "inputs": {
            **{key: {"sha256": sha} for key, sha in scope.digests.items()},
            **flags,
        },
        "excluded_problems": {key: len(value) for key, value in scope.excluded.items()},
        "excluded_problems_total": len(set().union(*scope.excluded.values())),
        "unmatched_problems": scope.unmatched,
        "filter_steps": filter_steps,
        "reference_ranking": RANKING,
        "file": options.out.name,
        "sha256": output_digest,
        "row_count": spool.metrics.row_count,
        "with_failing_test": spool.metrics.with_failing_test,
        "by_verdict": dict(spool.metrics.by_verdict),
        "by_language": dict(spool.metrics.by_language),
        "by_source": dict(spool.metrics.by_source),
        "by_reference_count": dict(spool.metrics.by_reference_count),
    }


def run_finetune_export(
    session: Session, options: FinetuneOptions, *, enforce_read_only: bool = True
) -> int:
    """Validate input files, export from a single read snapshot and return the row count."""
    out = options.out
    manifest_path = out.with_name(out.name + ".manifest.json")
    _validate_outputs(options, manifest_path)
    codegen = read_selection(options.eval_codegen)
    hint = read_selection(options.eval_hint)
    eval_50 = read_eval_50(options.eval_50)
    _, flags_file = load_problem_flags_file(options.problem_flags)
    git_sha = resolve_git_sha(options.git_sha)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".finetune-", dir=out.parent) as directory:
        spool = OutputSpool(Path(directory))
        with UnitOfWork(session):
            repository = FinetuneRepository(
                session, enforce_read_only=enforce_read_only
            )
            repository.read_only()
            problems = repository.list_problems()
            scope = resolve_finetune_scope(problems, codegen, hint, eval_50)
            excluded = set().union(*scope.excluded.values())
            repository.configure_scope(
                sorted(p.problem_id for p in problems if p.problem_id not in excluded)
            )
            _, bulk, report = build_bulk_pipeline(
                repository,
                problem_flags=options.problem_flags,
                openr1_raw=options.openr1_raw,
            )
            raw_files = report.openr1_files
            if options.openr1_raw is not None and not raw_files:
                _, raw_files = load_openr1_raw_flags(options.openr1_raw)
            if report.problem_flags_file and report.problem_flags_file != flags_file:
                raise ExportValidationError("Problem flags changed during export")
            flags = {
                "problem_flags": flags_file.model_dump(),
                "openr1_raw": [entry.model_dump() for entry in raw_files],
            }
            pool = _collect_references(repository, options)
            steps = _collect_wrong(repository, options, bulk, pool, spool)
        staged_output = spool.directory / "finetune.jsonl"
        staged_manifest = spool.directory / "manifest.json"
        sha = spool.finish(staged_output)
        manifest = _manifest(options, git_sha, scope, flags, steps, spool, sha)
        staged_manifest.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        staged_output.replace(out)
        staged_manifest.replace(manifest_path)
    return spool.metrics.row_count
