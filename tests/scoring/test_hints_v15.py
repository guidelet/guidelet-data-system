import pytest

from app.scoring.hints_v15 import hard_expressions, navigation_hints


@pytest.mark.parametrize(("kind", "code"), [
    ("K1", "a if x else b if y else c"),
    ("K2", "[x*y for x in a for y in b]"),
    ("K3", "f(key=lambda p: p[1] if p[0] else -p[1])"),
    ("K4", "x and print(y)"),
    ("K4", "r = a and b or c"),
])
def test_python_counted(kind, code):
    assert (kind, 1) in hard_expressions(code, "PYTHON")


@pytest.mark.parametrize("code", [
    "ans = a if a > b else b",
    "[x for x in a if x % 2]",
    "[[0]*m for _ in range(n)]",
    "f(key=lambda p: (p[1], -p[0]))",
    "if a and b:\n    pass",
    "v = s or 0",
    "a = b = 0",
    "a, b = b, a",
    "list(map(int, input().split()))",
])
def test_python_excluded(code):
    assert not hard_expressions(code, "PYTHON")


@pytest.mark.parametrize(("kind", "code"), [
    ("K4", "cond && f();"),
    ("K5", "a[i++] = x;"),
    ("K5", "if ((k = f(x)) > 0)"),
])
def test_cpp_counted(kind, code):
    assert (kind, 1) in hard_expressions(code, "CPP")


@pytest.mark.parametrize("code", ["i++;", "while (cin >> x)", "while ((c = getchar()) != EOF)", "a = b = 0;"])
def test_cpp_excluded(code):
    assert not hard_expressions(code, "CPP")


def test_hints_skip_template_and_group_equivalent_numbers():
    hints = navigation_hints("list = 1000000007\na = 1e9+7\nb = 26\nc = 26", "PYTHON", set())
    assert any("Che tên" in row["label"] for row in hints["B2"])
    assert [row["line"] for row in hints["B3"] if "Hằng số" in row["label"]] == [1, 2]
    excluded = navigation_hints("list = 1000000007\na = 1e9+7", "PYTHON", {1})
    assert not excluded["B2"]
    assert not any("Hằng số" in row["label"] for row in excluded["B3"])

@pytest.mark.parametrize("language", ["C", "CPP", "JAVA"])
@pytest.mark.parametrize("head", ["for (int i = 0; i < n; i++)", "for (i = 0, j = n; i < j; i++, j--)"])
def test_for_header_excluded_but_body_and_while_count(language, head):
    assert not hard_expressions(head + " {}", language)
    assert not hard_expressions("if (ready) " + head + " {}", language)
    assert ("K5", 1) in hard_expressions(head + " a[i++] = x;", language)
    assert ("K5", 1) in hard_expressions("while (t--) {}", language)
