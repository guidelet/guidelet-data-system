"""Parquet-only open-r1 EDA tests; no Flask or PostgreSQL fixtures."""

import json
from unittest.mock import patch

import duckdb
import pytest

from pipelines.openr1.analysis import language_family, normalize_title
from pipelines.openr1.eda import main

SECRET_SOURCE = "UNIQUE_FAKE_SOURCE_DO_NOT_EXPORT_92017"
SECRET_GENERATION = "UNIQUE_FAKE_COT_DO_NOT_EXPORT_92017"
GIT_SHA = "a" * 40


@pytest.fixture
def inputs(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    manifest = {
        "source": "huggingface",
        "accessed_at": "2026-10-15T12:00:00+07:00",
        "license_note": "fixture license",
        "repos": [
            {"repo": name, "revision": str(number) * 40}
            for number, name in enumerate(
                (
                    "open-r1/codeforces",
                    "open-r1/codeforces-submissions",
                    "open-r1/codeforces-cots",
                ),
                start=1,
            )
        ],
    }
    (raw / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    codenet = tmp_path / "problem_list.parquet"

    with duckdb.connect() as con:
        con.execute(
            """
            CREATE TABLE p (
                id VARCHAR, aliases VARCHAR[], rating BIGINT, tags VARCHAR[],
                editorial VARCHAR, contest_type VARCHAR,
                contest_start_year BIGINT, interaction_format VARCHAR,
                time_limit DOUBLE, memory_limit DOUBLE,
                generated_checker VARCHAR, executable BOOLEAN, title VARCHAR
            )
            """
        )
        rows = [
            ("p1", ["alias1"], 800, ["math"], "ed", "CF", 2020, "", 1, 256, "", True, "A-B!"),
            ("p2", [], 900, ["math"], "ed", "CF", 2020, "", 1, 256, "", True, "Other"),
            ("p3", [], None, [], "ed", "CF", 2021, "", 2, 256, "", True, "Missing"),
            ("p4", [], 1000, [], "ed", "CF", 2021, "interactive", 2, 256, "", True, "Four"),
            ("p5", [], 1000, [], "", "CF", 2021, "", 2, 256, "", True, "Five"),
            ("p6", [], 1100, [], "ed", "CF", 2021, "", 2, 256, "", True, "Six"),
            ("p7", [], 1200, [], "ed", "CF", 2021, "", 2, 256, "", True, "Seven"),
            ("p8", [], 1300, [], "ed", "CF", 2021, "", 2, 256, "", True, "Eight"),
        ]
        con.executemany(
            "INSERT INTO p VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )

        def export(query, path):
            path.parent.mkdir(parents=True, exist_ok=True)
            escaped = str(path).replace("'", "''")
            con.execute(f"COPY ({query}) TO '{escaped}' (FORMAT PARQUET)")

        export(
            "SELECT * FROM p WHERE id <> 'p8'",
            raw / "codeforces/data/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p8'",
            raw / "codeforces/data/test-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p1'",
            raw / "codeforces/verifiable/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM p WHERE id = 'p8'",
            raw / "codeforces/verifiable/test-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE a (
                problem_id VARCHAR, programmingLanguage VARCHAR,
                verdict VARCHAR, creationTimeSeconds DOUBLE,
                source VARCHAR, og_source VARCHAR
            )
            """
        )
        con.executemany(
            "INSERT INTO a VALUES (?, ?, ?, ?, ?, ?)",
            [
                ("p1", "PyPy 3", "OK", 100, SECRET_SOURCE, "original"),
                ("p1", "Python 3", "OK", 101, "print(2)", "print(2)"),
                ("p3", "Python 3", "OK", 102, "print(3)", "print(3)"),
                ("p6", "GNU C++17", "OK", 103, "int main(){}", "int main(){}"),
                ("p7", "Python 3", "OK", 104, "print(7)", "print(7)"),
                ("p8", "Java 17", "OK", 105, "class A {}", "class A {}"),
            ],
        )
        export(
            "SELECT * FROM a",
            raw / "codeforces-submissions/selected_accepted/train-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE i AS
            SELECT problem_id, programmingLanguage,
                   'WRONG_ANSWER'::VARCHAR AS verdict,
                   creationTimeSeconds, source FROM a WHERE problem_id = 'p1'
            """
        )
        export(
            "SELECT * FROM i",
            raw / "codeforces-submissions/selected_incorrect/train-00000-of-00001.parquet",
        )
        export(
            """
            SELECT problem_id, programmingLanguage, verdict,
                   creationTimeSeconds, source FROM a
            UNION ALL SELECT * FROM i
            UNION ALL
            SELECT 'p2', 'Python 3', 'OK', 106, 'print(2)'
            """,
            raw / "codeforces-submissions/data/train-00000-of-00001.parquet",
        )
        con.execute(
            """
            CREATE TABLE cot (
                id VARCHAR, finish_reason VARCHAR, generation VARCHAR,
                accepted_solutions STRUCT(code VARCHAR)[],
                failed_solutions STRUCT(code VARCHAR)[],
                private_tests STRUCT("input" VARCHAR[], output VARCHAR[]),
                generated_tests STRUCT("input" VARCHAR[], output VARCHAR[]),
                public_tests STRUCT("input" VARCHAR[], output VARCHAR[])
            )
            """
        )
        con.execute(
            """
            INSERT INTO cot VALUES (
                'p1', 'stop', ?,
                [{'code': ?}], [],
                {'input': ['1'], 'output': ['2']},
                {'input': [], 'output': []},
                {'input': [], 'output': []}
            )
            """,
            [SECRET_GENERATION, SECRET_SOURCE],
        )
        export(
            "SELECT * FROM cot",
            raw / "codeforces-cots/solutions_w_editorials_py/train-00000-of-00001.parquet",
        )
        export(
            "SELECT * FROM cot",
            raw / "codeforces-cots/solutions_py_decontaminated/train-00000-of-00001.parquet",
        )
        export(
            "SELECT id, finish_reason, generation FROM cot",
            raw / "codeforces-cots/solutions_py/train-00000-of-00001.parquet",
        )
        export(
            """
            SELECT 'cn1'::VARCHAR AS id, ' a  b '::VARCHAR AS name
            UNION ALL SELECT 'cn2', 'Unrelated'
            """,
            codenet,
        )
    (raw / "codeforces-cots" / ".cache").mkdir()
    return raw, codenet


def arguments(inputs, output):
    raw, codenet = inputs
    return [
        str(raw), "-o", str(output),
        "--codenet-problems", str(codenet),
        "--git-sha", GIT_SHA,
        "--memory-limit", "128MB",
        "--temp-directory", str(output.parent / "duckdb-temp"),
    ]


def run_summary(inputs, tmp_path):
    output = tmp_path / "output"
    assert main(arguments(inputs, output)) == 0
    return json.loads((output / "summary.json").read_text(encoding="utf-8")), output


def test_funnel_counts_and_selected_source(inputs, tmp_path):
    summary, _ = run_summary(inputs, tmp_path)
    funnel = summary["M5"]["funnel"]
    assert [row["numerator"] for row in funnel] == [7, 6, 5, 4, 2, 1]
    assert all(row["denominator"] == 7 for row in funnel)
    assert all(row["python_ac_source"] == "selected_accepted" for row in funnel)


def test_language_families():
    cases = {
        "PyPy 3-64": "Python",
        "Python 3": "Python",
        "C# 8": "khác",
        "C# Mono 6.8": "khác",
        "C# 10": "khác",
        "GNU C11": "C",
        "GNU C++17": "C++",
        "Clang++20": "C++",
        "Clang++17 Diagnostics": "C++",
        "Java 17": "Java",
        "JavaScript": "khác",
        "Kotlin 1.7": "khác",
        "unrecognized language": "khác",
        None: "khác",
    }
    for language, expected in cases.items():
        assert language_family(language) == expected


def test_python_ac_distinct_problems_and_rating(inputs, tmp_path):
    summary, _ = run_summary(inputs, tmp_path)
    assert summary["M2"]["python_ac_problems"]["numerator"] == 3
    assert summary["M3"]["python_ac_problems"]["numerator"] == 4
    bands = {
        row["band_start"]: row
        for row in summary["M2"]["python_ac_by_rating_200"]
    }
    assert (bands[800]["numerator"], bands[800]["denominator"]) == (1, 2)
    assert (bands[1000]["numerator"], bands[1000]["denominator"]) == (0, 3)
    assert (bands[1200]["numerator"], bands[1200]["denominator"]) == (1, 2)
    assert (bands[None]["numerator"], bands[None]["denominator"]) == (1, 1)
    changed = summary["M2"]["selected_accepted"]["og_source_different_from_source"]
    assert (changed["numerator"], changed["denominator"]) == (1, 6)
    assert summary["source_manifest"]["accessed_at"].endswith("+07:00")
    assert summary["source_manifest"]["license_note"] == "fixture license"


def test_title_normalization_and_overlap(inputs, tmp_path):
    assert normalize_title(" A—B!  C ") == "a b c"
    assert normalize_title("A-B!") == "a b"
    assert normalize_title(None) == ""
    summary, _ = run_summary(inputs, tmp_path)
    overlap = summary["M5"]["title_overlap"]
    assert overlap["pairs"] == 1
    assert overlap["openr1_problems"]["numerator"] == 1
    assert overlap["examples"][0]["openr1_id"] == "p1"
    assert overlap["examples"][0]["codenet_id"] == "cn1"


def test_nonempty_output_refused_without_overwrite(inputs, tmp_path):
    output = tmp_path / "output"
    output.mkdir()
    marker = output / "keep.txt"
    marker.write_text("unchanged", encoding="utf-8")

    with patch("pipelines.openr1.analysis.LOG.error") as log_error:
        assert main(arguments(inputs, output)) == 1

    log_error.assert_called_once()
    message = str(log_error.call_args.args[1])
    assert "--output" in message
    assert str(output.resolve()) in message
    assert marker.read_text(encoding="utf-8") == "unchanged"
    assert list(output.iterdir()) == [marker]


def test_missing_input_directory(tmp_path):
    missing = tmp_path / "missing"

    with patch("pipelines.openr1.analysis.LOG.error") as log_error:
        assert main(
            arguments(
                (missing, tmp_path / "problem_list.parquet"),
                tmp_path / "output",
            )
        ) == 1

    log_error.assert_called_once()
    message = str(log_error.call_args.args[1])
    assert str(missing.resolve()) in message
    assert not (tmp_path / "output").exists()


def test_outputs_exclude_source_and_cot_and_count_nested_presence(inputs, tmp_path):
    summary, output = run_summary(inputs, tmp_path)
    assert {path.name for path in output.iterdir()} == {
        "summary.json", "report.md", "rating_hist.csv", "tags.csv",
        "language_map.csv", "funnel.csv", "title_overlap.csv",
    }
    for path in output.iterdir():
        text = path.read_text(encoding="utf-8")
        assert SECRET_SOURCE not in text
        assert SECRET_GENERATION not in text
    presence = summary["M4"]["solutions_py_decontaminated"]["nested_presence"]
    assert presence["accepted_solutions"]["numerator"] == 1
    assert presence["failed_solutions"]["numerator"] == 0
    assert presence["private_or_generated_tests"]["numerator"] == 1
    absent = summary["M4"]["solutions_py"]["nested_presence"]
    assert absent["accepted_solutions"]["column_present"] is False
    assert absent["private_or_generated_tests"]["status"] == "không có cột"
    assert summary["M4"]["solutions_w_editorials_py"]["also_has_selected_python_ac"] == 1