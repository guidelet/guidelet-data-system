"""Four workbench-only regressions; persisted grading rules are not changed."""
import pytest

from app.scoring.template_explanations import explain_template

pytestmark=pytest.mark.rubric_v14


@pytest.mark.parametrize('expression,expected',[
    ("n = n * 10 + (c - '0');",True),
    ("n = 10 * n + c - '0';",True),
    ("n = (c - '0') + n * 10;",True),
    ("return n * 10 + (c - '0');",True),
    ("n *= 10; n += c - '0';",True),
    ("n = n * 10;\nn += c - '0';",True),
    ("int d = c - '0'; n = n * 10 + d;",True),
    ("n = n * 10 + Character.digit(c, 10);",True),
    ("n = n * 10 + Character.getNumericValue(c);",True),
    ("return Integer.parseInt(text);",True),
    ("while (c <= 32) c = read();",True),
    ("while (c <= ' ') { c = read(); }",True),
    ("int capacity = count * 10;",False),
    ("int capacity = 10 * count;",False),
    ("char zero = '0'; int capacity = count * 10;",False),
    ("int capacity = count * 10; int limit = 32;",False),
    ("return n * (10 + c) - '0';",False),
    ("n *= 10; other += c - '0';",False),
    ('String debug = "n = n * 10 + (c - \'0\')";',False),
    ("// n = n * 10 + (c - '0');\nint capacity = count * 10;",False),
    ("if (c >= '0' && c <= '9') capacity = count * 10;",False),
])
def test_parse_signal_requires_decimal_append_or_real_io_parse(expression,expected):
    code='class Example { void run() {\n'+expression+'\n} }'
    result=explain_template(code,'JAVA',1,len(code.splitlines()))
    actual=next(signal['lines'] for signal in result['signals'] if signal['kind']=='parse')
    assert bool(actual) is expected
