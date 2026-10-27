"""CodeNet warehouse CLI with preflight validation and batch transactions."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, TextIO

import click
import duckdb
from flask.cli import with_appcontext
from sqlalchemy.orm import Session

from app.extensions import db
from app.models.types import Language, License, SourcePlatform, Verdict
from app.warehouse.adapters import CodeNetAdapter, SourceAdapter
from app.warehouse.codenet_mapping import LANGUAGES
from app.warehouse.codenet_upsert import upsert_batch
from app.warehouse.inputs import (
    WarehouseInputError,
    read_problem_ids,
    read_status_map,
    validate_git_sha,
)
from app.warehouse.repository import (
    identity_conflicts,
    problem_identities,
    submission_counts,
)

RAW_COLUMNS = (
    "submission_id",
    "problem_id",
    "user_id",
    "date",
    "language",
    "original_language",
    "filename_ext",
    "status",
    "cpu_time",
    "memory",
    "code_size",
    "accuracy",
    "code",
    "decode_errors",
    "metadata_count",
    "code_count",
)
LANGUAGE_NAMES = {value: name for name, value in LANGUAGES.items()}
MAX_SUBMISSIONS = 500_000
MAX_CODE_BYTES = 1_000_000_000


@dataclass(frozen=True)
class IngestOptions:
    staging_dir: Path
    problems: Path
    status_map: Path
    manifests_dir: Path
    spill_dir: Path
    git_sha: str
    memory_limit: str = "512MB"
    threads: int = 1
    batch_size: int = 2000
    dry_run: bool = False


def json_default(value: object) -> str:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def input_hashes(options: IngestOptions) -> dict[str, dict[str, str]]:
    return {
        "status_map.csv": {
            "path": str(options.status_map),
            "sha256": file_sha256(options.status_map),
        },
        "problems_csv": {
            "path": str(options.problems),
            "sha256": file_sha256(options.problems),
        },
    }


def save_manifest(path: Path, manifest: dict[str, Any]) -> None:
    temporary = path.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(
            manifest,
            stream,
            ensure_ascii=False,
            indent=2,
            default=json_default,
        )
        stream.write("\n")
    os.replace(temporary, path)


def group_counts(record: dict[str, Any], language: str, status: str) -> dict[str, Any]:
    for group in record["counts"]:
        if group["language"] == language and group["status"] == status:
            return group
    group = {
        "language": language,
        "status": status,
        "source_rows": 0,
        "eligible_rows": 0,
        "rejected_rows": 0,
        "loaded_rows": 0,
        "postgres_rows": 0,
    }
    record["counts"].append(group)
    return group


def read_problem(connection: duckdb.DuckDBPyConnection, session: Session, problem_id: str) -> tuple[dict[str, Any] | None, str | None]:
    metadata = connection.execute(
        "SELECT * FROM codenet_problem_list WHERE id = ?",
        [problem_id],
    ).fetchmany(2)
    if len(metadata) != 1:
        return None, "missing_or_duplicate_problem_metadata"

    columns = [
        description[0] for description in connection.description
    ]
    source = dict(zip(columns, metadata[0], strict=True))
    descriptions = connection.execute(
        "SELECT html FROM codenet_descriptions WHERE problem_id = ?",
        [problem_id],
    ).fetchmany(2)
    if not descriptions or descriptions[0][0] is None:
        return None, "missing_statement"
    if len(descriptions) != 1:
        return None, "duplicate_statement"
    if source["name"] is None:
        return None, "missing_title"

    problem = {
        "id": "codenet-" + problem_id,
        "title": source["name"],
        "statement": descriptions[0][0],
        "sourcePlatform": SourcePlatform.CODENET,
        "sourceId": problem_id,
        "sourceUrl": None,
        "license": License.CODENET,
        "externalDifficulty": source["rating"],
        "constraintText": (
            f"time_limit={source['time_limit']}; "
            f"memory_limit={source['memory_limit']}"
        ),
    }
    if any(
        isinstance(value, str) and "\x00" in value
        for value in problem.values()
    ):
        return None, "nul_in_problem_source"

    existing = problem_identities(session, problem, problem_id)

    for row in existing:
        if (
            row.id != problem["id"]
            or row.sourcePlatform != SourcePlatform.CODENET
            or row.sourceId != problem_id
        ):
            return None, "problem_identity_conflict"
    return problem, None





def prepare_problem(
    connection: duckdb.DuckDBPyConnection, session: Session, reader: SourceAdapter, problem_id: str, spool_path: Path,
    rejected_stream: TextIO, status_mapping: dict[str, Verdict], options: IngestOptions,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    record = {
        "problem_id": problem_id,
        "status": "preflight",
        "counts": [],
        "rejection_reasons": {},
        "cast_failures": {
            "cpu_time": 0,
            "memory": 0,
            "code_size": 0,
        },
        "code_bytes": 0,
        "source_rows": 0,
        "eligible_rows": 0,
        "rejected_rows": 0,
        "ignored_language_rows": 0,
        "skip_reason": None,
        "reconciliation_match": None,
    }
    reader.prepare_problem(problem_id)
    record["ignored_language_rows"] = reader.ignored_language_count()
    problem, problem_error = read_problem(
        connection, session, problem_id
    )
    record["problem_error"] = problem_error

    with spool_path.open("w", encoding="utf-8") as spool:
        for batch in reader.iter_submission_batches(
            problem_id, options.batch_size
        ):
            mapped = []
            for row in batch:
                try:
                    result = reader.normalize(row)
                    reasons = list(result.reasons)
                    values = result.values
                    failures = result.cast_failures
                except (ValueError, OverflowError) as error:
                    reasons = [f"mapping_error:{type(error).__name__}"]
                    values = None
                    failures = []

                if problem_error:
                    reasons.append(problem_error)
                if (
                    row["submitted_at"] is not None
                    and not isinstance(row["submitted_at"], datetime)
                ):
                    reasons.append("unsupported_timestamp")
                for column in failures:
                    record["cast_failures"][column] += 1
                mapped.append((row, values, reasons))

            conflicts = identity_conflicts(
                session,
                [
                    values
                    for _, values, reasons in mapped
                    if values is not None and not reasons
                ],
            )

            for row, values, reasons in mapped:
                if values is not None and values["id"] in conflicts:
                    reasons.append("warehouse_identity_conflict")

                group = group_counts(
                    record, row["language"], row["status"]
                )
                group["source_rows"] += 1
                if reasons:
                    group["rejected_rows"] += 1
                    for reason in set(reasons):
                        record["rejection_reasons"][reason] = (
                            record["rejection_reasons"].get(reason, 0) + 1
                        )
                    rejected_stream.write(json.dumps(
                        {
                            "sourceSubmissionId": row["submission_id"],
                            "problemId": row["problem_id"],
                            "reason": reasons,
                            "raw": {
                                name: row[name] for name in RAW_COLUMNS
                            },
                        },
                        ensure_ascii=False,
                        default=json_default,
                    ) + "\n")
                else:
                    group["eligible_rows"] += 1
                    record["code_bytes"] += len(
                        values["code"].encode("utf-8")
                    )
                    spool.write(json.dumps(
                        values,
                        ensure_ascii=False,
                        default=json_default,
                    ) + "\n")

    for name in ("source_rows", "eligible_rows", "rejected_rows"):
        record[name] = sum(
            group[name] for group in record["counts"]
        )

    blocked = (
        bool(problem_error)
        or record["rejected_rows"] * 100 > record["source_rows"]
    )
    if blocked:
        record["status"] = "blocked"
    elif record["eligible_rows"] == 0:
        record["status"] = "skipped_no_eligible_rows"
        record["skip_reason"] = "no_eligible_rows"
    else:
        record["status"] = "ready"

    click.echo(
        f"PREFLIGHT {problem_id}: source={record['source_rows']}, "
        f"eligible={record['eligible_rows']}, "
        f"rejected={record['rejected_rows']}, "
        f"ignored={record['ignored_language_rows']}, "
        f"status={record['status']}"
    )
    if blocked:
        click.echo(
            f"REJECTION REASONS {problem_id}: "
            + json.dumps(
                record["rejection_reasons"],
                ensure_ascii=False,
                sort_keys=True,
            )
        )
    return problem, record


def decode_submission(values: dict[str, Any]) -> dict[str, Any]:
    values["source"] = SourcePlatform(values["source"])
    values["originalLanguage"] = Language(values["originalLanguage"])
    values["sourceStatusNorm"] = Verdict(values["sourceStatusNorm"])
    if values["submittedAt"] is not None:
        values["submittedAt"] = datetime.fromisoformat(
            values["submittedAt"]
        )
    return values


def load_spool(
    session: Session, problem: dict[str, Any], record: dict[str, Any], spool_path: Path, options: IngestOptions, checkpoint: Callable[[], None],
) -> None:
    def write_batch(batch):
        upsert_batch(session, problem, batch)
        for values in batch:
            group = group_counts(
                record,
                LANGUAGE_NAMES[values["originalLanguage"]],
                values["sourceStatus"],
            )
            group["loaded_rows"] += 1
        checkpoint()

    batch = []
    with spool_path.open(encoding="utf-8") as stream:
        for line in stream:
            batch.append(decode_submission(json.loads(line)))
            if len(batch) == options.batch_size:
                write_batch(batch)
                batch = []
    if batch:
        write_batch(batch)


def reconcile(session: Session, record: dict[str, Any], dry_run: bool) -> None:
    rows = submission_counts(session, record)

    for row in rows:
        group_counts(
            record,
            LANGUAGE_NAMES[row.originalLanguage],
            row.sourceStatus,
        )["postgres_rows"] = row.row_count

    record["source_accounting_match"] = all(
        group["source_rows"]
        == group["eligible_rows"] + group["rejected_rows"]
        for group in record["counts"]
    )
    if not dry_run and record["status"] == "loaded":
        record["reconciliation_match"] = all(
            group["postgres_rows"] == group["eligible_rows"]
            and group["source_rows"]
            == group["loaded_rows"] + group["rejected_rows"]
            for group in record["counts"]
        )

    click.echo(
        f"COUNTS {record['problem_id']}: "
        "language | status | source | eligible | rejected | loaded | postgres"
    )
    for group in record["counts"]:
        click.echo(
            f"{group['language']} | {group['status']} | "
            f"{group['source_rows']} | {group['eligible_rows']} | "
            f"{group['rejected_rows']} | {group['loaded_rows']} | "
            f"{group['postgres_rows']}"
        )




@dataclass
class IngestContext:
    session: Session
    options: IngestOptions
    connection: duckdb.DuckDBPyConnection
    reader: SourceAdapter
    manifest: dict[str, Any]
    manifest_path: Path
    problem_ids: list[str]
    hashes: dict[str, Any]
    temporary: Path
    rejected_stream: TextIO
    status_mapping: dict[str, Verdict]
    prepared: list[tuple[dict[str, Any] | None, dict[str, Any], Path]] = field(default_factory=list)


def preflight_step(context: IngestContext) -> None:
    session, options = context.session, context.options
    connection, reader = context.connection, context.reader
    manifest, manifest_path = context.manifest, context.manifest_path
    problem_ids, hashes = context.problem_ids, context.hashes
    temporary, rejected_stream = context.temporary, context.rejected_stream
    status_mapping = context.status_mapping
    prepared = context.prepared
    selected_count = connection.execute(
        """
        SELECT count(*)
        FROM codenet_submissions
        WHERE problem_id IN (SELECT unnest(?))
            AND language IN ('C', 'C++', 'Java', 'Python')
        """,
        [problem_ids],
    ).fetchone()[0]
    manifest["selected_source_rows"] = selected_count
    if selected_count > MAX_SUBMISSIONS:
        raise WarehouseInputError(
            f"D1.14: {selected_count} submissions exceed "
            f"{MAX_SUBMISSIONS}; reduce the problem selection"
        )

    prepared = context.prepared
    prepared.clear()
    for index, problem_id in enumerate(problem_ids):
        spool_path = Path(temporary) / f"problem_{index}.jsonl"
        problem, record = prepare_problem(
            connection,
            session,
            reader,
            problem_id,
            spool_path,
            rejected_stream,
            status_mapping,
            options,
        )
        manifest["problems"].append(record)
        prepared.append((problem, record, spool_path))
        rejected_stream.flush()
        save_manifest(manifest_path, manifest)

    code_bytes = sum(
        record["code_bytes"]
        for record in manifest["problems"]
    )
    manifest["eligible_code_bytes"] = code_bytes
    if code_bytes > MAX_CODE_BYTES:
        raise WarehouseInputError(
            f"D1.14: {code_bytes} code bytes exceed "
            f"{MAX_CODE_BYTES}; reduce the problem selection"
        )
    if input_hashes(options) != hashes:
        raise WarehouseInputError(
            "Input CSV changed during preflight; no data loaded"
        )



def load_step(context: IngestContext) -> None:
    session, options = context.session, context.options
    manifest, manifest_path = context.manifest, context.manifest_path
    prepared = context.prepared
    for problem, record, spool_path in prepared:
        if record["status"] == "ready":
            if options.dry_run:
                record["status"] = "dry_run"
            else:
                record["status"] = "loading"
                load_spool(
                    session,
                    problem,
                    record,
                    spool_path,
                    options,
                    lambda: save_manifest(
                        manifest_path, manifest
                    ),
                )
                record["status"] = "loaded"

        reconcile(session, record, options.dry_run)
        save_manifest(manifest_path, manifest)



def run_ingest(session: Session, options: IngestOptions) -> dict[str, Any]:
    validate_git_sha(options.git_sha)
    problem_ids = read_problem_ids(options.problems)
    status_mapping = read_status_map(options.status_map)
    hashes = input_hashes(options)
    started_at = datetime.now(UTC)
    timestamp = started_at.strftime("%Y%m%dT%H%M%S")
    options.manifests_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = options.manifests_dir / (
        f"warehouse_codenet_{timestamp}.json"
    )
    rejected_path = options.manifests_dir / (
        f"warehouse_codenet_{timestamp}_rejected.jsonl"
    )
    manifest = {
        "source": "CODENET",
        "source_path": str(options.staging_dir / "codenet"),
        "started_at": started_at.isoformat(),
        "finished_at": None,
        "status": "running",
        "git_sha": options.git_sha,
        "sha256": hashes,
        "problem_ids": problem_ids,
        "rejected_file": str(rejected_path),
        "parameters": {
            "command": "flask warehouse load-codenet",
            "problems": str(options.problems),
            "status_map": str(options.status_map),
            "staging_dir": str(options.staging_dir),
            "manifests_dir": str(options.manifests_dir),
            "spill_dir": str(options.spill_dir),
            "memory_limit": options.memory_limit,
            "threads": options.threads,
            "batch_size": options.batch_size,
            "dry_run": options.dry_run,
        },
        "problems": [],
        "error": None,
    }

    with manifest_path.open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2)
        stream.write("\n")

    try:
        options.spill_dir.mkdir(parents=True, exist_ok=True)
        with (
            tempfile.TemporaryDirectory(
                prefix="warehouse_codenet_",
                dir=options.spill_dir,
            ) as temporary,
            rejected_path.open("x", encoding="utf-8") as rejected_stream,
            duckdb.connect(
                ":memory:",
                config={
                    "memory_limit": options.memory_limit,
                    "threads": options.threads,
                    "temp_directory": str(Path(temporary) / "duckdb"),
                },
            ) as connection,
        ):
            connection.execute("SET TimeZone = 'UTC'")
            staging = options.staging_dir / "codenet"
            reader = CodeNetAdapter(connection, staging, status_mapping)
            connection.read_parquet(
                str(staging / "problem_list.parquet")
            ).create_view("codenet_problem_list")
            connection.read_parquet(
                str(staging / "descriptions.parquet")
            ).create_view("codenet_descriptions")

            context = IngestContext(
                session, options, connection, reader, manifest, manifest_path,
                problem_ids, hashes, Path(temporary), rejected_stream, status_mapping,
            )
            for step in (preflight_step, load_step):
                step(context)

            blocked = any(
                record["status"] == "blocked"
                or not record["source_accounting_match"]
                or record["reconciliation_match"] is False
                for record in manifest["problems"]
            )
            manifest["status"] = (
                "partial" if blocked
                else "dry_run" if options.dry_run
                else "complete"
            )
    except Exception as error:
        manifest["status"] = "failed"
        manifest["error"] = (
            f"{type(error).__name__}: {str(error)[:2000]}"
        )
        raise
    finally:
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        save_manifest(manifest_path, manifest)
        click.echo(f"MANIFEST: {manifest_path}")
        click.echo(f"REJECTED: {rejected_path}")

    return manifest


@click.group("warehouse")
def warehouse_cli() -> None:
    """Load authoritative warehouse sources."""


@warehouse_cli.command("load-codenet")
@click.option(
    "--problems",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--status-map",
    default="seeds/status_map.csv",
    show_default=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
)
@click.option(
    "--staging-dir",
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Parent of codenet/. Defaults to the STAGING_DIR environment variable.",
)
@click.option(
    "--manifests-dir",
    default="manifests",
    show_default=True,
    type=click.Path(file_okay=False, path_type=Path),
)
@click.option(
    "--spill-dir",
    default="/app/manifests/duckdb_tmp",
    show_default=True,
    type=click.Path(file_okay=False, path_type=Path),
)
@click.option("--memory-limit", default="512MB", show_default=True)
@click.option(
    "--threads", default=1, show_default=True, type=click.IntRange(min=1)
)
@click.option(
    "--batch-size",
    default=2000,
    show_default=True,
    type=click.IntRange(min=1),
)
@click.option("--dry-run", is_flag=True)
@with_appcontext
def load_codenet(
    problems: Path, status_map: Path, staging_dir: Path | None, manifests_dir: Path, spill_dir: Path,
    memory_limit: str, threads: int, batch_size: int, dry_run: bool,
) -> None:
    """Preflight complete problems, then upsert and reconcile."""
    try:
        git_sha = validate_git_sha(os.environ.get("INGEST_GIT_SHA"))
        if staging_dir is None:
            configured = os.environ.get("STAGING_DIR")
            if not configured:
                raise WarehouseInputError(
                    "STAGING_DIR or --staging-dir is required"
                )
            staging_dir = Path(configured)

        options = IngestOptions(
            staging_dir=staging_dir,
            problems=problems,
            status_map=status_map,
            manifests_dir=manifests_dir,
            spill_dir=spill_dir,
            git_sha=git_sha,
            memory_limit=memory_limit,
            threads=threads,
            batch_size=batch_size,
            dry_run=dry_run,
        )
        manifest = run_ingest(db.session, options)
    except Exception as error:
        raise click.ClickException(str(error)) from error

    if manifest["status"] == "partial":
        raise click.ClickException(
            "Ingest incomplete: blocked problems or reconciliation mismatch"
        )
    click.echo(
        f"WAREHOUSE {'DRY-RUN' if dry_run else 'LOAD'} PASS: "
        f"problems={len(manifest['problem_ids'])}; "
        f"status={manifest['status']}"
    )