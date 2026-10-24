"""Read CodeNet staging in batches through a dedicated DuckDB connection."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb

SUPPORTED_LANGUAGES = ("C", "C++", "Java", "Python")


class CodenetStaging:
    """The caller owns connection lifetime and resource configuration."""

    def __init__(
        self,
        connection: duckdb.DuckDBPyConnection,
        directory: Path,
    ):
        self.connection = connection
        connection.read_parquet(
            str(directory / "submissions" / "*.parquet")
        ).create_view("codenet_submissions")
        connection.read_parquet(
            str(directory / "code" / "*.parquet")
        ).create_view("codenet_code")

    def prepare_problem(self, problem_id: str) -> None:
        """Number all dated attempts, including unsupported languages."""
        self.connection.execute(
            """
            CREATE OR REPLACE TEMP TABLE codenet_problem_attempts AS
            WITH dated AS (
                SELECT
                    *,
                    TRY(to_timestamp(TRY_CAST(date AS BIGINT)))
                        AS submitted_at,
                    count(*) OVER (
                        PARTITION BY submission_id, problem_id
                    ) AS metadata_count
                FROM codenet_submissions
                WHERE problem_id = ?
            )
            SELECT
                *,
                CASE
                    WHEN submitted_at IS NULL THEN NULL
                    ELSE row_number() OVER (
                        PARTITION BY user_id, problem_id
                        ORDER BY
                            submitted_at ASC NULLS LAST,
                            submission_id ASC
                    )
                END AS attempt_number
            FROM dated
            """,
            [problem_id],
        )

    def ignored_language_count(self) -> int:
        return self.connection.execute(
            """
            SELECT count(*)
            FROM codenet_problem_attempts
            WHERE language IS NULL
                OR language NOT IN ('C', 'C++', 'Java', 'Python')
            """
        ).fetchone()[0]

    def iter_submission_batches(
        self,
        problem_id: str,
        batch_size: int,
    ) -> Iterator[list[dict[str, Any]]]:
        """Stream supported submissions with code and conversion results."""
        if batch_size < 1:
            raise ValueError("batch_size must be at least 1")

        cursor = self.connection.execute(
            """
            WITH selected_code AS (
                SELECT
                    submission_id,
                    problem_id,
                    count(*) AS code_count,
                    CASE WHEN count(*) = 1 THEN max(code) END AS code,
                    CASE WHEN count(*) = 1
                        THEN max(decode_errors)
                    END AS decode_errors
                FROM codenet_code
                WHERE problem_id = ?
                GROUP BY submission_id, problem_id
            )
            SELECT
                m.*,
                coalesce(c.code_count, 0) AS code_count,
                c.code,
                c.decode_errors,
                TRY_CAST(m.cpu_time AS INTEGER) AS cpu_time_ms,
                TRY_CAST(m.memory AS INTEGER) AS memory_kb,
                TRY_CAST(m.code_size AS INTEGER) AS code_size_bytes
            FROM codenet_problem_attempts AS m
            LEFT JOIN selected_code AS c
                ON m.submission_id = c.submission_id
                AND m.problem_id = c.problem_id
            WHERE m.language IN ('C', 'C++', 'Java', 'Python')
            ORDER BY m.submission_id, m.user_id
            """,
            [problem_id],
        )
        columns = [description[0] for description in cursor.description]

        while rows := cursor.fetchmany(batch_size):
            yield [
                dict(zip(columns, row, strict=True))
                for row in rows
            ]