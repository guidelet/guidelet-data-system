"""Parse seed complexity expressions without changing their original text."""

import math
import re
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction

from app.models.types import ComplexityKind

_NUMBER = r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_NAME = r"[A-Za-zΑ-Ωα-ω][A-Za-z0-9_Α-Ωα-ω]*'?"
_NAME_PATTERN = re.compile(_NAME)
_RESERVED_NAMES = {"log", "sqrt", "min", "max"}

_LEXEME = re.compile(
    rf"(?P<number>{_NUMBER})"
    r"|(?P<name>[^\W\d_]\w*'?)"
    r"|(?P<symbol>[^\s])"
)

_FACTOR = re.compile(
    rf"""
    (?:
        log
        (?:\s*\^\s*(?P<log_exp>{_NUMBER}))?
        \s*
        (?:
            \(\s*(?P<log_paren>{_NAME})\s*\)
            |
            (?P<log_name>{_NAME})
        )
        |
        sqrt\s*
        (?:
            \(\s*(?P<sqrt_paren>{_NAME})\s*\)
            |
            (?P<sqrt_name>{_NAME})
        )
        |
        (?P<variable>{_NAME})
        (?:\s*\^\s*(?P<poly_exp>{_NUMBER}))?
        |
        (?P<constant>{_NUMBER})
    )
    """,
    re.VERBOSE,
)

_WRAPPER = re.compile(r"O\s*\((.*)\)", re.DOTALL)
_SUPERSCRIPT_PATTERN = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ]+")
_SUPERSCRIPT_TRANSLATION = str.maketrans(
    "⁰¹²³⁴⁵⁶⁷⁸⁹ⁿ",
    "0123456789n",
)


class ComplexityStorageError(ValueError):
    """A POLYLOG result cannot be stored exactly in the agreed schema."""


@dataclass(frozen=True, slots=True)
class ComplexityValue:
    raw: str | None
    poly_exp: Decimal | None
    log_exp: int | None
    kind: ComplexityKind | None


def _normalize_for_parsing(body: str) -> str:
    body = _SUPERSCRIPT_PATTERN.sub(
        lambda match: "^" + match.group().translate(
            _SUPERSCRIPT_TRANSLATION
        ),
        body,
    )
    return (
        body.replace("×", "*")
        .replace("·", "*")
        .replace("⋅", "*")
        .replace("√", "sqrt ")
    )


def _variables(body: str) -> set[str]:
    variables = set()

    for token in _LEXEME.finditer(body):
        name = token.group("name")
        if name is None or name in _RESERVED_NAMES:
            continue
        if _NAME_PATTERN.fullmatch(name) is None:
            continue

        # A function name is not a variable; its arguments are scanned too.
        following = body[token.end():].lstrip()
        if following.startswith("("):
            continue

        variables.add(name)

    return variables


def _parenthesized_prefix(expression: str) -> str | None:
    if not expression.startswith("("):
        return None

    depth = 0
    for position, character in enumerate(expression):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return expression[1:position]

    return None


def _operand_has_variable(expression: str) -> bool:
    expression = expression.lstrip()

    parenthesized = _parenthesized_prefix(expression)
    if parenthesized is not None:
        return bool(_variables(parenthesized))

    token = _LEXEME.match(expression)
    if token is None:
        return False

    name = token.group("name")
    if name is None:
        return False

    following = expression[token.end():].lstrip()

    if following.startswith("("):
        argument = _parenthesized_prefix(following)
        return argument is not None and bool(_variables(argument))

    if name in {"log", "sqrt"}:
        return _operand_has_variable(following)

    return (
        name not in _RESERVED_NAMES
        and _NAME_PATTERN.fullmatch(name) is not None
    )


def _has_variable_exponent(body: str) -> bool:
    return any(
        _operand_has_variable(body[match.end():])
        for match in re.finditer(r"\^", body)
    )


def _skip_spaces(body: str, position: int) -> int:
    while position < len(body) and body[position].isspace():
        position += 1
    return position


def _parse_monomial(body: str) -> tuple[Fraction, int] | None:
    position = _skip_spaces(body, 0)
    poly_exp = Fraction(0)
    log_exp = 0
    factor_count = 0

    while position < len(body):
        if body[position] == "*":
            if factor_count == 0:
                return None
            position = _skip_spaces(body, position + 1)
            if position == len(body):
                return None

        factor = _FACTOR.match(body, position)
        if factor is None:
            return None

        log_name = factor.group("log_paren") or factor.group("log_name")
        sqrt_name = factor.group("sqrt_paren") or factor.group("sqrt_name")
        variable = factor.group("variable")
        name = log_name or sqrt_name or variable

        if name in _RESERVED_NAMES:
            return None

        if log_name is not None:
            exponent = Fraction(factor.group("log_exp") or "1")
            if exponent.denominator != 1:
                return None
            log_exp += exponent.numerator
        elif sqrt_name is not None:
            poly_exp += Fraction(1, 2)
        elif variable is not None:
            poly_exp += Fraction(factor.group("poly_exp") or "1")

        factor_count += 1
        factor_end = factor.end()
        position = _skip_spaces(body, factor_end)

        if position < len(body) and body[position] != "*":
            if position == factor_end:
                # Accept a numeric coefficient adjacent to its variable: 3n.
                adjacent_variable = _NAME_PATTERN.match(body, position)
                if (
                    factor.group("constant") is None
                    or adjacent_variable is None
                ):
                    return None

    if factor_count == 0:
        return None

    return poly_exp, log_exp


def _storage_value(
    raw: str,
    poly_exp: Fraction,
    log_exp: int,
) -> ComplexityValue:
    scaled_poly_exp = poly_exp * 1000

    if (
        scaled_poly_exp.denominator != 1
        or not 0 <= scaled_poly_exp <= 999999
        or not 0 <= log_exp <= 32767
    ):
        raise ComplexityStorageError(
            "POLYLOG cannot be stored exactly in numeric(6,3)/smallint: "
            f"polyExp={poly_exp}, logExp={log_exp}, Raw={raw!r}"
        )

    stored_poly_exp = Decimal(scaled_poly_exp.numerator).scaleb(-3)

    return ComplexityValue(
        raw=raw,
        poly_exp=stored_poly_exp,
        log_exp=log_exp,
        kind=ComplexityKind.POLYLOG,
    )


def parse_complexity(raw: str | float | None) -> ComplexityValue:
    """Apply the agreed classification rules in priority order.

    Fraction arithmetic keeps polynomial exponents exact until storage
    compatibility has been checked. The original Raw is never normalized.
    """
    if raw is None or isinstance(raw, float) and math.isnan(raw):
        return ComplexityValue(None, None, None, None)

    if not isinstance(raw, str):
        raise TypeError("Complexity Raw must be text, None, or NaN.")

    if not raw.strip():
        return ComplexityValue(None, None, None, None)

    wrapper = _WRAPPER.fullmatch(raw.strip())
    if wrapper is None:
        return ComplexityValue(
            raw, None, None, ComplexityKind.UNKNOWN
        )

    body = _normalize_for_parsing(wrapper.group(1))

    # Rule 1 takes precedence over the number of variables.
    if re.search(r"(?:\w|\))\s*!", body) or _has_variable_exponent(body):
        return ComplexityValue(
            raw, None, None, ComplexityKind.EXPONENTIAL
        )

    # Rule 2: distinct variable names are case-sensitive.
    if len(_variables(body)) >= 2:
        return ComplexityValue(
            raw, None, None, ComplexityKind.MULTIVARIATE
        )

    # Rule 3: nonnegative polynomial exponent and integer log exponent.
    monomial = _parse_monomial(body)
    if monomial is not None:
        return _storage_value(raw, *monomial)

    # Rule 4: retain expressions that cannot be classified.
    return ComplexityValue(
        raw, None, None, ComplexityKind.UNKNOWN
    )