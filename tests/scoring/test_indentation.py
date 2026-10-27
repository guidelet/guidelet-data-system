"""Advisory analysis: real structure, ignored tokens and conservative fallbacks."""

import pytest

from app.scoring.indentation import analyze_indentation
from app.scoring.service import parse_evidence


@pytest.mark.parametrize("language", ["C", "CPP", "JAVA"])
@pytest.mark.parametrize("code", [
    'int main() {\n    // } : (\n    char *s = "{ : [";\n    return 0;\n}\n',
    '#include <a>\n#define F {\nint f() {\n    if (x) y();\n    for (;;)\n        z();\n}\n',
    'int f() {\n    x = call(\n         a,\n         b);\n    y = a +\n           b;\n    int a[] = {1, 2};\n}\n',
    'void f() {\n    auto g = [](int x) {\n        return x;\n    };\n}\n',
    'switch (x) {\ncase 1:\n    f();\n    break;\ndefault:\n    break;\n}\n',
    'switch (x) {\n    case 1:\n        f();\n        break;\n    default:\n        break;\n}\n',
    'switch (x) {\n    case 1:\n        if (y) {\n            f();\n        }\n        break;\n}\n',
    'int f() {\n    if (\n  x)\n        y();\n}\n',
])
def test_brace_languages_accept_consistent_code(language, code):
    assert analyze_indentation(code, language) == []


@pytest.mark.parametrize("code", [
    'if x:\n    # :\n    s = ":"\n    if y:\n        f()\n    g()\nh()\n',
    'x = [\n  1,\n       2,\n]\nf()\n',
    'if x:\n    y = 1 + \\\n          2\n    z = lambda a: a\n',
    'if x:\n\tif y:\n\t\tf()\n',
    '# only a comment {\n\n',
    'def f():\n    s = """hello\nhello { :\n  world\n"""\n    return s\n',
    'x = {\n  "a": 1,\n      "b": 2,\n}\n',
    'def f(\n  x,\n       y\n):\n    return x + y\n',
    'if (\n x and\n   y\n):\n    f()\n',
])
def test_python_accepts_consistent_code(code):
    assert analyze_indentation(code, "PYTHON") == []


@pytest.mark.parametrize("code,language,kind,line", [
    ('if x:\n \tf()\n', 'PYTHON', 'MIXED', 2),
    ('if x:\n    f()\n    g()\n\th()\n', 'PYTHON', 'MIXED', 4),
    ('a\n    b\nc\n    d\ne\n    f\n      g\n', 'alien', 'UNIT', 7),
    ('void f() {\n    a();\n  b();\n}\n', 'CPP', 'DEPTH', 3),
    ('x = ":"\n    f()\n', 'PYTHON', 'DEPTH', 2),
    ('if x:\n    if y:\n        f()\n  g()\n', 'PYTHON', 'DEPTH', 4),
    ('switch (x) {\ncase 1:\n    f();\n    case 2:\n        g();\n}\n', 'CPP', 'DEPTH', 4),
])
def test_findings_have_correct_source_line(code, language, kind, line):
    assert (line, kind) in [(f.line, f.kind) for f in analyze_indentation(code, language)]


def test_unit_needs_three_increases_and_uses_modal_increment():
    assert not any(f.kind == 'UNIT' for f in analyze_indentation('a\n    b\nc\n   d', 'alien'))
    code = 'a\n    b\nc\n    d\ne\n    f\n   g\n'
    assert [(f.line, f.kind) for f in analyze_indentation(code, 'alien')] == [(7, 'UNIT')]


def test_comments_blank_preprocessor_and_continuations_do_not_affect_units():
    code = '#define X {\n// (\nint f() {\n    a(\n  x,\n       y);\n    // comment\n \t\n}\n'
    assert analyze_indentation(code, 'CPP') == []


def test_malformed_structure_disables_depth_but_retains_other_hints():
    result = analyze_indentation('int f() {\n \tx();\n}}}}', 'CPP')
    assert any(f.kind == 'MIXED' and f.line == 2 for f in result)
    assert [(f.line, f.message) for f in result if f.kind == 'DEPTH'] == [
        (0, 'Không phân tích được cấu trúc khối')]


@pytest.mark.parametrize('language', ['C', 'CPP', 'JAVA', 'PYTHON', 'alien'])
@pytest.mark.parametrize('code', ['', 'x', '// comment', '}}}((', '"unclosed', 's = "hello\u2028world"'])
def test_edge_cases_never_throw(language, code):
    analyze_indentation(code, language)


def test_unknown_language_only_checks_whitespace():
    assert not any(f.kind == 'DEPTH' for f in analyze_indentation('x\n    y\n}}}', 'alien'))


@pytest.mark.parametrize('value,expected', [('12,15..18', [12, 15, 16, 17, 18]), ('12..18', list(range(12, 19))), ('1,3..5,8', [1, 3, 4, 5, 8])])
def test_click_generated_evidence_is_accepted(value, expected):
    assert parse_evidence(value, 20) == expected


def test_cpp_raw_multiline_string():
    code = 'void f() {\n    auto s = R"(hello\nhello { :\n  world\n)";\n    return;\n}\n'
    assert analyze_indentation(code, 'CPP') == []


def test_multiline_preprocessor_and_block_comment():
    code = '#define X \\\n  if (x) { \\\n   f(); }\n/* hello {\n  } : ( */\nint main() {\n    return 0;\n}\n'
    assert analyze_indentation(code, 'CPP') == []


def test_switch_styles_cannot_be_mixed_across_switches():
    code = 'switch (x) {\ncase 1:\n    f();\n}\nswitch (y) {\n    case 2:\n        g();\n}\n'
    assert any(f.line == 6 and f.kind == 'DEPTH' for f in analyze_indentation(code, 'CPP'))


def test_cpp_stream_operator_at_start_of_continuation():
    code = 'int main() {\n    cout << v[0]\n         << endl;\n}\n'
    assert analyze_indentation(code, 'CPP') == []


def test_new_continuation_rule_still_reports_mixed_prefix():
    code = 'int main() {\n    cout << v[0]\n \t<< endl;\n}\n'
    assert [(finding.line, finding.kind) for finding in analyze_indentation(code, 'CPP')] == [(3, 'MIXED')]


@pytest.mark.parametrize('language', ['C', 'CPP', 'JAVA'])
@pytest.mark.parametrize('expression', [
    'x = a\n       + b;',
    'x = a\n       && b;',
    'x = a\n       || b;',
    'x = condition\n       ? a\n       : b;',
])
def test_leading_operators_are_continuations(language, expression):
    # Three genuine increases infer unit=4; continuation alignment must not
    # influence that distribution or acquire UNIT/DEPTH findings.
    code = 'void a() {\n    f();\n}\nvoid b() {\n    f();\n}\nvoid c() {\n    f();\n}\n'
    code += 'void main() {\n    ' + expression + '\n}\n'
    assert analyze_indentation(code, language) == []


def test_java_method_chaining_continuations():
    code = 'class A {\n    void f() {\n        String s = builder\n             .append(a)\n             .append(b)\n             .toString();\n    }\n}\n'
    assert analyze_indentation(code, 'JAVA') == []


@pytest.mark.parametrize('language', ['C', 'CPP', 'JAVA'])
def test_continuation_uses_previous_code_ignoring_comments_and_preprocessor(language):
    code = 'int main() {\n    x = a // trailing comment\n\n    // ignored ;\n#define X 1\n       + b;\n  wrong();\n}\n'
    result = analyze_indentation(code, language)
    assert [(finding.line, finding.kind) for finding in result] == [(7, 'DEPTH')]


@pytest.mark.parametrize("language", ["C", "CPP", "JAVA"])
def test_allman_function_and_control_opening_braces(language):
    code = 'int main(int argc, const char * argv[])\n\n{\n    int a;\n    if (argc)\n    {\n        a = 1;\n    }\n    return 0;\n}\n'
    assert analyze_indentation(code, language) == []
    bad = code.replace('\n{\n', '\n  {\n', 1)
    assert any(f.line == 3 and f.kind == 'DEPTH' for f in analyze_indentation(bad, language))


@pytest.mark.parametrize("language", ["C", "CPP", "JAVA"])
def test_tabs_in_space_file_only_report_mixed(language):
    code = 'int main() {\n  int x;\n  if (x) {\n    f();\n  }\n\tswitch (x) {\n\tcase 1:\n\t\tf();\n\t}\n  if (x) {\n    f();\n  }\n}\n'
    findings = analyze_indentation(code, language)
    for line in [6,7,8,9]:
        assert [(f.line, f.kind) for f in findings if f.line == line] == [(line, 'MIXED')]
    assert not any(f.kind in {'UNIT', 'DEPTH'} for f in findings)
