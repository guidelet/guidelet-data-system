import alembic.command
import alembic.config
import pytest
from sqlalchemy.exc import IntegrityError

from app.models.eval import EvalSet
from app.models.label import Approach, CriterionScore, QualityScore, ReferenceImpl
from app.models.seed import BaseTechnique, Criterion, RubricConfig, RubricWeight
from app.models.types import (
    ComplexityKind,
    DataTier,
    EvalSetRole,
    Language,
    License,
    ScorerType,
    SourcePlatform,
)
from app.models.types import TestCoverage as CovEnum
from app.models.warehouse import Learner, Problem, Submission


def test_downgrade_upgrade_schema(app):
    with app.app_context():
        alembic_cfg = alembic.config.Config("migrations/alembic.ini")
        alembic_cfg.set_main_option("script_location", "migrations")
        url = app.config["SQLALCHEMY_DATABASE_URI"].replace("%", "%%")
        alembic_cfg.set_main_option("sqlalchemy.url", url)
        alembic.command.downgrade(alembic_cfg, "base")
        alembic.command.upgrade(alembic_cfg, "head")


def test_quality_score_xor_check_both_null(db_session):
    rc = RubricConfig(id="v1_qs1", levelCount=3)
    db_session.add(rc)
    db_session.flush()
    qs = QualityScore(
        id="QSC-01",
        scorerType=ScorerType.SYSTEM,
        scorerId="s1",
        rubricConfigId="v1_qs1",
        comparable=True,
        referenceImplId=None,
        submissionId=None,
    )
    db_session.add(qs)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "xor" in str(exc.value).lower()


def test_quality_score_xor_check_both_not_null(db_session):
    rc = RubricConfig(id="v1_qs2", levelCount=3)
    db_session.add(rc)
    db_session.flush()
    qs = QualityScore(
        id="QSC-02",
        scorerType=ScorerType.SYSTEM,
        scorerId="s1",
        rubricConfigId="v1_qs2",
        comparable=True,
        referenceImplId="ref1",
        submissionId="sub1",
    )
    db_session.add(qs)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "xor" in str(exc.value).lower()


def test_learner_unique_source_userid(db_session):
    l1 = Learner(id="l1_unq", source=SourcePlatform.CODENET, sourceUserId="u1_unq")
    l2 = Learner(id="l2_unq", source=SourcePlatform.CODENET, sourceUserId="u1_unq")
    db_session.add_all([l1, l2])
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "source_userid" in str(exc.value).lower()


def test_submission_unique_source_submission_id(db_session):
    l1 = Learner(id="l1_sub1", source=SourcePlatform.CODENET, sourceUserId="u1_sub1")
    l2 = Learner(id="l2_sub1", source=SourcePlatform.CODENET, sourceUserId="u2_sub1")
    p1 = Problem(
        id="p1_sub1",
        title="A",
        statement="B",
        tier=DataTier.BULK,
        sourcePlatform=SourcePlatform.CODENET,
        sourceId="s1_sub1",
        license=License.MIT,
        testCoverage=CovEnum.NONE,
        specialJudge=False,
    )
    db_session.add_all([l1, l2, p1])
    db_session.flush()

    s1 = Submission(
        id="s1_sub1",
        learnerId="l1_sub1",
        problemId="p1_sub1",
        source=SourcePlatform.CODENET,
        sourceSubmissionId="sub1_unq",
        originalLanguage=Language.PYTHON,
        code="A",
    )
    s2 = Submission(
        id="s2_sub1",
        learnerId="l2_sub1",
        problemId="p1_sub1",
        source=SourcePlatform.CODENET,
        sourceSubmissionId="sub1_unq",
        originalLanguage=Language.PYTHON,
        code="B",
    )
    db_session.add_all([s1, s2])
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "source_submission_id" in str(exc.value).lower()


def test_submission_unique_id_problem_id(db_session):
    l1 = Learner(id="l1_sub2", source=SourcePlatform.CODENET, sourceUserId="u1_sub2")
    p1 = Problem(
        id="p1_sub2",
        title="A",
        statement="B",
        tier=DataTier.BULK,
        sourcePlatform=SourcePlatform.CODENET,
        sourceId="s1_sub2",
        license=License.MIT,
        testCoverage=CovEnum.NONE,
        specialJudge=False,
    )
    db_session.add_all([l1, p1])
    db_session.flush()

    s3 = Submission(
        id="s3_sub",
        learnerId="l1_sub2",
        problemId="p1_sub2",
        source=SourcePlatform.CODENET,
        sourceSubmissionId="sub3_unq",
        originalLanguage=Language.PYTHON,
        code="C",
    )
    s4 = Submission(
        id="s3_sub",
        learnerId="l1_sub2",
        problemId="p1_sub2",
        source=SourcePlatform.USACO,
        sourceSubmissionId="sub4_unq",
        originalLanguage=Language.PYTHON,
        code="D",
    )
    db_session.add_all([s3, s4])
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert (
        "id_problem_id" in str(exc.value).lower()
        or "pk_submission" in str(exc.value).lower()
    )


def test_criterion_score_fk_rubric_weight(db_session):
    rc = RubricConfig(id="v1_fk", levelCount=3)
    c1 = Criterion(id="c1_fk", nameVi="Test")
    rw = RubricWeight(rubricConfigId="v1_fk", criterionId="c1_fk", weight=1.0)
    db_session.add_all([rc, c1, rw])
    db_session.flush()

    problem = Problem(
        id="p1_criterion_fk",
        title="Test",
        statement="Test",
        tier=DataTier.BULK,
        sourcePlatform=SourcePlatform.CODENET,
        sourceId="p1_criterion_fk",
        license=License.MIT,
        testCoverage=CovEnum.NONE,
        specialJudge=False,
    )
    db_session.add(problem)
    db_session.flush()

    approach = Approach(
        id="p1_criterion_fk::test",
        problemId=problem.id,
        nameVi="Test",
        ideaSummary="Test",
        timeTypicalRaw="O(1)",
        timeTypicalKind=ComplexityKind.POLYLOG,
        timeTypicalPolyExp=0,
        timeTypicalLogExp=0,
        timeWorstRaw="O(1)",
        timeWorstKind=ComplexityKind.POLYLOG,
        timeWorstPolyExp=0,
        timeWorstLogExp=0,
        spaceWorstRaw="O(1)",
        spaceWorstKind=ComplexityKind.POLYLOG,
        spaceWorstPolyExp=0,
        spaceWorstLogExp=0,
        isDominated=False,
        teaches="Test",
    )
    db_session.add(approach)
    db_session.flush()

    reference = ReferenceImpl(
        id="ref1",
        approachId=approach.id,
        language=Language.PYTHON,
        code="pass",
    )
    db_session.add(reference)
    db_session.flush()

    qs = QualityScore(
        id="QS1_fk",
        scorerType=ScorerType.SYSTEM,
        scorerId="s1",
        rubricConfigId="v1_fk",
        comparable=True,
        submissionId=None,
        referenceImplId="ref1",
    )
    db_session.add(qs)
    db_session.flush()

    cs_valid = CriterionScore(
        qualityScoreId="QS1_fk", criterionId="c1_fk", rubricConfigId="v1_fk", score=3
    )
    db_session.add(cs_valid)
    db_session.flush()

    c2 = Criterion(id="c2_fk", nameVi="Test 2")
    db_session.add(c2)
    db_session.flush()
    cs_invalid = CriterionScore(
        qualityScoreId="QS1_fk", criterionId="c2_fk", rubricConfigId="v1_fk", score=3
    )
    db_session.add(cs_invalid)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert (
        "fk_" in str(exc.value).lower()
        or "violates foreign key" in str(exc.value).lower()
    )


def test_eval_set_role_parent_check_gold(db_session):
    es_gold_invalid = EvalSet(
        id="e1_role",
        role=EvalSetRole.GOLD,
        parentSetId="some_id",
        randomSeed=1,
        scriptGitSha="sha",
        manifest={},
    )
    db_session.add(es_gold_invalid)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "role_gold" in str(exc.value).lower()


def test_eval_set_role_parent_check_cal(db_session):
    es_cal_invalid = EvalSet(
        id="e2_role",
        role=EvalSetRole.CAL0,
        parentSetId=None,
        randomSeed=1,
        scriptGitSha="sha",
        manifest={},
    )
    db_session.add(es_cal_invalid)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "role_gold" in str(exc.value).lower()


def test_complexity_check_kind_raw(db_session):
    bt = BaseTechnique(
        id="bt1",
        nameVi="Test",
        timeTypicalKind=ComplexityKind.POLYLOG,
        timeTypicalRaw=None,
    )
    db_session.add(bt)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "kind_raw" in str(exc.value).lower()


def test_complexity_check_polylog_exponents(db_session):
    bt = BaseTechnique(
        id="bt2",
        nameVi="Test2",
        timeTypicalKind=ComplexityKind.POLYLOG,
        timeTypicalRaw="O(N)",
        timeTypicalPolyExp=None,
        timeTypicalLogExp=None,
    )
    db_session.add(bt)
    with pytest.raises(IntegrityError) as exc:
        db_session.commit()
    assert "polylog" in str(exc.value).lower()