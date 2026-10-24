from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.common.complexity import ComplexityStorageError, parse_complexity
from app.models.seed import BaseTechnique
from app.models.types import ComplexityKind

CASES = [
    ("O(1)", "POLYLOG", "0", 0),
    ("O(log V)", "POLYLOG", "0", 1),
    ("O(sqrt n)", "POLYLOG", "0.5", 0),
    ("O(√n)", "POLYLOG", "0.5", 0),
    ("O(n)", "POLYLOG", "1", 0),
    ("O(V²)", "POLYLOG", "2", 0),
    ("O(n^2)", "POLYLOG", "2", 0),
    ("O(n log n)", "POLYLOG", "1", 1),
    ("O(n log^2 n)", "POLYLOG", "1", 2),
    ("O(n log log n)", "UNKNOWN", None, None),
    ("O(α(n))", "UNKNOWN", None, None),
    ("O(2^n)", "EXPONENTIAL", None, None),
    ("O(n! × n)", "EXPONENTIAL", None, None),
    ("O(b^d)", "EXPONENTIAL", None, None),
    ("O(V+E)", "MULTIVARIATE", None, None),
    ("O(n*m)", "MULTIVARIATE", None, None),
    ("O(m)", "POLYLOG", "1", 0),
    ("O(k)", "POLYLOG", "1", 0),
    ("O(log² V)", "POLYLOG", "0", 2),
    ("O(n³)", "POLYLOG", "3", 0),
    ("O(n^1.5)", "POLYLOG", "1.5", 0),
    ("O(n^0.125)", "POLYLOG", "0.125", 0),
    ("O(3n)", "POLYLOG", "1", 0),
    ("O(3.5 * n^2 * log^2 n)", "POLYLOG", "2", 2),
    ("O(log(n))", "POLYLOG", "0", 1),
    ("O(sqrt(n))", "POLYLOG", "0.5", 0),
    ("O(2ⁿ × n)", "EXPONENTIAL", None, None),
    ("O(2^(n/2))", "EXPONENTIAL", None, None),
    ("O(n^n)", "EXPONENTIAL", None, None),
    ("O(2^n * m)", "EXPONENTIAL", None, None),
    ("O(n! * m)", "EXPONENTIAL", None, None),
    ("O((V + E) log V)", "MULTIVARIATE", None, None),
    ("O(n log m)", "MULTIVARIATE", None, None),
    ("O(n^-1)", "UNKNOWN", None, None),
    ("O(log^-1 n)", "UNKNOWN", None, None),
    ("O(log^0.5 n)", "UNKNOWN", None, None),
    ("O(n + n)", "UNKNOWN", None, None),
    ("O(n*)", "UNKNOWN", None, None),
    ("O(n**n)", "UNKNOWN", None, None),
    ("Không chuẩn hóa", "UNKNOWN", None, None),
    ("N/A — phụ thuộc dữ liệu", "UNKNOWN", None, None),
    ("O(tổng độ dài)", "UNKNOWN", None, None),
    ("  O(n log n)  ", "POLYLOG", "1", 1),
    ("O(n^999.999)", "POLYLOG", "999.999", 0),
    ("O(log^32767 n)", "POLYLOG", "0", 32767),
    ("O(n^0.0001 * n^0.9999)", "POLYLOG", "1", 0),
    (None, None, None, None),
    ("", None, None, None),
    (" \t\n ", None, None, None),
    (float("nan"), None, None, None),
]


@pytest.mark.parametrize(
    ("raw", "expected_kind", "expected_poly_exp", "expected_log_exp"),
    CASES,
)
def test_complexity_postgresql_round_trip(
    db_session,
    raw,
    expected_kind,
    expected_poly_exp,
    expected_log_exp,
):
    parsed = parse_complexity(raw)

    kind = (
        None
        if expected_kind is None
        else ComplexityKind(expected_kind)
    )
    poly_exp = (
        None
        if expected_poly_exp is None
        else Decimal(expected_poly_exp)
    )
    expected_raw = None if expected_kind is None else raw

    assert parsed.raw == expected_raw
    assert parsed.kind == kind
    assert parsed.poly_exp == poly_exp
    assert parsed.log_exp == expected_log_exp

    technique_id = f"complexity-test-{uuid4()}"
    technique = BaseTechnique(
        id=technique_id,
        nameVi="Complexity parser regression",
        timeTypicalRaw=parsed.raw,
        timeTypicalPolyExp=parsed.poly_exp,
        timeTypicalLogExp=parsed.log_exp,
        timeTypicalKind=parsed.kind,
    )
    db_session.add(technique)
    db_session.flush()
    db_session.expire(technique)

    stored = db_session.get(BaseTechnique, technique_id)

    assert stored is not None
    assert stored.timeTypicalRaw == expected_raw
    assert stored.timeTypicalKind == kind
    assert stored.timeTypicalPolyExp == poly_exp
    assert stored.timeTypicalLogExp == expected_log_exp


@pytest.mark.parametrize(
    "raw",
    [
        "O(n^0.0001)",
        "O(n^1000)",
        "O(log^32768 n)",
        "O(n^999.999 * n^0.001)",
        "O(log^32767 n * log n)",
    ],
)
def test_unrepresentable_exponents_refuse_before_insert(db_session, raw):
    count_query = select(func.count()).select_from(BaseTechnique)
    count_before = db_session.execute(count_query).scalar_one()

    with pytest.raises(
        ComplexityStorageError,
        match=r"numeric\(6,3\)/smallint",
    ):
        parsed = parse_complexity(raw)
        db_session.add(
            BaseTechnique(
                id=f"complexity-rejected-{uuid4()}",
                nameVi="Must not be inserted",
                timeTypicalRaw=parsed.raw,
                timeTypicalPolyExp=parsed.poly_exp,
                timeTypicalLogExp=parsed.log_exp,
                timeTypicalKind=parsed.kind,
            )
        )
        db_session.flush()

    count_after = db_session.execute(count_query).scalar_one()
    assert count_after == count_before