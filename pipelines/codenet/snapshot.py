"""Build the immutable C-RL snapshot directly from CodeNet staging."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Any

import duckdb

from pipelines.codenet.options import SnapshotOptions
from pipelines.common.files import file_sha256
from pipelines.common.sql import literal as sql_string

LANGUAGES = {"C": "C", "C++": "CPP", "Java": "JAVA", "Python": "PYTHON"}


GROUPS = {
    "AC": "AC",
    "WA": "ERR",
    "RTE": "ERR",
    "OLE": "ERR",
    "TLE": "TLE_MLE",
    "MLE": "TLE_MLE",
    "CE": "CE",
}


SALT = "guidelet-rl-v1"


MEANINGFUL_SECONDS = 10


SESSION_SECONDS = 1800


class SnapshotError(ValueError):
    """Input violates the snapshot contract."""


class ProgressSQL:
    """Log every SQL execution before delegating to DuckDB."""

    def __init__(
        self, connection: duckdb.DuckDBPyConnection, started_at: float
    ) -> None:
        self.connection = connection
        self.started_at = started_at
        self.step_number = 0

    def _log(self, query: str, step: str | None) -> None:
        self.step_number += 1
        name = step or " ".join(query.split())[:160]
        elapsed = monotonic() - self.started_at
        print(
            f"RL SQL [{self.step_number:03}] elapsed={elapsed:.3f}s step={name}",
            file=sys.stderr,
            flush=True,
        )

    def execute(
        self, query: str, *args: Any, step: str | None = None, **kwargs: Any
    ) -> duckdb.DuckDBPyConnection:
        self._log(query, step)
        return self.connection.execute(query, *args, **kwargs)

    def executemany(
        self, query: str, *args: Any, **kwargs: Any
    ) -> duckdb.DuckDBPyConnection:
        self._log(query, None)
        return self.connection.executemany(query, *args, **kwargs)

    def create_function(self, *args: Any, **kwargs: Any) -> duckdb.DuckDBPyConnection:
        return self.connection.create_function(*args, **kwargs)

    def close(self) -> None:
        self.connection.close()


def code_hash(code: str | None) -> str | None:
    """Preserve indentation; normalize line endings and blank lines."""
    if code is None or code == "":
        return None
    lines = []
    for line in code.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.rstrip()
        if line or (lines and lines[-1]):
            lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def user_split(user_id: str) -> str:
    digest = hashlib.sha256((SALT + user_id).encode("utf-8")).hexdigest()
    bucket = int(digest[:8], 16) % 100
    if bucket < 80:
        return "train"
    if bucket < 90:
        return "val"
    return "test"


def read_csv(path: Path, columns: set[str]) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not columns.issubset(reader.fieldnames or []):
            raise SnapshotError(f"{path}: required columns={sorted(columns)}")
        return list(reader)


def reject_rows(
    connection: ProgressSQL,
    description: str,
    query: str,
) -> None:
    count = connection.execute(
        f"SELECT count(*) FROM ({query}) q", step=f"{description}: COUNT"
    ).fetchone()[0]
    if count:
        rows = connection.execute(
            f"{query} LIMIT 20", step=f"{description}: LIMIT 20"
        ).fetchall()
        raise SnapshotError(
            f"{description}: total={count}; first_20="
            + json.dumps(rows, ensure_ascii=False, default=str)
        )


def scalar(connection: ProgressSQL, query: str) -> int:
    return connection.execute(query).fetchone()[0]


def build_snapshot(
    staging_dir: Path,
    output_dir: Path,
    seeds_dir: Path,
    temp_directory: Path,
    git_sha: str,
    limit_problems: int | None = None,
    memory_limit: str = "512MB",
) -> dict:
    started_at = monotonic()
    if not re.fullmatch(r"[0-9a-fA-F]{40}", git_sha):
        raise SnapshotError("--git-sha must contain exactly 40 hex characters")
    if limit_problems is not None and limit_problems <= 0:
        raise SnapshotError("--limit-problems must be positive")
    if output_dir.exists():
        raise SnapshotError(f"Immutable output already exists: {output_dir}")

    submission_files = sorted((staging_dir / "submissions").glob("*.parquet"))
    code_files = sorted((staging_dir / "code").glob("*.parquet"))
    problem_file = staging_dir / "problem_list.parquet"
    status_file = seeds_dir / "status_map.csv"
    selected_file = seeds_dir / "selected_problems.csv"
    if not submission_files or not code_files:
        raise SnapshotError("Both submissions/*.parquet and code/*.parquet required")
    for path in (problem_file, status_file, selected_file):
        if not path.is_file():
            raise SnapshotError(f"Missing input: {path}")

    statuses = [
        row
        for row in read_csv(status_file, {"source", "status_raw", "verdict"})
        if row["source"] == "CODENET"
    ]
    selected = read_csv(selected_file, {"problem_id", "level_so_bo"})
    status_keys = [row["status_raw"] for row in statuses]
    selected_keys = [row["problem_id"] for row in selected]
    if not statuses or len(status_keys) != len(set(status_keys)):
        raise SnapshotError("CODENET status mapping is empty or has duplicate keys")
    if len(selected_keys) != len(set(selected_keys)):
        raise SnapshotError("selected_problems.csv has duplicate problem_id")
    for row in statuses:
        if not row["status_raw"] or row["verdict"] not in {*GROUPS, "IE"}:
            raise SnapshotError(f"Invalid CODENET mapping: {row}")
    for row in selected:
        if not row["problem_id"] or row["level_so_bo"] not in {"L1", "L2", "L3"}:
            raise SnapshotError(f"Invalid selected problem: {row}")

    temp_directory.mkdir(parents=True, exist_ok=True)
    output_dir.parent.mkdir(parents=True, exist_ok=True)
    connection = ProgressSQL(duckdb.connect(), started_at)
    try:
        _prepare_views(
            connection,
            memory_limit,
            temp_directory,
            statuses,
            selected,
            staging_dir,
            problem_file,
        )
        problem_ids = _select_problems(connection, limit_problems)
        excluded_ie, excluded_date = _scope_submissions(connection)
        _prepare_events(connection)
        _number_attempts(connection)
        _build_chains(connection)
        _attach_chains(connection)
        source_count, event_count, sources, grouped = _source_counts(
            connection,
            excluded_ie,
            excluded_date,
            submission_files,
            code_files,
            problem_file,
        )
        manifest = _manifest(
            connection,
            git_sha,
            staging_dir,
            seeds_dir,
            memory_limit,
            temp_directory,
            limit_problems,
            problem_ids,
            sources,
            status_file,
            selected_file,
            source_count,
            event_count,
            excluded_ie,
            excluded_date,
            grouped,
        )

        _publish(connection, output_dir, manifest)
        return manifest
    finally:
        connection.close()


def _prepare_views(
    connection: duckdb.DuckDBPyConnection,
    memory_limit: str,
    temp_directory: Path,
    statuses: list[dict[str, str]],
    selected: list[dict[str, str]],
    staging_dir: Path,
    problem_file: Path,
) -> None:
    connection.execute(f"SET memory_limit = {sql_string(memory_limit)}")
    connection.execute("SET preserve_insertion_order = false")
    connection.execute("SET threads = 1")
    connection.execute("SET TimeZone = 'UTC'")
    connection.execute(f"SET temp_directory = {sql_string(temp_directory.resolve())}")
    connection.create_function(
        "normalized_code_hash",
        code_hash,
        ["VARCHAR"],
        "VARCHAR",
        null_handling="special",
    )
    connection.create_function("learner_split", user_split, ["VARCHAR"], "VARCHAR")
    connection.execute("CREATE TABLE status_map(status_raw VARCHAR, verdict VARCHAR)")
    connection.executemany(
        "INSERT INTO status_map VALUES (?, ?)",
        [(row["status_raw"], row["verdict"]) for row in statuses],
    )
    connection.execute("CREATE TABLE levels(problem_id VARCHAR, problem_level VARCHAR)")
    if selected:
        connection.executemany(
            "INSERT INTO levels VALUES (?, ?)",
            [(row["problem_id"], row["level_so_bo"]) for row in selected],
        )
    connection.execute(
        f"""
        CREATE VIEW problem_source AS
        SELECT * FROM read_parquet({sql_string(problem_file.resolve())})
        """
    )
    connection.execute(
        f"""
        CREATE VIEW submission_source AS
        SELECT * FROM read_parquet(
            {sql_string((staging_dir / "submissions/*.parquet").resolve())}
        )
        """
    )
    connection.execute(
        f"""
        CREATE VIEW code_source AS
        SELECT * FROM read_parquet(
            {sql_string((staging_dir / "code/*.parquet").resolve())}
        )
        """
    )


def _select_problems(
    connection: duckdb.DuckDBPyConnection, limit_problems: int | None
) -> list[str]:
    reject_rows(
        connection,
        "Invalid submission key/date",
        """
        SELECT submission_id, user_id, problem_id, date
        FROM submission_source
        WHERE nullif(submission_id, '') IS NULL
           OR nullif(user_id, '') IS NULL
           OR nullif(problem_id, '') IS NULL
           OR nullif(date, '') IS NULL
        """,
    )
    reject_rows(
        connection,
        "Duplicate problem metadata",
        """
        SELECT id, count(*) AS n FROM problem_source
        GROUP BY id HAVING count(*) > 1
        """,
    )
    limit_sql = "" if limit_problems is None else f"LIMIT {limit_problems}"
    connection.execute(
        f"""
        CREATE TEMP TABLE scope AS
        SELECT id FROM problem_source
        WHERE dataset = 'AIZU'
        ORDER BY id
        {limit_sql}
        """
    )
    problem_ids = [
        row[0]
        for row in connection.execute("SELECT id FROM scope ORDER BY id").fetchall()
    ]
    return problem_ids


def _scope_submissions(connection: duckdb.DuckDBPyConnection) -> tuple[int, int]:
    connection.execute(
        """
        CREATE VIEW scoped AS
        SELECT s.*, nullif(m.verdict, '') AS verdict,
               try_cast(s.date AS BIGINT) AS epoch
        FROM submission_source s
        JOIN problem_source p ON p.id = s.problem_id
        JOIN scope q ON q.id = p.id
        LEFT JOIN status_map m ON m.status_raw = s.status
        WHERE p.dataset = 'AIZU'
          AND s.language IN ('C', 'C++', 'Java', 'Python')
        """
    )
    reject_rows(
        connection,
        "Unmapped status",
        """
        SELECT status, count(*) AS n FROM scoped
        WHERE verdict IS NULL GROUP BY status ORDER BY status
        """,
    )
    excluded_ie = scalar(connection, "SELECT count(*) FROM scoped WHERE verdict = 'IE'")
    excluded_date = scalar(
        connection,
        "SELECT count(*) FROM scoped WHERE verdict <> 'IE' AND epoch IS NULL",
    )
    connection.execute(
        """
        CREATE VIEW eligible AS
        SELECT * FROM scoped WHERE verdict <> 'IE' AND epoch IS NOT NULL
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE eligible_ids AS
        SELECT submission_id FROM eligible
        """
    )
    reject_rows(
        connection,
        "Duplicate eligible submission_id",
        """
        SELECT submission_id, count(*) AS n FROM eligible_ids
        GROUP BY submission_id HAVING count(*) > 1
        """,
    )
    return excluded_ie, excluded_date


def _prepare_events(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE scoped_code_ids AS
        SELECT c.submission_id
        FROM code_source c
        SEMI JOIN eligible_ids i ON i.submission_id = c.submission_id
        """
    )
    reject_rows(
        connection,
        "Multiple code rows for an eligible submission",
        """
        SELECT submission_id, count(*) AS n
        FROM scoped_code_ids
        GROUP BY submission_id HAVING count(*) > 1
        """,
    )
    connection.execute(
        """
        CREATE TEMP TABLE eligible_code_hashes AS
        SELECT c.submission_id,
            normalized_code_hash(nullif(c.code, '')) AS code_hash
        FROM code_source c
        SEMI JOIN eligible_ids i ON i.submission_id = c.submission_id
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE base AS
        SELECT
            e.submission_id, e.user_id, e.problem_id,
            to_timestamp(e.epoch) AS ts,
            CASE e.language
                WHEN 'C++' THEN 'CPP'
                WHEN 'Java' THEN 'JAVA'
                WHEN 'Python' THEN 'PYTHON'
                ELSE 'C'
            END AS language,
            e.verdict,
            CASE
                WHEN e.verdict = 'AC' THEN 'AC'
                WHEN e.verdict IN ('WA', 'RTE', 'OLE') THEN 'ERR'
                WHEN e.verdict IN ('TLE', 'MLE') THEN 'TLE_MLE'
                ELSE 'CE'
            END AS verdict_group,
            try_cast(split_part(e.accuracy, '/', 1) AS INTEGER) AS raw_passed,
            try_cast(split_part(e.accuracy, '/', 2) AS INTEGER) AS raw_total,
            regexp_full_match(
                coalesce(e.accuracy, ''), '[0-9]+/[0-9]+'
            ) AS accuracy_shape,
            try_cast(nullif(e.cpu_time, '') AS INTEGER) AS cpu_ms,
            try_cast(nullif(e.memory, '') AS INTEGER) AS mem_kb,
            try_cast(nullif(e.code_size, '') AS INTEGER) AS code_bytes,
            c.code_hash,
            l.problem_level
        FROM eligible e
        LEFT JOIN eligible_code_hashes c ON c.submission_id = e.submission_id
        LEFT JOIN levels l ON l.problem_id = e.problem_id
        """
    )


def _number_attempts(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(
        """
        CREATE TEMP TABLE ordered AS
        SELECT *,
            accuracy_shape AND raw_passed IS NOT NULL
                AND raw_total IS NOT NULL
                AND raw_total > 0 AND raw_passed <= raw_total AS accuracy_valid,
            row_number() OVER same_problem AS attempt_no,
            coalesce(
                count(*) FILTER (WHERE verdict = 'AC') OVER (
                    PARTITION BY user_id, problem_id
                    ORDER BY ts, submission_id
                    ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING
                ), 0
            ) > 0 AS solved_before,
            lag(code_hash) OVER same_problem AS previous_hash,
            date_diff(
                'second', lag(ts) OVER same_problem, ts
            ) AS dt_prev_same_problem_s,
            date_diff(
                'second',
                lag(ts) OVER (
                    PARTITION BY user_id ORDER BY ts, submission_id
                ), ts
            ) AS dt_prev_any_s
        FROM base
        WINDOW same_problem AS (
            PARTITION BY user_id, problem_id ORDER BY ts, submission_id
        )
        """
    )


def _build_chains(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute(
        f"""
        CREATE TEMP TABLE events AS
        SELECT
            submission_id, user_id, problem_id, ts, language,
            verdict, verdict_group,
            CASE WHEN accuracy_valid THEN raw_passed END AS passed,
            CASE WHEN accuracy_valid THEN raw_total END AS total,
            cpu_ms, mem_kb, code_bytes, code_hash, attempt_no,
            verdict = 'AC' AND NOT solved_before AS is_first_ac,
            solved_before, dt_prev_same_problem_s, dt_prev_any_s,
            NOT solved_before AND code_hash IS NOT NULL
                AND (
                    attempt_no = 1
                    OR (
                        previous_hash IS NOT NULL
                        AND code_hash <> previous_hash
                    )
                )
                AND (
                    attempt_no = 1
                    OR dt_prev_same_problem_s >= {MEANINGFUL_SECONDS}
                ) AS is_meaningful,
            sum(
                CASE WHEN dt_prev_any_s IS NULL
                          OR dt_prev_any_s > {SESSION_SECONDS}
                     THEN 1 ELSE 0 END
            ) OVER (
                PARTITION BY user_id ORDER BY ts, submission_id
                ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
            ) AS session_id,
            problem_level,
            learner_split(user_id) AS split
        FROM ordered
        """
    )


def _attach_chains(connection: duckdb.DuckDBPyConnection) -> None:
    reject_rows(
        connection,
        "User occurs in multiple splits",
        """
        SELECT user_id, count(DISTINCT split) AS n FROM events
        GROUP BY user_id HAVING count(DISTINCT split) > 1
        """,
    )
    connection.execute(
        """
        CREATE TEMP TABLE problems AS
        WITH statistics AS (
            SELECT problem_id,
                count(DISTINCT user_id) AS user_count,
                count(*) AS submission_count,
                count(*) FILTER (
                    WHERE attempt_no = 1 AND verdict = 'AC'
                )::DOUBLE / count(DISTINCT user_id) AS first_ac_rate
            FROM events GROUP BY problem_id
        )
        SELECT p.id AS problem_id,
            nullif(p.name, '') AS name,
            nullif(p.time_limit, '') AS time_limit,
            nullif(p.memory_limit, '') AS memory_limit,
            nullif(p.rating, '') AS rating,
            coalesce(s.user_count, 0)::BIGINT AS user_count,
            coalesce(s.submission_count, 0)::BIGINT AS submission_count,
            s.first_ac_rate
        FROM problem_source p
        JOIN scope q ON q.id = p.id
        LEFT JOIN statistics s ON s.problem_id = p.id
        """
    )


def _source_counts(
    connection: duckdb.DuckDBPyConnection,
    excluded_ie: int,
    excluded_date: int,
    submission_files: list[Path],
    code_files: list[Path],
    problem_file: Path,
) -> tuple[int, int, list[dict], list[tuple]]:
    source_count = scalar(connection, "SELECT count(*) FROM scoped")
    event_count = scalar(connection, "SELECT count(*) FROM events")
    if source_count != event_count + excluded_ie + excluded_date:
        raise SnapshotError("Reconciliation failed before output creation")

    sources = []
    for path in [*submission_files, *code_files, problem_file]:
        sources.append(
            {
                "path": str(path.resolve()),
                "sha256": file_sha256(path),
                "bytes": path.stat().st_size,
            }
        )
    grouped = connection.execute(
        """
        SELECT split, language, verdict_group, count(*) AS row_count
        FROM events GROUP BY split, language, verdict_group
        ORDER BY split, language, verdict_group
        """
    ).fetchall()
    return source_count, event_count, sources, grouped


def _manifest(
    connection: duckdb.DuckDBPyConnection,
    git_sha: str,
    staging_dir: Path,
    seeds_dir: Path,
    memory_limit: str,
    temp_directory: Path,
    limit_problems: int | None,
    problem_ids: list[str],
    sources: list[dict],
    status_file: Path,
    selected_file: Path,
    source_count: int,
    event_count: int,
    excluded_ie: int,
    excluded_date: int,
    grouped: list[tuple],
) -> dict:
    manifest = {
        "snapshot_version": "v1",
        "git_sha": git_sha.lower(),
        "created_at": datetime.now(UTC).isoformat(),
        "sources": sources,
        "status_map": {
            "path": str(status_file.resolve()),
            "sha256": file_sha256(status_file),
            "source": "CODENET",
        },
        "selected_problems": {
            "path": str(selected_file.resolve()),
            "sha256": file_sha256(selected_file),
        },
        "parameters": {
            "dataset": "AIZU",
            "languages": LANGUAGES,
            "meaningful_seconds": MEANINGFUL_SECONDS,
            "session_seconds": SESSION_SECONDS,
            "salt": SALT,
            "split_buckets": {"train": [0, 79], "val": [80, 89], "test": [90, 99]},
            "limit_problems": limit_problems,
            "problem_ids": problem_ids,
            "memory_limit": memory_limit,
            "threads": 1,
            "temp_directory": str(temp_directory.resolve()),
            "sequence_scope": "after_language_verdict_date_filters",
            "code_normalization": (
                "LF; rstrip each line; collapse blank lines; "
                "remove leading/trailing blank lines; SHA-256 UTF-8"
            ),
            "missing_previous_hash": "not meaningful unless first attempt",
            "session_numbering": "per user, starting at 1",
            "accuracy": "digits/digits; total > 0; passed <= total; INTEGER",
            "exclusion_precedence": ["IE", "invalid_date"],
            "output_order": ["user_id", "ts", "submission_id"],
        },
        "counts": {
            "source_aizu_four_languages": source_count,
            "events": event_count,
            "excluded": {"IE": excluded_ie, "invalid_date": excluded_date},
            "missing_code": scalar(
                connection,
                "SELECT count(*) FROM events WHERE code_hash IS NULL",
            ),
            "invalid_accuracy": scalar(
                connection,
                "SELECT count(*) FROM events WHERE passed IS NULL",
            ),
            "users": scalar(connection, "SELECT count(DISTINCT user_id) FROM events"),
            "user_problem_pairs": scalar(
                connection,
                """
                SELECT count(*) FROM (
                    SELECT DISTINCT user_id, problem_id FROM events
                ) q
                """,
            ),
            "by_split_language_verdict_group": [
                {
                    "split": split,
                    "language": language,
                    "verdict_group": group,
                    "rows": count,
                }
                for split, language, group, count in grouped
            ],
        },
        "reconciliation": {
            "equal": True,
            "source": source_count,
            "snapshot": event_count,
            "excluded": excluded_ie + excluded_date,
        },
    }
    return manifest


def _publish(
    connection: duckdb.DuckDBPyConnection, output_dir: Path, manifest: dict
) -> None:
    pending_dir = Path(
        tempfile.mkdtemp(
            prefix=f"{output_dir.name}.tmp-{os.getpid()}-",
            dir=output_dir.parent,
        )
    )
    try:
        events_dir = pending_dir / "events"
        events_dir.mkdir()
        connection.execute(
            f"""
            COPY (
                SELECT * FROM events ORDER BY user_id, ts, submission_id
            ) TO {sql_string(events_dir / "part-00000.parquet")}
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
            """
        )
        connection.execute(
            f"""
            COPY (SELECT * FROM problems ORDER BY problem_id)
            TO {sql_string(pending_dir / "problems.parquet")}
            (FORMAT PARQUET, COMPRESSION ZSTD, ROW_GROUP_SIZE 100000)
            """
        )
        manifest["outputs"] = [
            {
                "path": str(path.relative_to(pending_dir)),
                "sha256": file_sha256(path),
                "bytes": path.stat().st_size,
            }
            for path in [
                events_dir / "part-00000.parquet",
                pending_dir / "problems.parquet",
            ]
        ]
        (pending_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        if output_dir.exists():
            raise SnapshotError(f"Immutable output already exists: {output_dir}")
        os.rename(pending_dir, output_dir)
    finally:
        if pending_dir.exists():
            shutil.rmtree(pending_dir)


def run(args: SnapshotOptions) -> int:
    try:
        manifest = build_snapshot(
            args.staging_dir,
            args.output_dir,
            args.seeds_dir,
            args.temp_directory,
            args.git_sha,
            args.limit_problems,
            args.memory_limit,
        )
    except (SnapshotError, duckdb.Error, OSError) as error:
        print(f"RL SNAPSHOT FAIL: {error}", file=sys.stderr)
        return 1
    print(
        "RL SNAPSHOT PASS: "
        + json.dumps(manifest["counts"], ensure_ascii=False, sort_keys=True)
    )
    return 0
