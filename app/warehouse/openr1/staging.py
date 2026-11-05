"""Read only the selected subsets, streaming Parquet batches through DuckDB."""

from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb

from app.warehouse.inputs import WarehouseInputError
from app.warehouse.openr1.mapping import code_column, map_problem, map_submission

SUBSETS = ("selected_accepted", "selected_incorrect")
PROBLEM_COLUMNS = (
    "id",
    "aliases",
    "contest_id",
    "index",
    "title",
    "description",
    "input_format",
    "output_format",
    "examples",
    "note",
    "rating",
    "time_limit",
    "memory_limit",
    "interaction_format",
)
SUBMISSION_COLUMNS = (
    "submission_id",
    "problem_id",
    "programmingLanguage",
    "verdict",
    "timeConsumedMillis",
    "memoryConsumedBytes",
    "passedTestCount",
)


def discover(raw: Path) -> dict[str, list[Path]]:
    groups = {"codeforces": sorted((raw / "codeforces" / "data").glob("*.parquet"))}
    groups.update(
        {
            subset: sorted((raw / "codeforces-submissions" / subset).glob("*.parquet"))
            for subset in SUBSETS
        }
    )
    for name, files in groups.items():
        if not files:
            raise WarehouseInputError(f"Missing Parquet files: {name}")
    return groups


class OpenR1Adapter:
    """SourceAdapter implementation; only this reader knows the raw schema."""

    def __init__(self, connection, files, languages, statuses):
        self.connection = connection
        self.files = files
        self.languages = languages
        self.statuses = statuses
        self.problems = {}
        self.aliases = {}
        self.interactive = set()
        self.current_problem = None
        self._read_problems()

    def _read_problems(self):
        rows = (
            self.connection.read_parquet(
                [str(p) for p in self.files["codeforces"]], hive_partitioning=False
            )
            .project(", ".join(f'"{name}"' for name in PROBLEM_COLUMNS))
            .fetchall()
        )
        sources = {}
        parent = {}

        def root(key):
            parent.setdefault(key, key)
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key

        for values in rows:
            row = dict(zip(PROBLEM_COLUMNS, values, strict=True))
            key = row["id"]
            if key in sources:
                raise WarehouseInputError(f"Duplicate problem id: {key}")
            if key != f"{row['contest_id']}/{row['index']}":
                raise WarehouseInputError(f"Problem key mismatch: {key}")
            sources[key] = row
            for alias in row["aliases"] or []:
                parent[root(alias)] = root(key)
            root(key)
        groups = {}
        for key in parent:
            groups.setdefault(root(key), []).append(key)
        for members in groups.values():
            # Prefer a real dataset row, then stable contest/index order.
            representative = min(key for key in members if key in sources)
            row = sources[representative]
            problem = map_problem(row)
            self.problems[problem["id"]] = problem
            for key in members:
                self.aliases[key] = problem["id"]
            if any(
                sources[key].get("interaction_format", "")
                for key in members
                if key in sources
            ):
                self.interactive.add(problem["id"])

    def prepare_problem(self, problem_id: str) -> None:
        self.current_problem = problem_id

    def ignored_language_count(self) -> int:
        return 0  # Unknown strings are explicitly rejected, never silently ignored.

    def iter_submission_batches(
        self, problem_id: str | None, batch_size: int
    ) -> Iterator[list[dict[str, Any]]]:
        for subset in SUBSETS:
            for path in self.files[subset]:
                relation = self.connection.read_parquet(
                    str(path), hive_partitioning=False
                )
                missing = set(SUBMISSION_COLUMNS) - set(relation.columns)
                if missing:
                    raise WarehouseInputError(
                        f"{path}: missing columns {sorted(missing)}"
                    )
                names = list(SUBMISSION_COLUMNS)
                field = code_column(relation.columns)
                names.append(field)
                names += [
                    name
                    for name in ("creationTimeSeconds",)
                    if name in relation.columns
                ]
                types = dict(zip(relation.columns, relation.types, strict=True))
                expressions = [
                    f'encode("{name}") AS "{name}"'
                    if name == field and str(types[name]) == "VARCHAR"
                    else f'"{name}"'
                    for name in names
                ]
                cursor = relation.project(", ".join(expressions)).execute()
                while values := cursor.fetchmany(batch_size):
                    batch = []
                    for item in values:
                        row = dict(zip(names, item, strict=True))
                        row["subset"] = subset
                        row["code_field"] = field
                        row["canonical_problem_id"] = self.aliases.get(
                            row["problem_id"]
                        )
                        if (
                            problem_id is None
                            or row["canonical_problem_id"] == problem_id
                        ):
                            batch.append(row)
                    if batch:
                        yield batch

    def normalize(self, row):
        return map_submission(row, self.languages, self.statuses)


def inventory(raw: Path):
    """Read-only VPS inventory; never inspect the default submissions subset."""
    files = discover(raw)
    with duckdb.connect() as connection:
        return [
            {
                "subset": subset,
                "path": str(path),
                "rows": connection.read_parquet(str(path)).count("*").fetchone()[0],
            }
            for subset, paths in files.items()
            for path in paths
        ]


def language_counts(raw: Path):
    """Count every raw language string across every file of each selected subset."""
    files = discover(raw)
    counts = Counter()
    with duckdb.connect() as connection:
        for subset in SUBSETS:
            for path in files[subset]:
                connection.read_parquet(str(path), hive_partitioning=False).create_view(
                    "language_inventory", replace=True
                )
                for language, count in connection.execute(
                    'SELECT "programmingLanguage", count(*) FROM language_inventory GROUP BY "programmingLanguage"'
                ).fetchall():
                    counts[(subset, language)] += count
    return [
        {
            "subset": subset,
            "programmingLanguage": language,
            "count": counts[(subset, language)],
        }
        for subset, language in sorted(counts, key=lambda key: (key[0], str(key[1])))
    ]
