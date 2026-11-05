"""Full preflight, bounded spool, then UnitOfWork batches and reconciliation."""

import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from app.warehouse.inputs import WarehouseInputError, read_status_map, validate_git_sha
from app.warehouse.openr1.mapping import read_language_map
from app.warehouse.openr1.options import OpenR1Options
from app.warehouse.openr1.repository import insert_batch, reconcile, validate_identities
from app.warehouse.openr1.serialization import (
    decode_submission,
    file_sha256,
    json_default,
    save_manifest,
)
from app.warehouse.openr1.staging import OpenR1Adapter, discover

MAX_SUBMISSIONS = 500_000
MAX_CODE_BYTES = 1_000_000_000


@dataclass
class OpenR1Context:
    session: object
    options: OpenR1Options
    adapter: OpenR1Adapter
    manifest: dict
    manifest_path: Path
    spool: Path
    rejected: Path
    hashes: dict
    groups: dict = field(default_factory=dict)
    problem_ids: set = field(default_factory=set)


def hashes(options, files):
    paths = [path for paths in files.values() for path in paths]
    paths += [options.language_map, options.status_map]
    if (options.raw_dir / "manifest.json").is_file():
        paths.append(options.raw_dir / "manifest.json")
    return {str(path): file_sha256(path) for path in paths}


def preflight_step(context):
    manifest, adapter = context.manifest, context.adapter
    rejected_counts = Counter()
    used_fields = Counter()
    unknown_languages = Counter()
    seen = set()
    with (
        context.spool.open("x", encoding="utf-8") as spool,
        context.rejected.open("x", encoding="utf-8") as rejected,
    ):
        for batch in adapter.iter_submission_batches(None, context.options.batch_size):
            ready = []
            for row in batch:
                manifest["source_rows"] += 1
                pid = row["canonical_problem_id"]
                result = adapter.normalize(row)
                reasons = list(result.reasons)
                if "unknown_language" in reasons:
                    unknown_languages[
                        (row["subset"], row.get("programmingLanguage"))
                    ] += 1
                if pid is None:
                    reasons.append("missing_problem")
                elif pid in adapter.interactive:
                    reasons.append("interactive_problem")
                if reasons:
                    manifest["rejected_rows"] += 1
                    rejected_counts.update(set(reasons))
                    rejected.write(
                        json.dumps(
                            {
                                "submission_id": row.get("submission_id"),
                                "subset": row["subset"],
                                "reasons": reasons,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
                    continue
                values = result.values
                if values["id"] in seen:
                    raise WarehouseInputError(
                        f"Duplicate submission across selected inputs: {values['id']}"
                    )
                seen.add(values["id"])
                context.problem_ids.add(pid)
                key = (
                    row["subset"],
                    values["originalLanguage"].value,
                    values["sourceStatusNorm"].value,
                )
                group = context.groups.setdefault(
                    key,
                    {
                        "subset": key[0],
                        "language": key[1],
                        "verdict": key[2],
                        "eligible_rows": 0,
                        "submission_ids": [],
                    },
                )
                group["eligible_rows"] += 1
                group["submission_ids"].append(values["id"])
                manifest["eligible_rows"] += 1
                manifest["code_bytes"] += values["codeSizeBytes"]
                used_fields[row["code_field"]] += 1
                if (
                    manifest["eligible_rows"] > MAX_SUBMISSIONS
                    or manifest["code_bytes"] > MAX_CODE_BYTES
                ):
                    raise WarehouseInputError(
                        f"D1.14 exceeded: submissions={manifest['eligible_rows']} code_bytes={manifest['code_bytes']}"
                    )
                ready.append(values)
            problems = [
                adapter.problems[key]
                for key in sorted({row["problemId"] for row in ready})
            ]
            validate_identities(context.session, problems, ready)
            for values in ready:
                spool.write(
                    json.dumps(values, default=json_default, ensure_ascii=False) + "\n"
                )
    manifest["rejected_by_reason"] = dict(rejected_counts)
    manifest["code_fields"] = dict(used_fields)
    manifest["problem_count"] = len(context.problem_ids)
    manifest["aliases"] = {
        key: pid
        for key, pid in sorted(adapter.aliases.items())
        if pid in context.problem_ids
    }
    manifest["groups"] = list(context.groups.values())
    manifest["unknown_languages"] = [
        {
            "subset": subset,
            "programmingLanguage": language,
            "count": unknown_languages[(subset, language)],
        }
        for subset, language in sorted(
            unknown_languages, key=lambda key: (key[0], str(key[1]))
        )
    ]
    print(
        f"PREFLIGHT submissions={manifest['eligible_rows']} code_bytes={manifest['code_bytes']} problems={manifest['problem_count']} rejected={manifest['rejected_rows']}"
    )
    if unknown_languages:
        print(
            "UNKNOWN_LANGUAGES "
            + json.dumps(manifest["unknown_languages"], ensure_ascii=False)
        )
        raise WarehouseInputError(
            f"unknown_language={sum(unknown_languages.values())}; update language_map.csv before loading"
        )
    if hashes(context.options, adapter.files) != context.hashes:
        raise WarehouseInputError(
            "Source files or mapping tables changed during preflight"
        )
    save_manifest(context.manifest_path, manifest)


def load_step(context):
    if context.options.dry_run:
        return
    with context.spool.open(encoding="utf-8") as stream:
        batch = []
        for line in stream:
            batch.append(decode_submission(json.loads(line)))
            if len(batch) == context.options.batch_size:
                _write_batch(context, batch)
                batch = []
        if batch:
            _write_batch(context, batch)
    reconcile(context.session, list(context.groups.values()))
    for group in context.groups.values():
        print(
            f"RECONCILE {group['subset']} | {group['language']} | {group['verdict']} | source={group['eligible_rows']} | warehouse={group['warehouse_rows']} | match={group['match']}"
        )
    if not all(group["match"] for group in context.groups.values()):
        raise WarehouseInputError("Warehouse reconciliation failed")


def _write_batch(context, batch):
    problems = [
        context.adapter.problems[pid]
        for pid in sorted({row["problemId"] for row in batch})
    ]
    insert_batch(context.session, problems, batch)
    context.manifest["committed_rows"] += len(batch)
    save_manifest(context.manifest_path, context.manifest)


def run_ingest(session, options: OpenR1Options):
    validate_git_sha(options.git_sha)
    if options.batch_size < 1:
        raise WarehouseInputError("batch_size must be positive")
    raw = options.raw_dir.resolve()
    for destination in (options.manifests_dir, options.spill_dir):
        if destination.resolve().is_relative_to(raw):
            raise WarehouseInputError("Outputs must be outside the raw tree")
    files = discover(options.raw_dir)
    input_hashes = hashes(options, files)
    languages = read_language_map(options.language_map)
    statuses = read_status_map(options.status_map, "CODEFORCES")
    started = datetime.now(UTC)
    timestamp = started.strftime("%Y%m%dT%H%M%S%fZ")
    options.manifests_dir.mkdir(parents=True, exist_ok=True)
    options.spill_dir.mkdir(parents=True, exist_ok=True)
    path = options.manifests_dir / f"warehouse_openr1_{timestamp}.json"
    rejected = path.with_name(path.stem + "_rejected.jsonl")
    manifest = {
        "source": "CODEFORCES",
        "raw_path": str(options.raw_dir),
        "git_sha": options.git_sha,
        "started_at": started.isoformat(),
        "finished_at": None,
        "status": "preflight",
        "licenses": ["ODC-By 4.0", "CC-BY-4.0"],
        "sha256": input_hashes,
        "source_rows": 0,
        "eligible_rows": 0,
        "rejected_rows": 0,
        "code_bytes": 0,
        "committed_rows": 0,
        "dry_run": options.dry_run,
        "batch_size": options.batch_size,
        "rejected_file": str(rejected),
        "manifest_path": str(path),
        "error": None,
    }
    save_manifest(path, manifest)
    try:
        with (
            tempfile.TemporaryDirectory(
                prefix="openr1_", dir=options.spill_dir
            ) as temporary,
            duckdb.connect(
                config={
                    "threads": 1,
                    "memory_limit": "512MB",
                    "temp_directory": str(Path(temporary) / "duckdb"),
                }
            ) as connection,
        ):
            adapter = OpenR1Adapter(connection, files, languages, statuses)
            context = OpenR1Context(
                session,
                options,
                adapter,
                manifest,
                path,
                Path(temporary) / "submissions.jsonl",
                rejected,
                input_hashes,
            )
            preflight_step(context)
            manifest["status"] = "dry_run" if options.dry_run else "loading"
            save_manifest(path, manifest)
            load_step(context)
            manifest["status"] = "dry_run" if options.dry_run else "complete"
    except BaseException as error:
        manifest["status"] = "failed"
        manifest["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        manifest["finished_at"] = datetime.now(UTC).isoformat()
        save_manifest(path, manifest)
        print(f"MANIFEST {path}")
    return manifest
