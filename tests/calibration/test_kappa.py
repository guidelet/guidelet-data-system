"""CSV-only calibration tests; no app or db_session fixtures."""

import csv
import hashlib
import json

import numpy as np
import pytest

from pipelines.calibration.kappa import main
from pipelines.calibration.metrics import bootstrap_ci, confusion_matrix, weighted_kappa
from pipelines.calibration.schemas import COLUMNS, NA_REASON


def make_row(number, level=2, language="C"):
    row = dict.fromkeys(COLUMNS, "")
    row.update({
        "recordId": f"r{number}",
        "sourceSubmissionId": f"s{number}",
        "problemId": "p02418",
        "language": language,
        "evalSet": "CAL-0",
        "phase": "V1",
        "measurementNumber": "1",
        "raterId": "a",
        "rubricVersion": "v1.0",
        "B1_level": str(level),
        "B2_level": str(level),
        "B3_level": str(level),
        "B1_evidence": "12",
        "B2_evidence": "12",
        "B3_evidence": "12",
        "rationale": "PRIVATE_RATIONALE",
        "freeNotes": "PRIVATE_FREE_NOTES",
    })
    return row


def write_csv(path, rows, bom=False):
    encoding = "utf-8-sig" if bom else "utf-8"
    with path.open("w", encoding=encoding, newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def execute(tmp_path, rows_a, rows_b, extra=()):
    path_a = tmp_path / "a.csv"
    path_b = tmp_path / "b.csv"
    out = tmp_path / "out"
    write_csv(path_a, rows_a, bom=True)
    write_csv(path_b, rows_b)
    code = main([
        "--rater-a", str(path_a), "--rater-b", str(path_b),
        "--phase", "V1", "--out", str(out), *extra,
    ])
    report = (
        json.loads((out / "report.json").read_text(encoding="utf-8"))
        if code == 0 else None
    )
    return code, report, out


def varied_rows(n=24):
    return [make_row(i, i % 4 + 1) for i in range(n)]


def test_perfect_agreement(tmp_path):
    rows = varied_rows()
    code, report, out = execute(tmp_path, rows, rows)
    assert code == 0
    for result in report["main"].values():
        assert result["linear_kappa"] == 1
        assert result["quadratic_kappa"] == 1
        assert result["decision"] == "ĐẠT"
        assert result["bootstrap"]["interval"] == [1, 1]
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "PRIVATE_RATIONALE" not in text
    assert "PRIVATE_FREE_NOTES" not in text
    digest = hashlib.sha256((tmp_path / "a.csv").read_bytes()).hexdigest()
    assert report["parameters"]["sources"][0]["sha256"] == digest


def test_hand_calculated_kappas():
    # Pairs: (1,1), (2,3), (3,2), (4,4); both marginals uniform.
    # Linear observed disagreement = (0+1+1+0)/3 = 2/3.
    # Linear expected disagreement = sum_ij |i-j|/(3*4) = 20/12 = 5/3.
    # Linear kappa = 1 - (2/3)/(5/3) = 3/5.
    # Quadratic observed = 2/9; expected = 40/(9*4) = 10/9.
    # Quadratic kappa = 1 - (2/9)/(10/9) = 4/5.
    pairs = np.array([[1, 1], [2, 3], [3, 2], [4, 4]])
    matrix = confusion_matrix(pairs)
    assert weighted_kappa(matrix) == pytest.approx(0.6)
    assert weighted_kappa(matrix, quadratic=True) == pytest.approx(0.8)


def test_fixed_four_by_four_matrix_with_two_levels():
    pairs = np.array([[1, 1], [4, 4], [1, 4], [4, 1]])
    matrix = confusion_matrix(pairs)
    assert matrix.shape == (4, 4)
    assert matrix[1:3].sum() == 0
    assert matrix[:, 1:3].sum() == 0
    assert weighted_kappa(matrix) == pytest.approx(0)


@pytest.mark.parametrize("depth", [1, 2])
def test_correction_chains(tmp_path, depth):
    rows_a = varied_rows()
    rows_b = varied_rows()
    previous = "r0"
    for layer in range(depth):
        correction = make_row(0, 4)
        correction["recordId"] = f"fix{layer}"
        correction["correctionOf"] = previous
        rows_a.append(correction)
        previous = correction["recordId"]
    rows_b[0] = make_row(0, 4)
    code, report, _ = execute(tmp_path, rows_a, rows_b)
    assert code == 0
    assert report["main"]["B2"]["n"] == 24
    assert report["main"]["B2"]["linear_kappa"] == 1


@pytest.mark.parametrize("kind", ["missing", "branch", "cycle", "duplicate"])
def test_invalid_corrections(tmp_path, capsys, kind):
    rows_a = varied_rows()
    if kind == "missing":
        rows_a[0]["correctionOf"] = "unknown"
    elif kind == "branch":
        rows_a[1]["correctionOf"] = "r0"
        rows_a[2]["correctionOf"] = "r0"
    elif kind == "cycle":
        rows_a[0]["correctionOf"] = "r1"
        rows_a[1]["correctionOf"] = "r0"
    else:
        rows_a[1]["recordId"] = "r0"
    code, _, out = execute(tmp_path, rows_a, varied_rows())
    assert code != 0
    assert "VI PHẠM" in capsys.readouterr().err
    assert not out.exists()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("B2_level", ""),
        ("B3_level", ""),
        ("B1_level", ""),
        ("B1_naReason", NA_REASON),
        ("B1_naReason", "WRONG_REASON"),
        ("B2_level", "5"),
        ("B1_evidence", ""),
        ("B2_evidence", ""),
        ("B3_evidence", ""),
        ("language", ""),
        ("language", "   "),
        ("sourceSubmissionId", ""),
        ("rubricVersion", ""),
    ],
)
def test_invalid_active_rows(tmp_path, field, value):
    rows = varied_rows()
    rows[1][field] = value
    code, _, _ = execute(tmp_path, rows, varied_rows())
    assert code != 0


def test_empty_measurement_number_in_both_v1_files(tmp_path):
    a = varied_rows()
    b = varied_rows()
    for row in [*a, *b]:
        row["measurementNumber"] = ""
    code, report, _ = execute(tmp_path, a, b)
    assert code == 0
    assert report["parameters"]["phase"] == "V1"
    assert report["parameters"]["measurementNumber"] == ""
    assert report["main"]["B2"]["n"] == 24


@pytest.mark.parametrize(
    ("value_a", "value_b"),
    [("", "1"), ("1", "")],
)
def test_empty_measurement_number_mismatch(tmp_path, capsys, value_a, value_b):
    a = varied_rows()
    b = varied_rows()
    for row in a:
        row["measurementNumber"] = value_a
    for row in b:
        row["measurementNumber"] = value_b
    code, _, out = execute(tmp_path, a, b)
    assert code == 1
    assert "Hai file khác measurementNumber" in capsys.readouterr().err
    assert not out.exists()


def test_measurement_number_must_be_unique_within_file(tmp_path, capsys):
    a = varied_rows()
    a[0]["measurementNumber"] = ""
    code, _, out = execute(tmp_path, a, varied_rows())
    assert code == 1
    assert "measurementNumber phải duy nhất" in capsys.readouterr().err
    assert not out.exists()


def test_submission_set_mismatch(tmp_path, capsys):
    code, _, _ = execute(tmp_path, varied_rows(), varied_rows()[1:])
    assert code != 0
    assert "s0" in capsys.readouterr().err


def test_b1_below_twenty_and_na_agreement(tmp_path):
    a = varied_rows()
    b = varied_rows()
    for row in a[:6]:
        row["B1_level"] = ""
        row["B1_naReason"] = NA_REASON
    for row in b[:5]:
        row["B1_level"] = ""
        row["B1_naReason"] = NA_REASON
    code, report, _ = execute(tmp_path, a, b)
    assert code == 0
    result = report["main"]["B1"]
    assert result["n"] == 18
    assert result["linear_kappa"] is None
    assert result["bootstrap"]["interval"] is None
    assert result["exact_pct"] == 100
    assert result["decision"] == "KHÔNG XÁC ĐỊNH"
    assert report["b1_applicability"]["matrix"] == [[5, 1], [0, 18]]


def test_language_small_group_and_warning(tmp_path):
    a = varied_rows(40)
    b = varied_rows(40)
    for i in range(10):
        a[i]["language"] = b[i]["language"] = "CPP"
        b[i]["B2_level"] = str(int(a[i]["B2_level"]) % 4 + 1)
    code, report, _ = execute(tmp_path, a, b)
    assert code == 0
    groups = {group["language"]: group for group in report["languages"]}
    assert groups["CPP"]["n_submissions"] == 10
    assert groups["CPP"]["criteria"]["B2"]["linear_kappa"] is None
    assert groups["CPP"]["criteria"]["B2"]["warning"] is True
    assert groups["C"]["criteria"]["B2"]["linear_kappa"] == 1
    assert groups["C"]["criteria"]["B2"]["warning"] is False


def test_warning_strictly_more_than_fifteen_points(tmp_path):
    a = varied_rows(40)
    b = varied_rows(40)
    for i in range(10):
        a[i]["language"] = b[i]["language"] = "CPP"
    # Overall exact = 95%; CPP exact = 80%; difference exactly 15.
    for i in range(2):
        b[i]["B2_level"] = str(int(a[i]["B2_level"]) % 4 + 1)
    code, report, _ = execute(tmp_path, a, b)
    assert code == 0
    group = next(g for g in report["languages"] if g["language"] == "CPP")
    assert report["main"]["B2"]["exact_pct"] == 95
    assert group["criteria"]["B2"]["exact_pct"] == 80
    assert group["criteria"]["B2"]["warning"] is False


def test_bootstrap_reproducible_and_undefined_samples():
    pairs = np.array([[1, 1], [2, 3], [3, 2], [4, 4]])
    first = bootstrap_ci(pairs, seed=20261013)
    second = bootstrap_ci(pairs, seed=20261013)
    assert first == second
    assert first["valid"] + first["discarded"] == 1000
    assert first["discarded"] > 0
    undefined = bootstrap_ci(np.array([[2, 2], [2, 2]]), seed=1)
    assert undefined["discarded"] == 1000
    assert undefined["interval"] is None


def test_exclude_removes_submission_from_all_metrics(tmp_path):
    a = varied_rows()
    b = varied_rows()
    b[0]["B2_level"] = "4"
    code, report, _ = execute(
        tmp_path, a, b, ["--exclude", "s0,not-present,s0"]
    )
    assert code == 0
    parameters = report["parameters"]
    assert parameters["excluded_ids"] == ["s0"]
    assert parameters["excluded_count"] == 1
    assert parameters["exclude_not_found"] == ["not-present"]
    assert parameters["n_after_exclusion"] == 23
    assert report["b1_applicability"]["n"] == 23
    assert report["languages"][0]["n_submissions"] == 23
    for result in report["main"].values():
        assert result["n"] == 23
        assert result["linear_kappa"] == 1
        assert sum(map(sum, result["matrix"])) == 23


def test_exclusion_does_not_hide_invalid_scoring(tmp_path):
    rows = varied_rows()
    rows[0]["B2_level"] = ""
    code, _, _ = execute(tmp_path, rows, varied_rows(), ["--exclude", "s0"])
    assert code != 0


@pytest.mark.parametrize("field", ["language", "rubricVersion", "measurementNumber"])
def test_cross_file_metadata_mismatch(tmp_path, field):
    b = varied_rows()
    for row in b:
        row[field] = "different"
    code, _, _ = execute(tmp_path, varied_rows(), b)
    assert code != 0


def test_duplicate_submission_after_corrections(tmp_path):
    rows = varied_rows()
    rows[1]["sourceSubmissionId"] = "s0"
    code, _, _ = execute(tmp_path, rows, varied_rows())
    assert code != 0


def test_phase_filter_precedes_validation(tmp_path):
    rows = varied_rows()
    ignored = make_row(100)
    ignored["phase"] = "CAL-A"
    ignored["B2_level"] = ""
    code, report, _ = execute(tmp_path, [*rows, ignored], rows)
    assert code == 0
    assert report["main"]["B2"]["n"] == 24


def test_undefined_overall_kappa(tmp_path):
    rows = [make_row(i, 2) for i in range(24)]
    code, report, _ = execute(tmp_path, rows, rows)
    assert code == 0
    for result in report["main"].values():
        assert result["linear_kappa"] is None
        assert result["decision"] == "KHÔNG XÁC ĐỊNH"
        assert result["undefined_reason"] == "Kỳ vọng bất đồng bằng 0"
        assert result["bootstrap"]["discarded"] == 1000


def test_nonempty_output_is_preserved(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    marker = out / "keep.txt"
    marker.write_text("unchanged", encoding="utf-8")
    code, _, _ = execute(tmp_path, varied_rows(), varied_rows())
    assert code != 0
    assert marker.read_text(encoding="utf-8") == "unchanged"
    assert sorted(path.name for path in out.iterdir()) == ["keep.txt"]


def test_empty_existing_output_is_allowed(tmp_path):
    (tmp_path / "out").mkdir()
    code, _, _ = execute(tmp_path, varied_rows(), varied_rows())
    assert code == 0