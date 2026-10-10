import pytest
from sqlalchemy.exc import IntegrityError
from app.models.types import ComplexityKind, DataTier, SourcePlatform, License, TestCoverage as CovEnum
from app.models.seed import BaseTechnique, RubricConfig
from app.models.warehouse import Problem
from app.models.label import QualityScore

def test_complexity_check_kind_raw(db_session):
    bt = BaseTechnique(
        id="bt1", nameVi="Test",
        timeTypicalKind=ComplexityKind.POLYLOG,
        timeTypicalRaw=None  # Lỗi vì Kind có giá trị nhưng Raw bị NULL
    )
    db_session.add(bt)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "ck_base_technique_timetypical_kind_raw" in str(exc.value).lower()

def test_complexity_check_polylog_exponents(db_session):
    bt = BaseTechnique(
        id="bt2", nameVi="Test2",
        timeTypicalKind=ComplexityKind.POLYLOG,
        timeTypicalRaw="O(N)",
        timeTypicalPolyExp=None, # Thiếu số mũ (bắt buộc khi Kind = POLYLOG)
        timeTypicalLogExp=None
    )
    db_session.add(bt)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "ck_base_technique_timetypical_polylog" in str(exc.value).lower()

def test_quality_score_xor_check(db_session):
    rc = RubricConfig(id="v1.0", levelCount=3)
    db_session.add(rc)
    db_session.flush()

    qs = QualityScore(
        id="QSC2026-0001",
        scorerType="SYSTEM",
        scorerId="scorer1",
        rubricConfigId="v1.0",
        comparable=True,
        # Lỗi XOR: Cả hai không được cùng NULL hoặc cùng NOT NULL
        referenceImplId=None,
        submissionId=None
    )
    db_session.add(qs)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "ck_quality_score_xor" in str(exc.value).lower()

def test_problem_unique_natural_key(db_session):
    p1 = Problem(
        id="prob1", title="A", statement="B", tier=DataTier.BULK,
        sourcePlatform=SourcePlatform.CODENET, sourceId="s1", license=License.MIT,
        testCoverage=CovEnum.NONE, specialJudge=False
    )
    p2 = Problem(
        id="prob2", title="C", statement="D", tier=DataTier.BULK,
        sourcePlatform=SourcePlatform.CODENET, sourceId="s1", # Cố tình trùng khóa tự nhiên
        license=License.MIT, testCoverage=CovEnum.NONE, specialJudge=False
    )
    db_session.add_all([p1, p2])
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "uq_problem_source_platform_id" in str(exc.value).lower()