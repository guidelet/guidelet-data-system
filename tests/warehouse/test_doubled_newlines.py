"""Pure rule boundaries; no database required."""
import pytest

from app.warehouse.doubled_newlines import (
    inspect_doubled_lf,
    preview_doubled_lf,
)


def double_lines(code):
    return code.replace("\n", "\n\n")


@pytest.mark.parametrize("final_lf", [False, True])
def test_real_blank_line_survives_as_one_blank(final_lf):
    original = "\n".join(["line0", "", *[f"line{i}" for i in range(1, 12)]]) + ("\n" if final_lf else "")
    doubled = double_lines(original)
    assert "line0\n\n\n\nline1" in doubled
    assert inspect_doubled_lf(doubled).repairable
    assert preview_doubled_lf(doubled) == original
    assert preview_doubled_lf(preview_doubled_lf(doubled)) == original


@pytest.mark.parametrize("blank_even", [80, 90, 99])
def test_partial_blank_even_lines_cannot_be_repaired(blank_even):
    lines = [part for i in range(100) for part in (f"line{i}", "" if i < blank_even else "code")]
    code = "\n".join(lines) + "\n"
    assert inspect_doubled_lf(code).group == "unrepairable"
    assert preview_doubled_lf(code) == code


@pytest.mark.parametrize("code", ["", "\n", "x\n", "\n".join(f"line{i}" for i in range(30)), "x\n\n" * 9])
def test_ordinary_or_too_short_input_is_unchanged(code):
    assert not inspect_doubled_lf(code).repairable
    assert preview_doubled_lf(code) == code


@pytest.mark.parametrize("ending", ["\r\n", "\r\r\n", "\r"])
def test_any_cr_excludes_repair(ending):
    code = ("x" + ending + "\n") * 20
    assert not inspect_doubled_lf(code).repairable
    assert preview_doubled_lf(code) == code


def test_ten_even_lines_and_strip_whitespace_are_exact_boundary():
    code = "x\n \t\n" * 10
    assert inspect_doubled_lf(code).repairable
    assert preview_doubled_lf(code) == "x\n" * 10
