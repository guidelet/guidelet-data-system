"""Source boundary: read staging batches and normalize source records."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, Protocol

import duckdb

from app.models.types import Verdict
from app.warehouse.codenet_mapping import SubmissionMapping, map_submission
from app.warehouse.codenet_staging import CodenetStaging


class SourceAdapter(Protocol):
    """CodeNet today; the planned open-r1 adapter implements the same contract."""

    def prepare_problem(self, problem_id: str) -> None: ...
    def ignored_language_count(self) -> int: ...
    def iter_submission_batches(
        self, problem_id: str, batch_size: int,
    ) -> Iterator[list[dict[str, Any]]]: ...
    def normalize(self, row: dict[str, Any]) -> SubmissionMapping: ...


class CodeNetAdapter:
    def __init__(
        self, connection: duckdb.DuckDBPyConnection, directory: Path,
        status_map: dict[str, Verdict],
    ) -> None:
        self.reader = CodenetStaging(connection, directory)
        self.status_map = status_map

    def prepare_problem(self, problem_id: str) -> None:
        self.reader.prepare_problem(problem_id)

    def ignored_language_count(self) -> int:
        return self.reader.ignored_language_count()

    def iter_submission_batches(
        self, problem_id: str, batch_size: int,
    ) -> Iterator[list[dict[str, Any]]]:
        return self.reader.iter_submission_batches(problem_id, batch_size)

    def normalize(self, row: dict[str, Any]) -> SubmissionMapping:
        return map_submission(row, self.status_map)
