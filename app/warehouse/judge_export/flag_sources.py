"""External flag-source adapters for J11 step 2 (read-only Parquet and CSV/JSONL)."""

from __future__ import annotations

import csv
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from pathlib import Path

import duckdb

from app.warehouse.judge_export.models import (
    FlagCoverageReport,
    FlagFileDigest,
    FlagSourceError,
    ProblemFlags,
    ProblemKey,
)

OPENR1_REQUIRED_COLUMNS = (
    "id",
    "aliases",
    "contest_id",
    "index",
    "interaction_format",
    "input_mode",
    "generated_checker",
)
STDIO_INPUT_MODES = frozenset({"stdio", "stdin"})
FILE_INPUT_MODES = frozenset({"file"})
KNOWN_INPUT_MODES = STDIO_INPUT_MODES | FILE_INPUT_MODES
FLAG_NAMES = ("interactive", "file_io", "generated_checker")
REQUIRED_FLAG_FILE_FIELDS = ("problem_id", *FLAG_NAMES)


def file_sha256(path: Path) -> str:
    """Compute hex SHA-256 checksum of `path` using bounded 1 MiB reads."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_nonempty_flag_text(value: object, column: str, key: str) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    raise FlagSourceError(
        f"open-r1 problem {key!r}: expected text or NULL for {column}, got {type(value).__name__}"
    )


def _union_find_groups(
    aliases_by_key: dict[str, Sequence[str] | None],
) -> dict[str, list[str]]:
    parent: dict[str, str] = {}

    def root(node: str) -> str:
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for key, aliases in aliases_by_key.items():
        root(key)
        for alias in aliases or ():
            if alias:
                parent[root(alias)] = root(key)

    groups: dict[str, list[str]] = defaultdict(list)
    for node in parent:
        groups[root(node)].append(node)
    return groups


def _read_openr1_shard(
    connection: duckdb.DuckDBPyConnection,
    path: Path,
    raw_flags: dict[str, tuple[bool, bool, bool]],
    aliases_by_key: dict[str, list[str]],
    input_mode_counts: Counter[str],
    unexpected_modes: set[str],
) -> None:
    relation = connection.read_parquet(str(path), hive_partitioning=False)
    missing = set(OPENR1_REQUIRED_COLUMNS) - set(relation.columns)
    if missing:
        raise FlagSourceError(
            f"{path}: missing required open-r1 columns {sorted(missing)}"
        )
    projected = ", ".join(f'"{name}"' for name in OPENR1_REQUIRED_COLUMNS)
    cursor = relation.project(projected).execute()
    while batch := cursor.fetchmany(2000):
        for values in batch:
            row = dict(zip(OPENR1_REQUIRED_COLUMNS, values, strict=True))
            key = row["id"]
            if not isinstance(key, str) or not key.strip():
                raise FlagSourceError(f"{path}: open-r1 problem row has empty id")
            if key in raw_flags:
                raise FlagSourceError(f"{path}: duplicate open-r1 problem id {key!r}")
            expected = f"{row['contest_id']}/{row['index']}"
            if key != expected:
                raise FlagSourceError(
                    f"{path}: problem key mismatch id={key!r} != {expected!r}"
                )
            raw_mode = row["input_mode"]
            mode_label = "<NULL>" if raw_mode is None else str(raw_mode)
            input_mode_counts[mode_label] += 1
            normalized_mode = (
                raw_mode.strip().lower() if isinstance(raw_mode, str) else ""
            )
            if normalized_mode not in KNOWN_INPUT_MODES:
                unexpected_modes.add(mode_label)
            raw_flags[key] = (
                _parse_nonempty_flag_text(
                    row["interaction_format"], "interaction_format", key
                ),
                normalized_mode in FILE_INPUT_MODES,
                _parse_nonempty_flag_text(
                    row["generated_checker"], "generated_checker", key
                ),
            )
            aliases_by_key[key] = [
                alias for alias in (row["aliases"] or []) if isinstance(alias, str) and alias
            ]


def _combine_openr1_alias_groups(
    raw_flags: dict[str, tuple[bool, bool, bool]],
    aliases_by_key: dict[str, list[str]],
) -> dict[str, tuple[bool, bool, bool]]:
    grouped: dict[str, tuple[bool, bool, bool]] = {}
    for members in _union_find_groups(aliases_by_key).values():
        present = [raw_flags[member] for member in members if member in raw_flags]
        combined = (
            any(flags[0] for flags in present),
            any(flags[1] for flags in present),
            any(flags[2] for flags in present),
        )
        for member in members:
            grouped[member] = combined
    return grouped


def load_openr1_raw_flags(
    raw_dir: Path,
) -> tuple[dict[str, tuple[bool, bool, bool]], list[FlagFileDigest]]:
    """Read open-r1 Parquet metadata and propagate flags across alias groups."""
    parquet_dir = raw_dir / "codeforces" / "data"
    files = sorted(parquet_dir.glob("*.parquet")) if parquet_dir.is_dir() else []
    if not files:
        raise FlagSourceError(
            f"Missing open-r1 raw Parquet files under {parquet_dir}"
        )
    digests = [FlagFileDigest(path=str(path), sha256=file_sha256(path)) for path in files]
    raw_flags: dict[str, tuple[bool, bool, bool]] = {}
    aliases_by_key: dict[str, list[str]] = {}
    input_mode_counts: Counter[str] = Counter()
    unexpected_modes: set[str] = set()

    with duckdb.connect(
        ":memory:", config={"threads": 1, "memory_limit": "512MB"}
    ) as connection:
        for path in files:
            _read_openr1_shard(
                connection,
                path,
                raw_flags,
                aliases_by_key,
                input_mode_counts,
                unexpected_modes,
            )

    if unexpected_modes:
        distinct_table = json.dumps(
            dict(sorted(input_mode_counts.items())), ensure_ascii=False, sort_keys=True
        )
        raise FlagSourceError(
            "Unexpected input_mode values in open-r1 raw "
            f"(expected stdio/stdin/file; unexpected={sorted(unexpected_modes)}). "
            f"Distinct input_mode counts: {distinct_table}"
        )

    return _combine_openr1_alias_groups(raw_flags, aliases_by_key), digests


def _strict_bool_from_csv(value: object, field_name: str, problem_id: str) -> bool:
    if not isinstance(value, str):
        raise FlagSourceError(f"{problem_id}: missing boolean CSV field {field_name}")
    normalized = value.strip().lower()
    if normalized == "true":
        return True
    if normalized == "false":
        return False
    raise FlagSourceError(
        f"{problem_id}: invalid boolean in {field_name}: {value!r} (expected true/false)"
    )


def _strict_bool_from_json(value: object, field_name: str, problem_id: str) -> bool:
    if isinstance(value, bool):
        return value
    raise FlagSourceError(
        f"{problem_id}: JSON field {field_name} must be boolean, got {value!r}"
    )


def _read_csv_flags(path: Path) -> dict[str, tuple[bool, bool, bool]]:
    result: dict[str, tuple[bool, bool, bool]] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not reader.fieldnames or not set(REQUIRED_FLAG_FILE_FIELDS).issubset(
            reader.fieldnames
        ):
            raise FlagSourceError(
                f"{path}: required columns are {', '.join(REQUIRED_FLAG_FILE_FIELDS)}"
            )
        for line_number, row in enumerate(reader, start=2):
            problem_id = (row.get("problem_id") or "").strip()
            if not problem_id:
                raise FlagSourceError(f"{path}:{line_number}: empty problem_id")
            if problem_id in result:
                raise FlagSourceError(
                    f"{path}:{line_number}: duplicate problem_id {problem_id!r}"
                )
            result[problem_id] = (
                _strict_bool_from_csv(row.get("interactive"), "interactive", problem_id),
                _strict_bool_from_csv(row.get("file_io"), "file_io", problem_id),
                _strict_bool_from_csv(
                    row.get("generated_checker"), "generated_checker", problem_id
                ),
            )
    return result


def _read_jsonl_flags(path: Path) -> dict[str, tuple[bool, bool, bool]]:
    result: dict[str, tuple[bool, bool, bool]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError as error:
                raise FlagSourceError(
                    f"{path}:{line_number}: invalid JSON: {error}"
                ) from error
            if not isinstance(row, dict) or not set(REQUIRED_FLAG_FILE_FIELDS).issubset(
                row
            ):
                raise FlagSourceError(
                    f"{path}:{line_number}: required JSON keys are {', '.join(REQUIRED_FLAG_FILE_FIELDS)}"
                )
            problem_id = row["problem_id"]
            if not isinstance(problem_id, str) or not problem_id.strip():
                raise FlagSourceError(f"{path}:{line_number}: invalid problem_id")
            if problem_id in result:
                raise FlagSourceError(
                    f"{path}:{line_number}: duplicate problem_id {problem_id!r}"
                )
            result[problem_id] = (
                _strict_bool_from_json(row["interactive"], "interactive", problem_id),
                _strict_bool_from_json(row["file_io"], "file_io", problem_id),
                _strict_bool_from_json(
                    row["generated_checker"], "generated_checker", problem_id
                ),
            )
    return result


def load_problem_flags_file(
    path: Path,
) -> tuple[dict[str, tuple[bool, bool, bool]], FlagFileDigest]:
    """Load explicit per-problem flags from `.csv` or `.jsonl` without guessing."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        flags = _read_csv_flags(path)
    elif suffix == ".jsonl":
        flags = _read_jsonl_flags(path)
    else:
        raise FlagSourceError(
            f"{path}: unsupported --problem-flags extension {suffix!r} (expected .csv or .jsonl)"
        )
    if not flags:
        raise FlagSourceError(f"{path}: problem flags file contains no rows")
    return flags, FlagFileDigest(path=str(path), sha256=file_sha256(path))


def _summarize_flags(
    resolved: dict[str, ProblemFlags],
    *,
    openr1_raw: Path | None,
    openr1_digests: list[FlagFileDigest],
    flags_file_digest: FlagFileDigest | None,
) -> FlagCoverageReport:
    by_flag: dict[str, dict[str, int]] = {}
    values = list(resolved.values())
    for name in FLAG_NAMES:
        true_count = sum(1 for item in values if getattr(item, name))
        by_flag[name] = {
            "true": true_count,
            "false": len(values) - true_count,
            "total": len(values),
        }
    by_source: dict[str, dict[str, int]] = {}
    for platform in sorted({item.source_platform for item in values}):
        subset = [item for item in values if item.source_platform == platform]
        by_source[platform] = {
            "problems": len(subset),
            "interactive": sum(1 for item in subset if item.interactive),
            "file_io": sum(1 for item in subset if item.file_io),
            "generated_checker": sum(1 for item in subset if item.generated_checker),
        }
    return FlagCoverageReport(
        openr1_raw_dir=str(openr1_raw) if openr1_raw is not None else None,
        openr1_files=openr1_digests,
        problem_flags_file=flags_file_digest,
        problems_in_scope=len(values),
        by_flag=by_flag,
        by_source=by_source,
    )


class CompositeProblemFlagProvider:
    """Resolve step-2 flags from open-r1 raw Parquet and/or explicit flags file."""

    def __init__(
        self,
        openr1_raw: Path | None = None,
        problem_flags: Path | None = None,
    ) -> None:
        self.openr1_raw = openr1_raw
        self.problem_flags = problem_flags

    def _resolve_problem(
        self,
        problem: ProblemKey,
        openr1_map: dict[str, tuple[bool, bool, bool]],
        file_map: dict[str, tuple[bool, bool, bool]],
    ) -> ProblemFlags | None:
        raw_entry = (
            openr1_map.get(problem.source_id)
            if problem.source_platform == "CODEFORCES" and self.openr1_raw is not None
            else None
        )
        file_entry = file_map.get(problem.problem_id)
        if raw_entry is not None and file_entry is not None and raw_entry != file_entry:
            raise FlagSourceError(
                f"Conflicting flags for {problem.problem_id}: "
                f"openr1_raw={raw_entry} != problem_flags={file_entry}"
            )
        chosen = raw_entry if raw_entry is not None else file_entry
        if chosen is None:
            return None
        return ProblemFlags(
            problem_id=problem.problem_id,
            source_platform=problem.source_platform,
            source_problem_id=problem.source_id,
            interactive=chosen[0],
            file_io=chosen[1],
            generated_checker=chosen[2],
            flag_source="openr1_raw" if raw_entry is not None else "problem_flags",
        )

    def resolve(
        self, problems: Sequence[ProblemKey]
    ) -> tuple[dict[str, ProblemFlags], FlagCoverageReport]:
        """Resolve step-2 flags for every problem in `problems`, failing closed on gaps."""
        if self.openr1_raw is None and self.problem_flags is None:
            raise FlagSourceError(
                "Missing step-2 flag sources for bulk export: Warehouse DB does not populate "
                "file_io or generated_checker flags; supply --openr1-raw and/or --problem-flags (E3)"
            )
        if not problems:
            return {}, FlagCoverageReport()
        openr1_map, openr1_digests = (
            load_openr1_raw_flags(self.openr1_raw)
            if self.openr1_raw is not None
            else ({}, [])
        )
        file_map, file_digest = (
            load_problem_flags_file(self.problem_flags)
            if self.problem_flags is not None
            else ({}, None)
        )
        resolved: dict[str, ProblemFlags] = {}
        uncovered: dict[str, list[str]] = defaultdict(list)
        for problem in problems:
            entry = self._resolve_problem(problem, openr1_map, file_map)
            if entry is None:
                uncovered[problem.source_platform].append(
                    f"{problem.problem_id} (sourceId={problem.source_id})"
                )
            else:
                resolved[problem.problem_id] = entry

        if uncovered:
            details = "; ".join(
                f"{platform} ({len(items)}): {', '.join(sorted(items)[:20])}"
                for platform, items in sorted(uncovered.items())
            )
            raise FlagSourceError(
                "Missing step-2 flags (interactive/file_io/generated_checker) for problems in scope: "
                f"{details}. Note: CodeNet problems have no machine-readable source flags and require "
                "confirmed --problem-flags before running --mode bulk."
            )

        return resolved, _summarize_flags(
            resolved,
            openr1_raw=self.openr1_raw,
            openr1_digests=openr1_digests,
            flags_file_digest=file_digest,
        )
