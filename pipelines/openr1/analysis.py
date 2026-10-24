"""Read-only open-r1 EDA: M1-M5, without PostgreSQL or executing submissions.

Outputs:
    summary.json, report.md, rating_hist.csv, tags.csv, language_map.csv,
    funnel.csv, title_overlap.csv.

Example:
    python eda.py /srv/guidelet/lake/raw/open-r1/2026-10-15 \
        -o /srv/guidelet/reports/openr1-eda \
        --codenet-problems /srv/guidelet/staging/codenet/problem_list.parquet \
        --git-sha <40-hex-sha> --threads 1 --memory-limit 1GB \
        --temp-directory /srv/guidelet/tmp/openr1-eda

Exit codes: 0 = completed; 1 = invalid input or execution failure.
Only aggregate values, problem IDs and titles are exported.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import platform
import re
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path
from time import monotonic

import duckdb

from pipelines.common.sql import literal
from pipelines.openr1.options import AnalysisOptions

SCRIPT_VERSION = "1.0.0"


REPOS = (
    "open-r1/codeforces",
    "open-r1/codeforces-submissions",
    "open-r1/codeforces-cots",
)


FAMILIES = ("C", "C++", "Java", "Python", "khác")


LOG = logging.getLogger("openr1_eda")


TZ = dt.timezone(dt.timedelta(hours=7))


class EDAError(ValueError):
    """Invalid input; source files must never be repaired automatically."""


def language_family(value: str | None) -> str:
    value = (value or "").strip().lower()
    if "c#" in value:
        return "khác"
    if "python" in value or "pypy" in value:
        return "Python"
    if "c++" in value or "clang++" in value:
        return "C++"
    if re.match(r"java(?:\b|\d)", value):
        return "Java"
    if re.match(r"(?:gnu\s+)?c(?:\b|\d)", value) or re.match(
        r"(?:gcc|clang)(?:\b|\d)", value
    ):
        return "C"
    return "khác"


def normalize_title(value: str | None) -> str:
    text = (value or "").lower()
    text = "".join(
        " " if unicodedata.category(char).startswith("P") else char for char in text
    )
    return " ".join(text.split())


def fraction(numerator: int, denominator: int) -> dict:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "percentage": round(100 * numerator / denominator, 4) if denominator else None,
    }


def write_csv(path: Path, rows: list[dict], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def alias_group_count(rows: list[dict]) -> int:
    parent: dict[str, str] = {}

    def find(value: str) -> str:
        parent.setdefault(value, value)
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    for row in rows:
        base = row["id"]
        if not base:
            continue
        for alias in row["aliases"] or []:
            if alias:
                left, right = find(base), find(alias)
                parent[right] = left
    sizes: dict[str, int] = defaultdict(int)
    for value in parent:
        sizes[find(value)] += 1
    return sum(size >= 2 for size in sizes.values())


def max_rss_bytes() -> int | None:
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(usage if sys.platform == "darwin" else usage * 1024)
    except (ImportError, AttributeError):
        return None


def markdown_report(summary: dict) -> str:
    lines = [
        "# open-r1 EDA",
        "",
        "Chỉ thống kê; không quyết định bộ lọc hoặc ánh xạ warehouse.",
        "",
        "Các tỷ lệ có numerator, denominator và percentage; "
        "mẫu số bằng 0 có percentage = null.",
        "",
        "Rating band 200: [band_start, band_start + 200). "
        "Rating band 100: [band_start, band_start + 100).",
        "",
        "rating thiếu luôn có dòng riêng. "
        "Độ dài tính bằng ký tự, dùng phân vị chính xác quantile_cont; "
        "giá trị NULL không tham gia thống kê độ dài.",
        "",
        "Trùng tiêu đề chỉ là trùng tiêu đề đã chuẩn hóa, không kết luận trùng đề.",
        "",
    ]

    def cell(value: object) -> str:
        if value is None:
            return "null"
        if isinstance(value, (dict, list)):
            value = json.dumps(value, ensure_ascii=False)
        return str(value).replace("|", r"\|").replace("\n", " ")

    def render(value: object, level: int) -> None:
        if isinstance(value, dict):
            scalars = {
                key: item
                for key, item in value.items()
                if not isinstance(item, (dict, list))
            }
            if scalars:
                lines.extend(["| Metric | Value |", "|---|---|"])
                lines.extend(
                    f"| {cell(key)} | {cell(item)} |" for key, item in scalars.items()
                )
                lines.append("")
            for key, item in value.items():
                if isinstance(item, (dict, list)):
                    lines.extend([f"{'#' * min(level, 6)} {key}", ""])
                    render(item, level + 1)
        elif isinstance(value, list):
            if not value:
                lines.extend(["Không có dòng.", ""])
            elif all(isinstance(item, dict) for item in value):
                fields = list(dict.fromkeys(key for row in value for key in row))
                lines.append("| " + " | ".join(map(cell, fields)) + " |")
                lines.append("| " + " | ".join("---" for _ in fields) + " |")
                for row in value:
                    lines.append(
                        "| "
                        + " | ".join(cell(row.get(field)) for field in fields)
                        + " |"
                    )
                lines.append("")
            else:
                lines.extend([cell(value), ""])
        else:
            lines.extend([cell(value), ""])

    render(summary, 2)
    return "\n".join(lines) + "\n"


class EDA:
    def __init__(self, connection, started: float):
        self.con = connection
        self.started = started

    def rows(self, name: str, sql: str) -> list[dict]:
        LOG.info("[%.1fs] %s", monotonic() - self.started, name)
        cursor = self.con.execute(sql)
        names = [column[0] for column in cursor.description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    def execute(self, name: str, sql: str) -> None:
        LOG.info("[%.1fs] %s", monotonic() - self.started, name)
        self.con.execute(sql)

    def scalar(self, name: str, sql: str) -> int:
        return next(iter(self.rows(name, sql)[0].values()))

    def distribution(self, name: str, table: str, expression: str) -> list[dict]:
        rows = self.rows(
            name,
            f"""
            SELECT {expression} AS value, count(*) AS numerator
            FROM {table}
            GROUP BY 1 ORDER BY 1 NULLS LAST
            """,
        )
        total = sum(row["numerator"] for row in rows)
        return [
            {"value": row["value"], **fraction(row["numerator"], total)} for row in rows
        ]

    def stats(self, name: str, table: str, expression: str) -> dict:
        return self.rows(
            name,
            f"""
            SELECT count(*) AS rows,
                   count({expression}) AS nonnull_values,
                   min({expression}) AS min,
                   quantile_cont({expression}, 0.5) AS median,
                   quantile_cont({expression}, 0.9) AS p90,
                   max({expression}) AS max
            FROM {table}
            """,
        )[0]

    def view(self, name: str, files: list[Path], columns: list[str]) -> None:
        if not files:
            raise EDAError(f"Không có Parquet cho {name}")
        file_sql = "[" + ", ".join(literal(path) for path in files) + "]"
        self.execute(
            f"view {name}",
            f"""
            CREATE TEMP VIEW {name} AS
            SELECT {", ".join(columns)}
            FROM read_parquet({file_sql}, hive_partitioning=false)
            """,
        )

    def reject_problem_keys(self, table: str) -> None:
        invalid = self.rows(
            f"validate keys {table}",
            f"""
            SELECT id, count(*) AS rows
            FROM {table}
            GROUP BY id
            HAVING nullif(trim(id), '') IS NULL OR count(*) > 1
            """,
        )
        if invalid:
            raise EDAError(
                f"Khóa đề thiếu/trùng trong {table}: "
                + json.dumps(invalid, ensure_ascii=False)
            )

    def rating_coverage(self, source: str) -> list[dict]:
        rows = self.rows(
            f"Python AC by rating: {source}",
            f"""
            SELECT CAST(floor(p.rating / 200.0) * 200 AS BIGINT) AS band_start,
                   count(*) AS denominator,
                   count(*) FILTER (
                       WHERE EXISTS (
                           SELECT 1 FROM {source} s
                           WHERE s.problem_id = p.id
                             AND s.family = 'Python' AND s.verdict = 'OK'
                       )
                   ) AS numerator
            FROM problems p
            GROUP BY 1 ORDER BY 1 NULLS LAST
            """,
        )
        if not any(row["band_start"] is None for row in rows):
            rows.append({"band_start": None, "numerator": 0, "denominator": 0})
        return [
            {
                "band_start": row["band_start"],
                "band": "rating thiếu"
                if row["band_start"] is None
                else f"{row['band_start']}-{row['band_start'] + 199}",
                **fraction(row["numerator"], row["denominator"]),
            }
            for row in rows
        ]

    def problem_metrics(self, table: str) -> dict:
        count = self.scalar(f"{table}: count", f"SELECT count(*) FROM {table}")
        base = self.rows(
            f"{table}: coverage",
            f"""
            SELECT count(rating) AS with_rating,
                   count(*) FILTER (
                       WHERE nullif(trim(editorial), '') IS NOT NULL
                   ) AS with_editorial,
                   count(*) FILTER (
                       WHERE nullif(trim(interaction_format), '') IS NOT NULL
                   ) AS interactive,
                   count(*) FILTER (
                       WHERE coalesce(array_length(aliases), 0) > 0
                   ) AS with_alias,
                   count(*) FILTER (
                       WHERE nullif(trim(generated_checker), '') IS NOT NULL
                   ) AS with_checker,
                   count(*) FILTER (WHERE executable IS TRUE) AS executable_true
            FROM {table}
            """,
        )[0]
        hist = self.rows(
            f"{table}: rating histogram",
            f"""
            SELECT CAST(floor(rating / 100.0) * 100 AS BIGINT) AS band_start,
                   count(*) AS numerator
            FROM {table}
            GROUP BY 1 ORDER BY 1 NULLS LAST
            """,
        )
        bins = {row["band_start"]: row["numerator"] for row in hist}
        rating_hist = [
            {
                "band_start": band,
                "band": "rating thiếu" if band is None else f"{band}-{band + 99}",
                **fraction(bins.get(band, 0), count),
            }
            for band in sorted(set(range(800, 3501, 100)) | (set(bins) - {None}))
        ]
        rating_hist.append(
            {
                "band_start": None,
                "band": "rating thiếu",
                **fraction(bins.get(None, 0), count),
            }
        )
        editorial = self.rows(
            f"{table}: editorial by rating",
            f"""
            SELECT CAST(floor(rating / 200.0) * 200 AS BIGINT) AS band_start,
                   count(*) AS denominator,
                   count(*) FILTER (
                       WHERE nullif(trim(editorial), '') IS NOT NULL
                   ) AS numerator
            FROM {table}
            GROUP BY 1 ORDER BY 1 NULLS LAST
            """,
        )
        if not any(row["band_start"] is None for row in editorial):
            editorial.append({"band_start": None, "numerator": 0, "denominator": 0})
        editorial = [
            {
                "band_start": row["band_start"],
                "band": "rating thiếu"
                if row["band_start"] is None
                else f"{row['band_start']}-{row['band_start'] + 199}",
                **fraction(row["numerator"], row["denominator"]),
            }
            for row in editorial
        ]
        tags = self.rows(
            f"{table}: tags",
            f"""
            SELECT tag, count(DISTINCT id) AS numerator
            FROM (
                SELECT id, unnest(tags) AS tag FROM {table}
            )
            GROUP BY tag ORDER BY numerator DESC, tag NULLS LAST
            """,
        )
        tags = [
            {"tag": row["tag"], **fraction(row["numerator"], count)} for row in tags
        ]
        aliases = self.rows(f"{table}: alias graph", f"SELECT id, aliases FROM {table}")
        return {
            "rows": count,
            "with_rating": fraction(base["with_rating"], count),
            "without_rating": fraction(count - base["with_rating"], count),
            "rating_histogram_100": rating_hist,
            "rating_statistics": self.stats(table, table, "rating"),
            "tags": tags,
            "top_40_tags": tags[:40],
            "tags_per_problem": self.distribution(
                table, table, "coalesce(array_length(tags), 0)"
            ),
            "editorial": fraction(base["with_editorial"], count),
            "editorial_by_rating_200": editorial,
            "contest_type": self.distribution(table, table, "contest_type"),
            "contest_start_year": self.distribution(table, table, "contest_start_year"),
            "interactive": fraction(base["interactive"], count),
            "with_alias": fraction(base["with_alias"], count),
            "alias_groups": alias_group_count(aliases),
            "alias_group_definition": (
                "Connected components of id-alias links with >=2 distinct IDs"
            ),
            "time_limit": self.distribution(table, table, "time_limit"),
            "memory_limit": self.distribution(table, table, "memory_limit"),
            "with_checker": fraction(base["with_checker"], count),
            "executable_true": fraction(base["executable_true"], count),
        }

    def selected_metrics(self, table: str) -> dict:
        result = self.rows(
            f"{table}: rows and problems",
            f"""
            SELECT count(*) AS rows, count(DISTINCT problem_id) AS problems
            FROM {table}
            """,
        )[0]
        result["rows_per_problem"] = self.stats(
            table,
            f"(SELECT problem_id, count(*) AS n FROM {table} GROUP BY 1)",
            "n",
        )
        result["languages"] = self.distribution(table, table, "family")
        result["verdicts"] = self.distribution(table, table, "verdict")
        result["code_length_characters"] = self.rows(
            f"{table}: source length by family",
            f"""
            SELECT family, count(*) AS rows,
                   count(code_length) AS nonnull_values,
                   min(code_length) AS min,
                   quantile_cont(code_length, 0.5) AS median,
                   quantile_cont(code_length, 0.9) AS p90,
                   max(code_length) AS max
            FROM {table} GROUP BY family ORDER BY family
            """,
        )
        return result

    def unmatched(self, table: str, key: str) -> dict:
        total = self.scalar(table, f"SELECT count(*) FROM {table}")
        matched = self.scalar(
            f"{table}: matched rows",
            f"""
            SELECT count(*) FROM {table} s
            WHERE EXISTS (SELECT 1 FROM problems p WHERE p.id = s.{key})
            """,
        )
        examples = self.rows(
            f"{table}: unmatched examples",
            f"""
            SELECT DISTINCT s.{key} AS problem_id
            FROM {table} s
            WHERE NOT EXISTS (SELECT 1 FROM problems p WHERE p.id = s.{key})
            ORDER BY problem_id NULLS FIRST LIMIT 10
            """,
        )
        distinct = self.scalar(
            f"{table}: unmatched distinct keys",
            f"""
            SELECT count(*) FROM (
                SELECT DISTINCT s.{key}
                FROM {table} s
                WHERE NOT EXISTS (SELECT 1 FROM problems p WHERE p.id = s.{key})
            )
            """,
        )
        return {
            "join": f"{table}.{key} = codeforces/data.id",
            "matched_rows": fraction(matched, total),
            "unmatched_rows": fraction(total - matched, total),
            "unmatched_distinct_keys_including_null": distinct,
            "examples": examples,
        }


def load_manifest(path: Path) -> dict:
    if not path.is_file():
        raise EDAError(f"Thiếu manifest: {path}")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    revisions = {}
    for repo in manifest.get("repos", []):
        name = repo.get("repo")
        if name not in REPOS:
            continue
        revision = repo.get("revision", "")
        if name in revisions or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
            raise EDAError(f"Repo trùng hoặc revision không hợp lệ: {name}")
        revisions[name] = revision
    if set(revisions) != set(REPOS):
        raise EDAError(f"Thiếu revision repo: {sorted(set(REPOS) - set(revisions))}")
    for field in ("accessed_at", "license_note"):
        if not isinstance(manifest.get(field), str):
            raise EDAError(f"Manifest thiếu chuỗi {field}")
    return {
        "revisions": revisions,
        "accessed_at": manifest["accessed_at"],
        "license_note": manifest["license_note"],
    }


def build_eda(args: AnalysisOptions, temp_directory: Path) -> dict:
    started = monotonic()
    raw = args.raw_dir.resolve()
    out = args.output.resolve()
    if not raw.is_dir():
        raise EDAError(f"Thiếu thư mục đầu vào: {raw}")
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise EDAError(f"--output phải chưa tồn tại hoặc rỗng: {out}")
    if not args.codenet_problems.is_file():
        raise EDAError(f"Thiếu CodeNet problem_list: {args.codenet_problems}")
    if args.threads < 1:
        raise EDAError("--threads phải >= 1")
    if not re.fullmatch(r"[0-9a-fA-F]{40}", args.git_sha):
        raise EDAError("--git-sha phải gồm đúng 40 ký tự hex")
    source_manifest = load_manifest(raw / "manifest.json")
    temp_directory.mkdir(parents=True, exist_ok=True)

    with duckdb.connect() as connection:
        eda, scopes = _prepare_views(args, connection, started, temp_directory, raw)

        language_map = _map_languages(eda, connection)

        m1 = _problem_metrics(eda, scopes)

        m2 = _accepted_metrics(eda, language_map)

        m3 = _incorrect_metrics(eda)

        comparison = _compare_python_sources(eda, m2, m3)

        m4, cot_matches = _cot_metrics(raw, eda)

        funnel = _funnel(eda)

        overlap = _title_overlap(eda, args)
        m5 = _overlap_metrics(eda, cot_matches, comparison, funnel, overlap, m1)

        summary = _summary(
            args, raw, out, temp_directory, source_manifest, m1, m2, m3, m4, m5
        )

    _write_tables(out, m1, language_map, funnel, overlap)
    summary["duration_seconds"] = round(monotonic() - started, 3)
    summary["max_rss_bytes"] = max_rss_bytes()
    summary["max_rss_scope"] = (
        "process high-water mark at summary generation; "
        "/usr/bin/time -v is final acceptance evidence"
    )
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (out / "report.md").write_text(markdown_report(summary), encoding="utf-8")
    LOG.info(
        "EDA complete; duration_seconds=%.3f; max_rss_bytes=%s; output=%s",
        summary["duration_seconds"],
        summary["max_rss_bytes"],
        out,
    )
    return summary


def _prepare_views(
    args: AnalysisOptions,
    connection: duckdb.DuckDBPyConnection,
    started: float,
    temp_directory: Path,
    raw: Path,
) -> tuple[EDA, dict[str, str]]:
    eda = EDA(connection, started)
    eda.execute("threads", f"SET threads = {args.threads}")
    eda.execute("memory limit", f"SET memory_limit = {literal(args.memory_limit)}")
    eda.execute("insertion order", "SET preserve_insertion_order = false")
    eda.execute("timezone", "SET TimeZone = 'UTC'")
    eda.execute(
        "temp directory",
        f"SET temp_directory = {literal(temp_directory.resolve())}",
    )
    problem_columns = [
        "id",
        "aliases",
        "rating",
        "tags",
        "editorial",
        "contest_type",
        "contest_start_year",
        "interaction_format",
        "time_limit",
        "memory_limit",
        "generated_checker",
        "executable",
        "title",
    ]
    scopes = {}
    for subset, prefix in (("data", "p"), ("verifiable", "v")):
        for split in ("train", "test"):
            name = f"{prefix}_{split}"
            files = sorted((raw / "codeforces" / subset).glob(f"{split}-*.parquet"))
            eda.view(name, files, problem_columns)
            scopes[f"{subset}/{split}"] = name
        name = "problems" if subset == "data" else "verifiable"
        eda.execute(
            name,
            f"CREATE TEMP VIEW {name} AS "
            f"SELECT * FROM {prefix}_train UNION ALL SELECT * FROM {prefix}_test",
        )
        eda.reject_problem_keys(name)
        scopes[f"{subset}/all"] = name

    for subset, name in (
        ("data", "full_raw"),
        ("selected_accepted", "accepted_raw"),
        ("selected_incorrect", "incorrect_raw"),
    ):
        columns = [
            "problem_id",
            "programmingLanguage",
            "verdict",
            "creationTimeSeconds",
        ]
        if subset != "data":
            columns.append("length(source) AS code_length")
        if subset == "selected_accepted":
            columns.append("(og_source IS DISTINCT FROM source) AS source_changed")
        eda.view(
            name,
            sorted((raw / "codeforces-submissions" / subset).glob("*.parquet")),
            columns,
        )
    return eda, scopes


def _map_languages(eda: EDA, connection: duckdb.DuckDBPyConnection) -> list[dict]:
    language_rows = eda.rows(
        "distinct language strings",
        """
        SELECT DISTINCT programmingLanguage AS original_language
        FROM (
            SELECT programmingLanguage FROM full_raw
            UNION ALL SELECT programmingLanguage FROM accepted_raw
            UNION ALL SELECT programmingLanguage FROM incorrect_raw
        )
        ORDER BY original_language NULLS LAST
        """,
    )
    language_map = [
        {
            "original_language": row["original_language"],
            "family": language_family(row["original_language"]),
        }
        for row in language_rows
    ]
    eda.execute(
        "language map",
        "CREATE TEMP TABLE language_map(original_language VARCHAR, family VARCHAR)",
    )
    connection.executemany(
        "INSERT INTO language_map VALUES (?, ?)",
        [(row["original_language"], row["family"]) for row in language_map],
    ) if language_map else None
    for name, source in (
        ("full_submissions", "full_raw"),
        ("accepted", "accepted_raw"),
        ("incorrect", "incorrect_raw"),
    ):
        eda.execute(
            name,
            f"""
            CREATE TEMP VIEW {name} AS
            SELECT s.*, m.family FROM {source} s
            JOIN language_map m
              ON s.programmingLanguage IS NOT DISTINCT FROM m.original_language
            """,
        )
    return language_map


def _problem_metrics(eda: EDA, scopes: dict[str, str]) -> dict:
    m1 = {scope: eda.problem_metrics(table) for scope, table in scopes.items()}
    m1["set_comparison"] = {
        "verifiable_not_in_data": eda.scalar(
            "verifiable not in data",
            "SELECT count(*) FROM verifiable v "
            "WHERE NOT EXISTS (SELECT 1 FROM problems p WHERE p.id = v.id)",
        ),
        "data_not_in_verifiable": eda.scalar(
            "data not in verifiable",
            "SELECT count(*) FROM problems p "
            "WHERE NOT EXISTS (SELECT 1 FROM verifiable v WHERE v.id = p.id)",
        ),
    }
    return m1


def _accepted_metrics(eda: EDA, language_map: list[dict]) -> dict:
    m2 = {
        "selected_accepted": eda.selected_metrics("accepted"),
        "selected_incorrect": eda.selected_metrics("incorrect"),
        "language_map": language_map,
        "code_length_source": "length(source), both selected subsets",
    }
    m2["selected_accepted"]["og_source_different_from_source"] = eda.rows(
        "accepted original source comparison",
        """
        SELECT count(*) FILTER (WHERE source_changed) AS numerator,
               count(*) AS denominator FROM accepted
        """,
    )[0]
    changed = m2["selected_accepted"]["og_source_different_from_source"]
    m2["selected_accepted"]["og_source_different_from_source"] = fraction(
        changed["numerator"], changed["denominator"]
    )
    m2["accepted_problem_coverage"] = eda.rows(
        "accepted distinct problems per family",
        """
        SELECT family, count(DISTINCT problem_id) AS problems
        FROM accepted WHERE verdict = 'OK'
        GROUP BY family ORDER BY family
        """,
    )
    m2["accepted_c_or_cpp_problems"] = eda.scalar(
        "C/C++ accepted problems",
        "SELECT count(DISTINCT problem_id) FROM accepted "
        "WHERE verdict = 'OK' AND family IN ('C', 'C++')",
    )
    m2["python_ac_by_rating_200"] = eda.rating_coverage("accepted")
    m2["problems_with_ac_and_incorrect"] = eda.scalar(
        "AC and incorrect intersection",
        """
        SELECT count(DISTINCT a.problem_id)
        FROM accepted a
        WHERE a.verdict = 'OK'
          AND EXISTS (
              SELECT 1 FROM incorrect i
              WHERE i.problem_id = a.problem_id AND i.verdict <> 'OK'
          )
        """,
    )
    return m2


def _incorrect_metrics(eda: EDA) -> dict:
    m3 = eda.rows(
        "full submissions count and timestamp range",
        """
        SELECT count(*) AS rows, count(DISTINCT problem_id) AS problems,
               count(creationTimeSeconds) AS nonnull_timestamps,
               min(creationTimeSeconds) AS min_creation_time_seconds,
               max(creationTimeSeconds) AS max_creation_time_seconds
        FROM full_submissions
        """,
    )[0]
    for source_field, target_field in (
        ("min_creation_time_seconds", "min_submission_time_utc"),
        ("max_creation_time_seconds", "max_submission_time_utc"),
    ):
        timestamp = m3[source_field]
        m3[target_field] = (
            dt.datetime.fromtimestamp(timestamp, dt.UTC).isoformat()
            if timestamp is not None
            else None
        )
    m3["verdicts"] = eda.distribution(
        "full verdict distribution", "full_submissions", "verdict"
    )
    m3["languages"] = eda.distribution(
        "full language families", "full_submissions", "family"
    )
    m3["python_incorrect_problems"] = eda.scalar(
        "full Python incorrect problems",
        """
        SELECT count(DISTINCT problem_id) FROM full_submissions
        WHERE family = 'Python' AND verdict <> 'OK'
        """,
    )
    m3["null_verdict_rows"] = eda.scalar(
        "full NULL verdict rows",
        "SELECT count(*) FROM full_submissions WHERE verdict IS NULL",
    )
    return m3


def _compare_python_sources(eda: EDA, m2: dict, m3: dict) -> list[dict]:
    comparison = []
    for source, label in (
        ("accepted", "codeforces-submissions/selected_accepted"),
        ("full_submissions", "codeforces-submissions/data"),
    ):
        total = eda.scalar(source, f"SELECT count(DISTINCT problem_id) FROM {source}")
        python_ac = eda.scalar(
            f"{source}: Python AC",
            f"SELECT count(DISTINCT problem_id) FROM {source} "
            "WHERE family = 'Python' AND verdict = 'OK'",
        )
        comparison.append(
            {
                "source": label,
                "definition": "distinct problem_id; Python family; verdict=OK",
                **fraction(python_ac, total),
            }
        )
    m2["python_ac_problems"] = comparison[0]
    m3["python_ac_problems"] = comparison[1]
    return comparison


def _cot_metrics(raw: Path, eda: EDA) -> tuple[dict, dict]:
    cots_root = raw / "codeforces-cots"
    subsets = sorted(
        path for path in cots_root.iterdir() if path.is_dir() and path.name != ".cache"
    )
    if not subsets:
        raise EDAError(f"Thiếu subset CoT: {cots_root}")
    m4 = {}
    cot_matches = {}
    for number, directory in enumerate(subsets):
        name, columns, presence_columns, test_expressions = _cot_view(
            number, directory, eda
        )

        metrics = eda.rows(
            directory.name,
            f"SELECT count(*) AS rows, count(DISTINCT id) AS problems FROM {name}",
        )[0]
        metrics["finish_reason"] = eda.distribution(
            directory.name, name, "finish_reason"
        )
        metrics["generation_length_characters"] = eda.stats(
            directory.name, name, "generation_length"
        )
        presence = _cot_presence(
            eda, directory, name, presence_columns, columns, test_expressions, metrics
        )

        metrics["nested_presence"] = presence
        metrics["nested_nonempty_definition"] = (
            "solutions: array_length > 0; tests: input OR output array_length > 0; "
            "private OR generated counted once per row"
        )
        if directory.name == "solutions_w_editorials_py":
            metrics["also_has_selected_python_ac"] = eda.scalar(
                "CoT and selected Python AC",
                f"""
                SELECT count(DISTINCT c.id) FROM {name} c
                WHERE EXISTS (
                    SELECT 1 FROM accepted a
                    WHERE a.problem_id = c.id
                      AND a.family = 'Python' AND a.verdict = 'OK'
                )
                """,
            )
        m4[directory.name] = metrics
        cot_matches[directory.name] = eda.unmatched(name, "id")
    if "solutions_w_editorials_py" not in m4:
        raise EDAError("Thiếu CoT subset solutions_w_editorials_py")
    return m4, cot_matches


def _funnel(eda: EDA) -> list[dict]:
    conditions = [
        ("all_train", "TRUE"),
        ("has_rating", "rating IS NOT NULL"),
        ("non_interactive", "nullif(trim(interaction_format), '') IS NULL"),
        ("has_editorial", "nullif(trim(editorial), '') IS NOT NULL"),
        (
            "has_selected_python_ac",
            "EXISTS (SELECT 1 FROM accepted a WHERE a.problem_id = p.id "
            "AND a.family = 'Python' AND a.verdict = 'OK')",
        ),
        (
            "in_verifiable",
            "EXISTS (SELECT 1 FROM verifiable v WHERE v.id = p.id)",
        ),
    ]
    funnel = []
    applied = []
    initial = eda.scalar("train denominator", "SELECT count(*) FROM p_train")
    previous = initial
    for label, condition in conditions:
        applied.append(f"({condition})")
        count = eda.scalar(
            f"funnel: {label}",
            "SELECT count(*) FROM p_train p WHERE " + " AND ".join(applied),
        )
        funnel.append(
            {
                "step": label,
                "scope": "codeforces/data/train",
                "python_ac_source": "selected_accepted",
                **fraction(count, initial),
                "previous_denominator": previous,
                "percentage_of_previous": round(100 * count / previous, 4)
                if previous
                else None,
            }
        )
        previous = count
    return funnel


def _title_overlap(eda: EDA, args: AnalysisOptions) -> list[dict]:
    eda.view(
        "codenet_problems",
        [args.codenet_problems.resolve()],
        ["id", "name"],
    )
    codenet_titles: dict[str, set[tuple]] = defaultdict(set)
    for row in eda.rows("CodeNet titles", "SELECT id, name FROM codenet_problems"):
        title = normalize_title(row["name"])
        if title:
            codenet_titles[title].add((row["id"], row["name"]))
    overlap = []
    for row in eda.rows("open-r1 titles", "SELECT id, title FROM problems"):
        title = normalize_title(row["title"])
        for codenet_id, codenet_title in sorted(
            codenet_titles.get(title, set()),
            key=lambda pair: (str(pair[0]), str(pair[1])),
        ):
            overlap.append(
                {
                    "openr1_id": row["id"],
                    "openr1_title": row["title"],
                    "codenet_id": codenet_id,
                    "codenet_title": codenet_title,
                    "normalized_title": title,
                }
            )
    overlap.sort(key=lambda row: (str(row["openr1_id"]), str(row["codenet_id"])))
    return overlap


def _overlap_metrics(
    eda: EDA,
    cot_matches: dict,
    comparison: list[dict],
    funnel: list[dict],
    overlap: list[dict],
    m1: dict,
) -> dict:
    m5 = {
        "selected_accepted_join": eda.unmatched("accepted", "problem_id"),
        "cots_joins": cot_matches,
        "python_ac_source_comparison": comparison,
        "funnel": funnel,
        "title_overlap": {
            "normalization": (
                "lowercase; replace Unicode punctuation with spaces; "
                "collapse whitespace; exclude empty normalized titles"
            ),
            "warning": "Title overlap only; not proof of duplicate problems.",
            "openr1_problems": fraction(
                len({row["openr1_id"] for row in overlap}),
                m1["data/all"]["rows"],
            ),
            "pairs": len(overlap),
            "examples": overlap[:20],
        },
    }
    return m5


def _summary(
    args: AnalysisOptions,
    raw: Path,
    out: Path,
    temp_directory: Path,
    source_manifest: dict,
    m1: dict,
    m2: dict,
    m3: dict,
    m4: dict,
    m5: dict,
) -> dict:
    summary = {
        "script_version": SCRIPT_VERSION,
        "git_sha": args.git_sha,
        "generated_at": dt.datetime.now(TZ).isoformat(timespec="seconds"),
        "parameters": {
            "raw_dir": str(raw),
            "output": str(out),
            "codenet_problems": str(args.codenet_problems.resolve()),
            "threads": args.threads,
            "memory_limit": args.memory_limit,
            "temp_directory": str(temp_directory.resolve()),
        },
        "versions": {
            "python": platform.python_version(),
            "duckdb": duckdb.__version__,
        },
        "source_manifest": source_manifest,
        "definitions": {
            "AC": "verdict = 'OK'",
            "incorrect": "verdict <> 'OK'; NULL verdict excluded and counted separately",
            "rating_coverage_denominator": (
                "all distinct codeforces/data problems in each rating band, "
                "including a separate missing-rating row"
            ),
            "nonempty_text": "non-NULL and nonempty after trim",
            "language_families": list(FAMILIES),
            "title_overlap": "title comparison only, no problem identity conclusion",
        },
        "M1": m1,
        "M2": m2,
        "M3": m3,
        "M4": m4,
        "M5": m5,
    }
    return summary


def _write_tables(
    out: Path,
    m1: dict,
    language_map: list[dict],
    funnel: list[dict],
    overlap: list[dict],
) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rating_csv = [
        {"scope": scope, **row}
        for scope, metrics in m1.items()
        if scope != "set_comparison"
        for row in metrics["rating_histogram_100"]
    ]
    tags_csv = [
        {"scope": scope, **row}
        for scope, metrics in m1.items()
        if scope != "set_comparison"
        for row in metrics["tags"]
    ]
    write_csv(
        out / "rating_hist.csv",
        rating_csv,
        ["scope", "band_start", "band", "numerator", "denominator", "percentage"],
    )
    write_csv(
        out / "tags.csv",
        tags_csv,
        ["scope", "tag", "numerator", "denominator", "percentage"],
    )
    write_csv(out / "language_map.csv", language_map, ["original_language", "family"])
    write_csv(
        out / "funnel.csv",
        funnel,
        [
            "step",
            "scope",
            "python_ac_source",
            "numerator",
            "denominator",
            "percentage",
            "previous_denominator",
            "percentage_of_previous",
        ],
    )
    write_csv(
        out / "title_overlap.csv",
        overlap,
        [
            "openr1_id",
            "openr1_title",
            "codenet_id",
            "codenet_title",
            "normalized_title",
        ],
    )


def run(args: AnalysisOptions) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )
    try:
        if args.temp_directory is not None:
            build_eda(args, args.temp_directory)
        else:
            with tempfile.TemporaryDirectory(prefix="openr1-eda-") as directory:
                build_eda(args, Path(directory))
    except (EDAError, OSError, ValueError, TypeError, KeyError, duckdb.Error) as exc:
        LOG.error("%s", exc)
        return 1
    return 0


def _cot_view(
    number: int, directory: Path, eda: EDA
) -> tuple[str, set[str], dict[str, str], list[str]]:
    name = f"cot_{number}"
    files = sorted(directory.glob("*.parquet"))
    if not files:
        raise EDAError(f"Không có Parquet: {directory}")
    file_sql = "[" + ", ".join(literal(path) for path in files) + "]"
    schema = eda.rows(
        f"{directory.name}: schema",
        f"DESCRIBE SELECT * FROM read_parquet({file_sql}, hive_partitioning=false)",
    )
    columns = {row["column_name"] for row in schema}
    selected_columns = [
        "id",
        "finish_reason",
        "length(generation) AS generation_length",
    ]
    presence_columns = {}
    for field in ("accepted_solutions", "failed_solutions"):
        if field in columns:
            alias = f"has_{field}"
            selected_columns.append(
                f"coalesce(array_length({field}), 0) > 0 AS {alias}"
            )
            presence_columns[field] = alias
    test_expressions = []
    for field in ("private_tests", "generated_tests"):
        if field in columns:
            test_expressions.append(
                f'(coalesce(array_length({field}."input"), 0) > 0 '
                f"OR coalesce(array_length({field}.output), 0) > 0)"
            )
    if test_expressions:
        selected_columns.append(
            "(" + " OR ".join(test_expressions) + ") AS has_private_or_generated"
        )
    eda.view(name, files, selected_columns)
    return name, columns, presence_columns, test_expressions


def _cot_presence(
    eda: EDA,
    directory: Path,
    name: str,
    presence_columns: dict[str, str],
    columns: set[str],
    test_expressions: list[str],
    metrics: dict,
) -> dict:
    presence = {}
    for field in ("accepted_solutions", "failed_solutions"):
        if field in presence_columns:
            count = eda.scalar(
                f"{directory.name}: nonempty {field}",
                f"SELECT count(*) FROM {name} WHERE {presence_columns[field]}",
            )
            presence[field] = {
                "column_present": True,
                **fraction(count, metrics["rows"]),
            }
        else:
            presence[field] = {
                "column_present": False,
                "status": "không có cột",
            }
    presence["private_or_generated_tests"] = {
        "private_tests_column_present": "private_tests" in columns,
        "generated_tests_column_present": "generated_tests" in columns,
        "public_tests_column_present": "public_tests" in columns,
    }
    if test_expressions:
        count = eda.scalar(
            f"{directory.name}: nonempty private/generated tests",
            f"SELECT count(*) FROM {name} WHERE has_private_or_generated",
        )
        presence["private_or_generated_tests"].update(fraction(count, metrics["rows"]))
    else:
        presence["private_or_generated_tests"]["status"] = "không có cột"
    return presence
