"""CodeNet warehouse CLI with preflight validation and batch transactions."""

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path

import click
import duckdb
from flask.cli import with_appcontext
from sqlalchemy import and_, func, or_

from app.codenet_mapping import LANGUAGES, map_submission
from app.codenet_staging import CodenetStaging
from app.codenet_upsert import upsert_batch
from app.extensions import db
from app.models.types import Language, License, SourcePlatform, Verdict
from app.models.warehouse import Learner, Problem, Submission
from app.warehouse_inputs import (
    WarehouseInputError,
    read_problem_ids,
    read_status_map,
    validate_git_sha,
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
    selected_problems: Path
    manifests_dir: Path
    spill_dir: Path
    git_sha: str
    memory_limit: str = "512MB"
    threads: int = 1
    batch_size: int = 2000
    dry_run: bool = False


def json_default(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def save_manifest(path, manifest):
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


def group_counts(record, language, status):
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


def read_problem(connection, session, problem_id):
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

    with session.begin():
        existing = session.execute(
            db.select(
                Problem.id,
                Problem.sourcePlatform,
                Problem.sourceId,
            ).where(or_(
                Problem.id == problem["id"],
                and_(
                    Problem.sourcePlatform == SourcePlatform.CODENET,
                    Problem.sourceId == problem_id,
                ),
            ))
        ).all()
    for row in existing:
        if (
            row.id != problem["id"]
            or row.sourcePlatform != SourcePlatform.CODENET
            or row.sourceId != problem_id
        ):
            return None, "problem_identity_conflict"
    return problem, None


def identity_conflicts(session, values):
    """Check both primary and natural keys before any batch is written."""
    conflicts = set()
    if not values:
        return conflicts

    learners = {
        row["learnerId"]: row["learnerId"].removeprefix("codenet:")
        for row in values
    }
    submissions = {row["id"]: row for row in values}
    source_ids = [row["sourceSubmissionId"] for row in values]

    with session.begin():
        existing_learners = session.execute(
            db.select(
                Learner.id,
                Learner.source,
                Learner.sourceUserId,
            ).where(or_(
                Learner.id.in_(list(learners)),
                and_(
                    Learner.source == SourcePlatform.CODENET,
                    Learner.sourceUserId.in_(list(learners.values())),
                ),
            ))
        ).all()
        existing_submissions = session.execute(
            db.select(
                Submission.id,
                Submission.source,
                Submission.sourceSubmissionId,
                Submission.learnerId,
                Submission.problemId,
            ).where(or_(
                Submission.id.in_(list(submissions)),
                and_(
                    Submission.source == SourcePlatform.CODENET,
                    Submission.sourceSubmissionId.in_(source_ids),
                ),
            ))
        ).all()

    bad_learners = set()
    for existing in existing_learners:
        expected_id = "codenet:" + existing.sourceUserId
        if (
            existing.source != SourcePlatform.CODENET
            or existing.id != expected_id
            or (
                existing.id in learners
                and existing.sourceUserId != learners[existing.id]
            )
        ):
            if existing.id in learners:
                bad_learners.add(existing.id)
            if expected_id in learners:
                bad_learners.add(expected_id)

    for row in values:
        if row["learnerId"] in bad_learners:
            conflicts.add(row["id"])

    for existing in existing_submissions:
        candidates = {
            existing.id,
            "codenet:" + existing.sourceSubmissionId,
        }
        for candidate in candidates.intersection(submissions):
            expected = submissions[candidate]
            if (
                existing.id != expected["id"]
                or existing.source != expected["source"]
                or existing.sourceSubmissionId
                != expected["sourceSubmissionId"]
                or existing.learnerId != expected["learnerId"]
                or existing.problemId != expected["problemId"]
            ):
                conflicts.add(candidate)
    return conflicts


def prepare_problem(
    connection, session, reader, problem_id, spool_path,
    rejected_stream, options,
):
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
        "ignored_language_rows": 0,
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
                    result = map_submission(row, options._status_mapping)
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

    source_rows = sum(
        group["source_rows"] for group in record["counts"]
    )
    rejected_rows = sum(
        group["rejected_rows"] for group in record["counts"]
    )
    blocked = bool(problem_error) or rejected_rows * 100 > source_rows
    record["status"] = "blocked" if blocked else "ready"
    click.echo(
        f"PREFLIGHT {problem_id}: source={source_rows}, "
        f"rejected={rejected_rows}, "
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


def decode_submission(values):
    values["source"] = SourcePlatform(values["source"])
    values["originalLanguage"] = Language(values["originalLanguage"])
    values["sourceStatusNorm"] = Verdict(values["sourceStatusNorm"])
    if values["submittedAt"] is not None:
        values["submittedAt"] = datetime.fromisoformat(
            values["submittedAt"]
        )
    return values


def load_spool(
    session, problem, record, spool_path, options, checkpoint,
):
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
    wrote_batch = False
    with spool_path.open(encoding="utf-8") as stream:
        for line in stream:
            batch.append(decode_submission(json.loads(line)))
            if len(batch) == options.batch_size:
                write_batch(batch)
                wrote_batch = True
                batch = []
    if batch:
        write_batch(batch)
    elif not wrote_batch:
        write_batch([])


def reconcile(session, record, dry_run):
    with session.begin():
        rows = session.execute(
            db.select(
                Submission.originalLanguage,
                Submission.sourceStatus,
                func.count().label("row_count"),
            ).where(
                Submission.source == SourcePlatform.CODENET,
                Submission.problemId
                == "codenet-" + record["problem_id"],
            ).group_by(
                Submission.originalLanguage,
                Submission.sourceStatus,
            )
        ).all()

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


def run_ingest(session, options):
    validate_git_sha(options.git_sha)
    problem_ids = read_problem_ids(options.problems)
    status_mapping = read_status_map(options.status_map)
    hashes = {
        "status_map.csv": file_sha256(options.status_map),
        "selected_problems.csv": file_sha256(options.selected_problems),
        "problems_csv": file_sha256(options.problems),
    }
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
            "selected_problems": str(options.selected_problems),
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
            reader = CodenetStaging(connection, staging)
            connection.read_parquet(
                str(staging / "problem_list.parquet")
            ).create_view("codenet_problem_list")
            connection.read_parquet(
                str(staging / "descriptions.parquet")
            ).create_view("codenet_descriptions")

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

            prepared = []
            object.__setattr__(
                options, "_status_mapping", status_mapping
            )
            for index, problem_id in enumerate(problem_ids):
                spool_path = Path(temporary) / f"problem_{index}.jsonl"
                problem, record = prepare_problem(
                    connection,
                    session,
                    reader,
                    problem_id,
                    spool_path,
                    rejected_stream,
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
            current_hashes = {
                "status_map.csv": file_sha256(options.status_map),
                "selected_problems.csv": file_sha256(
                    options.selected_problems
                ),
                "problems_csv": file_sha256(options.problems),
            }
            if current_hashes != hashes:
                raise WarehouseInputError(
                    "Input CSV changed during preflight; no data loaded"
                )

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
def warehouse_cli():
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
    problems, status_map, staging_dir, manifests_dir, spill_dir,
    memory_limit, threads, batch_size, dry_run,
):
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
            selected_problems=Path("seeds/selected_problems.csv"),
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