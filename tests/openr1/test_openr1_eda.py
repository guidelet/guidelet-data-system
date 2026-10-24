"""Parquet-only open-r1 EDA tests; no Flask or PostgreSQL fixtures."""

import json
from unittest.mock import patch

from pipelines.openr1.analysis import language_family, normalize_title
from pipelines.openr1.eda import main

SECRET_SOURCE = "UNIQUE_FAKE_SOURCE_DO_NOT_EXPORT_92017"
SECRET_GENERATION = "UNIQUE_FAKE_COT_DO_NOT_EXPORT_92017"
GIT_SHA = "a" * 40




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