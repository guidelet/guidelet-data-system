"""Read-only export of post-J11 CodeNet problems for guidelet-testgen."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.judge_export.filters import FilterPipeline, compute_code_hash
from app.warehouse.judge_export.models import (
    ExportConfigError,
    ExportValidationError,
    FlagCoverageReport,
    SubmissionRecord,
    WorkingSubmission,
)
from app.warehouse.judge_export.ports import ExportRepository, ProblemFlagProvider
from app.warehouse.judge_export.repository import SqlAlchemyExportRepository
from app.warehouse.judge_export.service import (
    _validate_stream_key,
    build_bulk_pipeline,
    resolve_git_sha,
    validate_output_path,
)
from app.warehouse.judge_export.testgen_inputs import (
    load_codenet_problem_list,
    load_selected_problems,
)
from app.warehouse.judge_export.testgen_models import (
    MAX_CODENET_PROBLEMS,
    TESTGEN_CSV_COLUMNS,
    TESTGEN_NOTE,
    TRIAL_QUOTAS,
    CodenetLimits,
    SelectedProblemMeta,
    TestgenBatchPayload,
    TestgenExportOptions,
    TestgenProblemItem,
    strip_codenet_prefix,
)

log = logging.getLogger(__name__)


@dataclass
class _ProblemAggregate:
    warehouse_problem_id: str
    statement: str
    submissions_after_j11: int = 0
    ac_count: int = 0
    wa_count: int = 0


@dataclass(frozen=True)
class _ResolvedProblemRow:
    problem_id: str
    warehouse_problem_id: str
    course: str
    level_so_bo: str
    time_limit: str
    memory_limit: str
    ac_count: int
    wa_count: int
    submissions_after_j11: int
    statement: str
    trial: bool = False


class _StepProblemTracker:
    """Track distinct CodeNet problem survival per J11 step using FilterPipeline decisions."""

    def __init__(self, step_names: Sequence[str]) -> None:
        self.step_names = list(step_names)
        self._index = {name: idx for idx, name in enumerate(self.step_names)}
        self.codenet_in: list[set[str]] = [set() for _ in self.step_names]
        self.codenet_out: list[set[str]] = [set() for _ in self.step_names]

    def record(
        self,
        problem_id: str,
        *,
        kept: bool,
        rejected_step: str | None,
    ) -> None:
        last_step = len(self.step_names) - 1 if kept else self._index[rejected_step or ""]
        for idx in range(last_step + 1):
            self.codenet_in[idx].add(problem_id)
            if kept or idx < last_step:
                self.codenet_out[idx].add(problem_id)

    def summarize(
        self, pipeline: FilterPipeline
    ) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
        step_reports: list[dict[str, Any]] = []
        flat_eliminated: list[dict[str, str]] = []
        for idx, stat in enumerate(pipeline.metrics):
            eliminated_ids = sorted(self.codenet_in[idx] - self.codenet_out[idx])
            eliminated_entries = [
                {
                    "problem_id": strip_codenet_prefix(wid),
                    "warehouse_problem_id": wid,
                }
                for wid in eliminated_ids
            ]
            for entry in eliminated_entries:
                flat_eliminated.append({**entry, "eliminated_at_step": stat.step})
            step_reports.append(
                {
                    "step": stat.step,
                    "submissions_in": stat.input_count,
                    "submissions_out": stat.output_count,
                    "submissions_rejected": stat.rejected_count,
                    "rejected_by_reason": dict(sorted(stat.rejected_by_reason.items())),
                    "codenet_problems_in": len(self.codenet_in[idx]),
                    "codenet_problems_out": len(self.codenet_out[idx]),
                    "eliminated_codenet_problems": eliminated_entries,
                }
            )
        return step_reports, flat_eliminated


def select_trial_problems(
    problems_with_meta: Sequence[tuple[str, SelectedProblemMeta]],
) -> tuple[list[str], dict[str, list[str]]]:
    """Select exact 5 trial problems (`L1×2, L2×1, L3×2`) sorted ascending per level."""
    by_level: dict[str, list[str]] = defaultdict(list)
    for problem_id, meta in problems_with_meta:
        by_level[meta.level_so_bo].append(problem_id)
    for items in by_level.values():
        items.sort()

    selected: list[str] = []
    by_level_selected: dict[str, list[str]] = {}
    shortages: list[str] = []
    for level, quota in TRIAL_QUOTAS:
        available = by_level.get(level, [])
        if len(available) < quota:
            shortages.append(f"{level}: need {quota}, actual {len(available)}")
        else:
            picked = available[:quota]
            by_level_selected[level] = picked
            selected.extend(picked)
    if shortages:
        raise ExportValidationError(
            "Insufficient surviving CodeNet problems for trial quotas "
            f"(no cross-level backfill allowed): {'; '.join(shortages)}"
        )
    return sorted(selected), by_level_selected


def _stream_j11_and_aggregate(
    repository: ExportRepository,
    pipeline: FilterPipeline,
    tracker: _StepProblemTracker,
    batch_size: int,
) -> tuple[dict[str, _ProblemAggregate], int]:
    aggregates: dict[str, _ProblemAggregate] = {}
    previous_key: tuple[str, str] | None = None
    total_submissions = 0

    for batch in repository.iter_submission_batches("bulk", None, batch_size):
        for record in batch:
            previous_key = _check_stream_record(previous_key, record)
            total_submissions += 1
            working = WorkingSubmission(
                record=record,
                code=record.code,
                code_hash=compute_code_hash(record.code),
            )
            kept, rejected = pipeline.process(working)
            if record.source != "CODENET":
                continue
            tracker.record(
                record.problem_id,
                kept=kept,
                rejected_step=rejected.step if rejected is not None else None,
            )
            if not kept:
                continue
            agg = aggregates.get(record.problem_id)
            if agg is None:
                agg = _ProblemAggregate(
                    warehouse_problem_id=record.problem_id,
                    statement=record.statement,
                )
                aggregates[record.problem_id] = agg
            elif agg.statement != record.statement:
                raise ExportValidationError(
                    f"Inconsistent Problem.statement observed for {record.problem_id}"
                )
            agg.submissions_after_j11 += 1
            if record.source_status_norm == "AC":
                agg.ac_count += 1
            elif record.source_status_norm == "WA":
                agg.wa_count += 1
    return aggregates, total_submissions


def _check_stream_record(
    previous_key: tuple[str, str] | None, record: SubmissionRecord
) -> tuple[str, str]:
    key = (record.source, record.source_submission_id)
    if previous_key is not None and key <= previous_key:
        raise ExportValidationError(
            "Submission stream must be strictly ordered without duplicate keys: "
            f"{previous_key!r} followed by {key!r}"
        )
    if record.source not in {"CODENET", "CODEFORCES"}:
        raise ExportValidationError(f"Unsupported source value {record.source!r}")
    return key


# Keep shared _validate_stream_key reference unused-free by preferring explicit helper above.
_ = _validate_stream_key


def _validate_and_collect_problem_rows(
    aggregates: dict[str, _ProblemAggregate],
    selected_map: dict[str, SelectedProblemMeta],
    limits_map: dict[str, CodenetLimits],
) -> list[tuple[_ProblemAggregate, SelectedProblemMeta, CodenetLimits, str, TestgenProblemItem]]:
    if not aggregates:
        raise ExportValidationError("No CODENET problems survived J11 filters")
    if len(aggregates) > MAX_CODENET_PROBLEMS:
        raise ExportValidationError(
            f"Expected at most {MAX_CODENET_PROBLEMS} CODENET problems, "
            f"got {len(aggregates)}"
        )
    preliminary = []
    for wid, agg in aggregates.items():
        pid = strip_codenet_prefix(wid)
        meta = selected_map.get(pid)
        if meta is None:
            raise ExportValidationError(
                f"Surviving problem {pid!r} is missing from selected_problems.csv"
            )
        limits = limits_map.get(pid)
        if limits is None or not limits.time_limit or not limits.memory_limit:
            raise ExportValidationError(
                f"Problem {pid!r} is missing time_limit or memory_limit in "
                "codenet problem_list.parquet (E3)"
            )
        try:
            item = TestgenProblemItem(problem_id=pid, statement=agg.statement)
        except ValidationError as error:
            raise ExportValidationError(str(error)) from error
        preliminary.append((agg, meta, limits, pid, item))
    preliminary.sort(key=lambda entry: entry[3])
    return preliminary


def _resolve_surviving_rows(
    aggregates: dict[str, _ProblemAggregate],
    selected_map: dict[str, SelectedProblemMeta],
    limits_map: dict[str, CodenetLimits],
) -> tuple[list[_ResolvedProblemRow], TestgenBatchPayload, TestgenBatchPayload]:
    preliminary = _validate_and_collect_problem_rows(
        aggregates, selected_map, limits_map
    )
    trial_ids, _ = select_trial_problems([(e[3], e[1]) for e in preliminary])
    trial_set = set(trial_ids)

    rows: list[_ResolvedProblemRow] = []
    batch_items: list[TestgenProblemItem] = []
    trial_items: list[TestgenProblemItem] = []
    for agg, meta, limits, pid, item in preliminary:
        is_trial = pid in trial_set
        rows.append(
            _ResolvedProblemRow(
                problem_id=pid,
                warehouse_problem_id=agg.warehouse_problem_id,
                course=meta.course,
                level_so_bo=meta.level_so_bo,
                time_limit=limits.time_limit,
                memory_limit=limits.memory_limit,
                ac_count=agg.ac_count,
                wa_count=agg.wa_count,
                submissions_after_j11=agg.submissions_after_j11,
                statement=agg.statement,
                trial=is_trial,
            )
        )
        batch_items.append(item)
        if is_trial:
            trial_items.append(item)

    return (
        rows,
        TestgenBatchPayload(problems=batch_items),
        TestgenBatchPayload(problems=trial_items),
    )


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write_csv_bytes(rows: Sequence[_ResolvedProblemRow]) -> bytes:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=TESTGEN_CSV_COLUMNS, lineterminator="\n"
    )
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {
                "problem_id": row.problem_id,
                "warehouse_problem_id": row.warehouse_problem_id,
                "course": row.course,
                "level_so_bo": row.level_so_bo,
                "time_limit": row.time_limit,
                "memory_limit": row.memory_limit,
                "ac_count": row.ac_count,
                "wa_count": row.wa_count,
                "submissions_after_j11": row.submissions_after_j11,
                "trial": "true" if row.trial else "false",
            }
        )
    return buffer.getvalue().encode("utf-8")


def _atomic_write_outputs(out_dir: Path, payloads: dict[str, bytes]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    temps: list[tuple[Path, Path]] = []
    try:
        for name, data in payloads.items():
            final_path = out_dir / name
            temp_path = out_dir / f".{name}.{os.getpid()}.tmp"
            temp_path.write_bytes(data)
            temps.append((temp_path, final_path))
        for temp_path, final_path in temps:
            os.replace(temp_path, final_path)
    except BaseException:
        for temp_path, _ in temps:
            if temp_path.exists():
                temp_path.unlink()
        raise


def _build_testgen_manifest(
    options: TestgenExportOptions,
    git_sha: str,
    exported_at: datetime,
    source_digests: dict[str, Any],
    output_hashes: dict[str, dict[str, str]],
    rows: Sequence[_ResolvedProblemRow],
    total_submissions: int,
    step_reports: list[dict[str, Any]],
    flat_eliminated: list[dict[str, str]],
    flag_report: FlagCoverageReport,
) -> dict[str, Any]:
    trial_ids = [row.problem_id for row in rows if row.trial]
    return {
        "schema_version": "testgen-codenet-export-v1",
        "doubled_lf_rule": DOUBLED_LF_RULE,
        "git_sha": git_sha,
        "exported_at_utc": exported_at.astimezone(UTC).isoformat(),
        "note": TESTGEN_NOTE,
        "parameters": {
            "out_dir": str(options.out_dir),
            "codenet_problem_list": str(options.codenet_problem_list),
            "problem_flags": str(options.problem_flags) if options.problem_flags else None,
            "openr1_raw": str(options.openr1_raw) if options.openr1_raw else None,
            "selected_problems": str(options.selected_problems),
            "batch_size": options.batch_size,
        },
        "inputs": source_digests,
        "outputs": output_hashes,
        "trial_selection_rule": {
            "course_order": ["ITP1", "ALDS1"],
            "quotas": {level: quota for level, quota in TRIAL_QUOTAS},
            "ordering": "ascending problem_id within each level_so_bo",
            "allow_backfill": False,
            "selected_problem_ids": trial_ids,
        },
        "counts": {
            "input_submissions": total_submissions,
            "surviving_codenet_problems": len(rows),
            "trial_codenet_problems": len(trial_ids),
            "surviving_codenet_submissions": sum(r.submissions_after_j11 for r in rows),
            "ac_submissions_after_j11": sum(r.ac_count for r in rows),
            "wa_submissions_after_j11": sum(r.wa_count for r in rows),
            "steps": step_reports,
            "eliminated_codenet_problems": flat_eliminated,
        },
        "problem_flags": flag_report.model_dump(mode="json"),
    }


def _validate_testgen_options(options: TestgenExportOptions) -> str:
    validate_output_path(options.out_dir)
    if options.batch_size < 1:
        raise ExportConfigError("batch_size must be at least 1")
    return resolve_git_sha(options.git_sha)


def _write_testgen_bundle(
    options: TestgenExportOptions,
    git_sha: str,
    exported_at: datetime,
    rows: Sequence[_ResolvedProblemRow],
    batch_payload: TestgenBatchPayload,
    trial_payload: TestgenBatchPayload,
    source_digests: dict[str, Any],
    total_submissions: int,
    step_reports: list[dict[str, Any]],
    flat_eliminated: list[dict[str, str]],
    flag_report: FlagCoverageReport,
) -> dict[str, Any]:
    data_payloads = {
        "testgen_batch.json": (
            json.dumps(batch_payload.model_dump(mode="json"), ensure_ascii=False, indent=2)
            + "\n"
        ).encode("utf-8"),
        "testgen_batch_trial.json": (
            json.dumps(trial_payload.model_dump(mode="json"), ensure_ascii=False, indent=2)
            + "\n"
        ).encode("utf-8"),
        "testgen_problems.csv": _write_csv_bytes(rows),
    }
    output_hashes = {
        name: {"path": str(options.out_dir / name), "sha256": _sha256_bytes(data)}
        for name, data in data_payloads.items()
    }
    manifest = _build_testgen_manifest(
        options,
        git_sha,
        exported_at,
        source_digests,
        output_hashes,
        rows,
        total_submissions,
        step_reports,
        flat_eliminated,
        flag_report,
    )
    all_payloads = {
        **data_payloads,
        "testgen_manifest.json": (
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
        ).encode("utf-8"),
    }
    _atomic_write_outputs(options.out_dir, all_payloads)
    return manifest


def _build_source_digests(
    limits_digest: Any,
    selected_digest: Any,
    flag_report: FlagCoverageReport,
) -> dict[str, Any]:
    return {
        "codenet_problem_list": limits_digest.model_dump(mode="json"),
        "selected_problems": selected_digest.model_dump(mode="json"),
        "problem_flags": (
            flag_report.problem_flags_file.model_dump(mode="json")
            if flag_report.problem_flags_file is not None
            else None
        ),
        "openr1_files": [item.model_dump(mode="json") for item in flag_report.openr1_files],
    }


def export_testgen_codenet(
    repository: ExportRepository,
    options: TestgenExportOptions,
    *,
    flag_provider: ProblemFlagProvider | None = None,
    now_utc: Callable[[], datetime] | None = None,
) -> dict[str, Any]:
    """Export post-J11 CodeNet problems as testgen batch JSONs, CSV summary, and manifest."""
    git_sha = _validate_testgen_options(options)
    selected_map, selected_digest = load_selected_problems(options.selected_problems)
    limits_map, limits_digest = load_codenet_problem_list(options.codenet_problem_list)

    repository.read_only()
    _, pipeline, flag_report = build_bulk_pipeline(
        repository,
        openr1_raw=options.openr1_raw,
        problem_flags=options.problem_flags,
        flag_provider=flag_provider,
    )
    tracker = _StepProblemTracker([step.name for step in pipeline.steps])
    aggregates, total_submissions = _stream_j11_and_aggregate(
        repository, pipeline, tracker, options.batch_size
    )
    rows, batch_payload, trial_payload = _resolve_surviving_rows(
        aggregates, selected_map, limits_map
    )
    step_reports, flat_eliminated = tracker.summarize(pipeline)
    source_digests = _build_source_digests(limits_digest, selected_digest, flag_report)
    clock = now_utc if now_utc is not None else (lambda: datetime.now(UTC))
    manifest = _write_testgen_bundle(
        options,
        git_sha,
        clock(),
        rows,
        batch_payload,
        trial_payload,
        source_digests,
        total_submissions,
        step_reports,
        flat_eliminated,
        flag_report,
    )
    log.info(
        "testgen CodeNet export complete: problems=%s trial=%s dir=%s",
        len(rows),
        len(trial_payload.problems),
        options.out_dir,
    )
    return manifest


def run_testgen_codenet_export(
    session: Session,
    options: TestgenExportOptions,
    *,
    enforce_read_only: bool = True,
) -> dict[str, Any]:
    """Execute ``export_testgen_codenet`` inside a read-only UoW on caller's session."""
    with UnitOfWork(session):
        repository = SqlAlchemyExportRepository(
            session, enforce_read_only=enforce_read_only
        )
        return export_testgen_codenet(repository, options)
