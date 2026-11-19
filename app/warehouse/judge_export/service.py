"""Application orchestration, atomic writes, manifest generation and CLI helpers."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import posixpath
import subprocess
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TextIO

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.inputs import WarehouseInputError, validate_git_sha
from app.warehouse.judge_export.filters import (
    CodeHashDedupFilter,
    DoubledLfFilter,
    EvalSetExclusionFilter,
    FilterPipeline,
    LanguageFilter,
    NonEmptyLineLimitFilter,
    ProblemFlagsFilter,
    compute_code_hash,
    extract_template_candidates,
)
from app.warehouse.judge_export.flag_sources import CompositeProblemFlagProvider
from app.warehouse.judge_export.models import (
    ALLOWED_MEASURE_LANGUAGES,
    ALLOWED_SOURCES,
    BUNDLE_VERSION,
    CAL_C_V1_EVAL_SET_ID,
    CAL_C_V1_EXPECTED_ROWS,
    ExportConfigError,
    ExportOptions,
    ExportValidationError,
    FlagCoverageReport,
    JudgeBundleItem,
    SubmissionRecord,
    WorkingSubmission,
)
from app.warehouse.judge_export.ports import (
    ExportRepository,
    FilterStep,
    ProblemFlagProvider,
)
from app.warehouse.judge_export.repository import SqlAlchemyExportRepository

log = logging.getLogger(__name__)
REPO_ROOT = Path(__file__).resolve().parents[3]


def validate_output_path(path: Path) -> None:
    """Reject `/srv` targets per D7 so code sessions never write under `/srv`."""
    raw_posix = posixpath.normpath(path.as_posix().replace("\\", "/"))
    if raw_posix == "/srv" or raw_posix.startswith("/srv/"):
        raise ExportConfigError(f"Writing into /srv is forbidden (D7): {path}")
    resolved = path.resolve()
    resolved_posix = resolved.as_posix()
    if resolved_posix == "/srv" or resolved_posix.startswith("/srv/"):
        raise ExportConfigError(f"Resolved output under /srv is forbidden (D7): {resolved}")
    srv_on_drive = Path("/srv").resolve()
    if resolved == srv_on_drive or resolved.is_relative_to(srv_on_drive):
        raise ExportConfigError(f"Output under /srv is forbidden (D7): {resolved}")


def resolve_git_sha(explicit_sha: str | None) -> str:
    """Validate explicit 40-hex git SHA or resolve HEAD from the repository."""
    candidate = explicit_sha
    if candidate is None:
        try:
            result = subprocess.run(
                ["git", "-C", str(REPO_ROOT), "rev-parse", "HEAD"],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            candidate = result.stdout.strip()
        except (OSError, subprocess.SubprocessError) as error:
            raise ExportConfigError(
                "git SHA could not be resolved; pass --git-sha or set INGEST_GIT_SHA"
            ) from error
    try:
        return validate_git_sha(candidate)
    except WarehouseInputError as error:
        raise ExportConfigError(str(error)) from error


def validate_options(options: ExportOptions) -> None:
    """Validate CLI/service options before touching the DB or filesystem."""
    validate_output_path(options.out)
    if options.batch_size < 1:
        raise ExportConfigError("batch_size must be at least 1")
    if options.mode == "measure":
        if not options.eval_set or not options.eval_set.strip():
            raise ExportConfigError("--eval-set is required when --mode is measure")
        if options.limit is not None:
            raise ExportConfigError("--limit is only supported in bulk mode")
        if options.openr1_raw is not None or options.problem_flags is not None:
            raise ExportConfigError(
                "--openr1-raw and --problem-flags apply only to bulk mode"
            )
        return
    if options.mode == "bulk":
        if options.eval_set is not None:
            raise ExportConfigError("--eval-set is not supported in bulk mode")
        if options.limit is not None and options.limit < 1:
            raise ExportConfigError("--limit must be at least 1")
        return
    raise ExportConfigError(f"Unsupported export mode: {options.mode!r}")


@dataclass
class _StreamState:
    doubled_lf_filter: DoubledLfFilter
    pipeline: FilterPipeline
    jsonl_hasher: Any = field(default_factory=hashlib.sha256)
    rejected_hasher: Any = field(default_factory=hashlib.sha256)
    input_rows: int = 0
    final_rows: int = 0
    rejected_rows: int = 0
    by_language: Counter[str] = field(default_factory=Counter)
    by_source: Counter[str] = field(default_factory=Counter)
    truncated_by_limit: bool = False
    previous_key: tuple[str, str] | None = None


def build_bulk_pipeline(
    repository: ExportRepository,
    *,
    openr1_raw: Path | None = None,
    problem_flags: Path | None = None,
    flag_provider: ProblemFlagProvider | None = None,
) -> tuple[DoubledLfFilter, FilterPipeline, FlagCoverageReport]:
    """Construct the shared 6-step J11 bulk filter pipeline without duplicating steps."""
    doubled_lf_filter = DoubledLfFilter()
    problems = repository.list_problems_in_scope("bulk", None)
    provider = (
        flag_provider
        if flag_provider is not None
        else CompositeProblemFlagProvider(
            openr1_raw=openr1_raw,
            problem_flags=problem_flags,
        )
    )
    resolved_flags, flag_report = provider.resolve(problems)
    steps: list[FilterStep] = [
        doubled_lf_filter,
        ProblemFlagsFilter(resolved_flags),
        LanguageFilter(),
        NonEmptyLineLimitFilter(),
        CodeHashDedupFilter(),
        EvalSetExclusionFilter(),
    ]
    return doubled_lf_filter, FilterPipeline(steps), flag_report


def _build_pipeline(
    repository: ExportRepository,
    options: ExportOptions,
    flag_provider: ProblemFlagProvider | None,
) -> tuple[DoubledLfFilter, FilterPipeline, FlagCoverageReport | None]:
    if options.mode == "measure":
        doubled_lf_filter = DoubledLfFilter()
        return doubled_lf_filter, FilterPipeline([doubled_lf_filter]), None

    return build_bulk_pipeline(
        repository,
        openr1_raw=options.openr1_raw,
        problem_flags=options.problem_flags,
        flag_provider=flag_provider,
    )


def _validate_stream_key(state: _StreamState, record: SubmissionRecord) -> None:
    key = (record.source, record.source_submission_id)
    if state.previous_key is not None and key <= state.previous_key:
        raise ExportValidationError(
            "Submission stream must be strictly ordered without duplicate keys: "
            f"{state.previous_key!r} followed by {key!r}"
        )
    state.previous_key = key
    if record.source not in ALLOWED_SOURCES:
        raise ExportValidationError(
            f"Unsupported Submission.source value {record.source!r} "
            f"(expected one of {sorted(ALLOWED_SOURCES)})"
        )
    if record.language not in ALLOWED_MEASURE_LANGUAGES:
        raise ExportValidationError(
            f"Unsupported Submission.originalLanguage value {record.language!r}"
        )


def _write_hashed_line(stream: TextIO, hasher: Any, payload: dict[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False) + "\n"
    stream.write(line)
    hasher.update(line.encode("utf-8"))


def _build_bundle_item(working: WorkingSubmission) -> dict[str, Any]:
    record = working.record
    candidates = extract_template_candidates(working.code, record.language)
    try:
        item = JudgeBundleItem(
            bundle_version=BUNDLE_VERSION,
            source=record.source,
            source_submission_id=record.source_submission_id,
            problem_id=record.problem_id,
            language=record.language,
            code=working.code,
            code_hash=working.code_hash,
            statement=record.statement,
            template_candidates=candidates,
            eval_sets=list(record.eval_sets),
        )
    except ValidationError as error:
        raise ExportValidationError(
            f"Invalid output schema for ({record.source}, {record.source_submission_id}): {error}"
        ) from error
    return item.model_dump(mode="json")


def _stream_export(
    repository: ExportRepository,
    options: ExportOptions,
    state: _StreamState,
    jsonl_stream: TextIO,
    rejected_stream: TextIO,
) -> None:
    for batch in repository.iter_submission_batches(
        options.mode, options.eval_set, options.batch_size
    ):
        for record in batch:
            _validate_stream_key(state, record)
            state.input_rows += 1
            working = WorkingSubmission(
                record=record,
                code=record.code,
                code_hash=compute_code_hash(record.code),
            )
            kept, rejected = state.pipeline.process(working)
            if not kept:
                assert rejected is not None
                state.rejected_rows += 1
                _write_hashed_line(
                    rejected_stream,
                    state.rejected_hasher,
                    rejected.model_dump(mode="json", exclude_none=True),
                )
                continue

            item_payload = _build_bundle_item(working)
            _write_hashed_line(jsonl_stream, state.jsonl_hasher, item_payload)
            state.final_rows += 1
            state.by_language[record.language] += 1
            state.by_source[record.source] += 1
            if (
                options.mode == "bulk"
                and options.limit is not None
                and state.final_rows >= options.limit
            ):
                state.truncated_by_limit = True
                return


def _build_manifest(
    options: ExportOptions,
    git_sha: str,
    exported_at: datetime,
    jsonl_path: Path,
    rejected_path: Path,
    state: _StreamState,
    flag_report: FlagCoverageReport | None,
) -> dict[str, Any]:
    return {
        "bundle_version": BUNDLE_VERSION,
        "doubled_lf_rule": DOUBLED_LF_RULE,
        "git_sha": git_sha,
        "exported_at_utc": exported_at.astimezone(UTC).isoformat(),
        "mode": options.mode,
        "parameters": {
            "eval_set": options.eval_set,
            "limit": options.limit,
            "batch_size": options.batch_size,
            "out": str(jsonl_path),
            "openr1_raw": str(options.openr1_raw) if options.openr1_raw else None,
            "problem_flags": str(options.problem_flags) if options.problem_flags else None,
        },
        "output": {
            "jsonl_path": str(jsonl_path),
            "jsonl_sha256": state.jsonl_hasher.hexdigest(),
            "rejected_path": str(rejected_path),
            "rejected_sha256": state.rejected_hasher.hexdigest(),
            "final_rows": state.final_rows,
            "rejected_rows": state.rejected_rows,
        },
        "counts": {
            "input_rows": state.input_rows,
            "final_rows": state.final_rows,
            "rejected_rows": state.rejected_rows,
            "repaired_doubled_lf_rows": state.doubled_lf_filter.repaired_count,
            "already_journaled_rows": state.doubled_lf_filter.already_journaled_count,
            "truncated_by_limit": state.truncated_by_limit,
            "by_language": dict(sorted(state.by_language.items())),
            "by_source": dict(sorted(state.by_source.items())),
            "steps": [stat.to_dict() for stat in state.pipeline.metrics],
        },
        "problem_flags": flag_report.model_dump(mode="json") if flag_report else None,
    }


def _write_atomic_outputs(
    repository: ExportRepository,
    options: ExportOptions,
    state: _StreamState,
    git_sha: str,
    flag_report: FlagCoverageReport | None,
    now_utc: Callable[[], datetime] | None,
) -> dict[str, Any]:
    jsonl_path = options.out
    manifest_path = jsonl_path.with_name(jsonl_path.name + ".manifest.json")
    rejected_path = jsonl_path.with_name(jsonl_path.name + ".rejected.jsonl")
    jsonl_tmp = jsonl_path.with_name(f".{jsonl_path.name}.{os.getpid()}.tmp")
    rejected_tmp = rejected_path.with_name(f".{rejected_path.name}.{os.getpid()}.tmp")
    manifest_tmp = manifest_path.with_name(f".{manifest_path.name}.{os.getpid()}.tmp")
    jsonl_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with (
            jsonl_tmp.open("w", encoding="utf-8", newline="\n") as jsonl_stream,
            rejected_tmp.open("w", encoding="utf-8", newline="\n") as rejected_stream,
        ):
            _stream_export(repository, options, state, jsonl_stream, rejected_stream)
        if (
            options.mode == "measure"
            and options.eval_set == CAL_C_V1_EVAL_SET_ID
            and state.final_rows != CAL_C_V1_EXPECTED_ROWS
        ):
            raise ExportValidationError(
                f"{CAL_C_V1_EVAL_SET_ID} must export exactly {CAL_C_V1_EXPECTED_ROWS} rows, "
                f"got {state.final_rows}"
            )
        clock = now_utc if now_utc is not None else (lambda: datetime.now(UTC))
        manifest = _build_manifest(
            options, git_sha, clock(), jsonl_path, rejected_path, state, flag_report
        )
        with manifest_tmp.open("w", encoding="utf-8", newline="\n") as stream:
            json.dump(manifest, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(jsonl_tmp, jsonl_path)
        os.replace(rejected_tmp, rejected_path)
        os.replace(manifest_tmp, manifest_path)
        return manifest
    except BaseException:
        for temp in (jsonl_tmp, rejected_tmp, manifest_tmp):
            if temp.exists():
                temp.unlink()
        raise


def export_judge_bundle(
    repository: ExportRepository,
    options: ExportOptions,
    *,
    flag_provider: ProblemFlagProvider | None = None,
    now_utc: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Export judge bundle JSONL, rejection audit JSONL, and manifest atomically.

    Args:
        repository: Read-only export repository port.
        options: Validated export configuration.
        flag_provider: Optional injected step-2 flag provider for testing.
        now_utc: Optional injected UTC clock for deterministic tests.

    Returns:
        Manifest dictionary written to ``<out>.manifest.json``.
    """
    validate_options(options)
    git_sha = resolve_git_sha(options.git_sha)
    repository.read_only()

    if options.mode == "measure":
        assert options.eval_set is not None
        if not repository.eval_set_exists(options.eval_set):
            raise ExportValidationError(f"Unknown eval_set: {options.eval_set!r}")

    doubled_lf_filter, pipeline, flag_report = _build_pipeline(
        repository, options, flag_provider
    )
    state = _StreamState(doubled_lf_filter=doubled_lf_filter, pipeline=pipeline)
    manifest = _write_atomic_outputs(
        repository, options, state, git_sha, flag_report, now_utc
    )
    log.info(
        "judge bundle exported: mode=%s rows=%s rejected=%s path=%s",
        options.mode,
        state.final_rows,
        state.rejected_rows,
        options.out,
    )
    return manifest


def run_export(
    session: Session,
    options: ExportOptions,
    *,
    enforce_read_only: bool = True,
) -> dict[str, Any]:
    """Execute `export_judge_bundle` inside a caller session's read-only UoW."""
    with UnitOfWork(session):
        repository = SqlAlchemyExportRepository(
            session, enforce_read_only=enforce_read_only
        )
        return export_judge_bundle(repository, options)
