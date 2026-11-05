import alembic.command
import alembic.config
import alembic.script
import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.label import (
    Approach,
    ApproachConcept,
    DetectedTechnique,
    PerfExpectation,
    QualityScore,
    ReferenceImpl,
    TechniqueTransfer,
    TechniqueUsage,
)
from app.models.seed import BaseTechnique, Concept, RubricConfig
from app.models.types import (
    ComplexityKind,
    DataTier,
    Language,
    Level,
    License,
    OracleType,
    Retention,
    ScorerType,
    SourcePlatform,
    Verdict,
    VerificationStatus,
)
from app.models.types import TestKind as KindEnum
from app.models.types import TestOrigin as OriginEnum
from app.models.warehouse import Learner, Problem, Submission
from app.models.warehouse import TestCase as CaseModel
from app.models.warehouse import TestResult as ResultModel

REVISION = "b0a100000002"
PARENT = "c731e94b6201"
NEW_TABLES = {
    "test_case",
    "test_result",
    "approach",
    "approach_concept",
    "technique_usage",
    "technique_transfer",
    "reference_impl",
    "detected_technique",
    "perf_expectation",
}
NEW_ENUMS = {
    "test_kind_enum",
    "test_origin_enum",
    "oracle_type_enum",
    "retention_enum",
    "verification_status_enum",
    "fidelity_check_enum",
}


def _config(app):
    config = alembic.config.Config("migrations/alembic.ini")
    config.set_main_option("script_location", "migrations")
    config.set_main_option(
        "sqlalchemy.url",
        app.config["SQLALCHEMY_DATABASE_URI"].replace("%", "%%"),
    )
    return config


def _enum_names():
    with db.engine.connect() as connection:
        return {
            item["name"]
            for item in sa.inspect(connection).get_enums(schema=None)
        }


def _assert_reference_fk(present):
    with db.engine.connect() as connection:
        foreign_keys = sa.inspect(connection).get_foreign_keys("quality_score")
    found = [
        item
        for item in foreign_keys
        if item["constrained_columns"] == ["referenceImplId"]
    ]
    assert bool(found) is present
    if present:
        assert len(found) == 1
        assert found[0]["referred_table"] == "reference_impl"
        assert found[0]["options"]["ondelete"] == "RESTRICT"


def _add(session, obj):
    session.add(obj)
    session.flush()
    return obj


def _reject(session, action, marker):
    with pytest.raises(IntegrityError) as exc, session.begin_nested():
        action()
    assert marker in str(exc.value)


def _problem(session, key):
    return _add(
        session,
        Problem(
            id=key,
            title="Test",
            statement="Test",
            tier=DataTier.BULK,
            sourcePlatform=SourcePlatform.CODENET,
            sourceId=key,
            license=License.MIT,
        ),
    )


def _approach(session, key, problem_id, **overrides):
    values = {
        "id": key,
        "problemId": problem_id,
        "nameVi": "Test",
        "ideaSummary": "Test",
        "isDominated": False,
        "teaches": "Test",
    }
    for axis in ("timeTypical", "timeWorst", "spaceWorst"):
        values.update(
            {
                f"{axis}Raw": "O(1)",
                f"{axis}Kind": ComplexityKind.POLYLOG,
                f"{axis}PolyExp": 0,
                f"{axis}LogExp": 0,
            }
        )
    values.update(overrides)
    return _add(session, Approach(**values))


def _case(session, key, problem_id, kind=KindEnum.MAIN, **overrides):
    values = {
        "id": key,
        "problemId": problem_id,
        "kind": kind,
        "input": "1\n",
        "expectedOutput": "1\n",
        "origin": OriginEnum.IMPORTED,
        "oracleType": OracleType.IMPORTED,
        "sourceCaseKey": key,
    }
    if kind == KindEnum.EDGE:
        values["edgeType"] = "boundary"
    if kind == KindEnum.PERF:
        values.update(
            expectedOutput=None,
            verdictOnly=True,
            oracleType=OracleType.NONE,
        )
    values.update(overrides)
    return _add(session, CaseModel(**values))


def _submission(session, key, problem_id):
    learner = _add(
        session,
        Learner(
            id=f"{key}-learner",
            source=SourcePlatform.CODENET,
            sourceUserId=f"{key}-user",
        ),
    )
    return _add(
        session,
        Submission(
            id=key,
            learnerId=learner.id,
            problemId=problem_id,
            source=SourcePlatform.CODENET,
            sourceSubmissionId=key,
            originalLanguage=Language.PYTHON,
            code="pass",
        ),
    )


def _reference(session, key, approach_id):
    return _add(
        session,
        ReferenceImpl(
            id=key,
            approachId=approach_id,
            language=Language.PYTHON,
            code="pass",
        ),
    )


def test_phase_one_migration_roundtrip(app):
    with app.app_context():
        db.session.remove()
        config = _config(app)
        script = alembic.script.ScriptDirectory.from_config(config)
        assert REVISION in {
            revision.revision for revision in script.walk_revisions(base="base", head="heads")
        }
        assert script.get_revision(REVISION).down_revision == PARENT

        alembic.command.downgrade(config, PARENT)
        try:
            with db.engine.connect() as connection:
                tables = set(sa.inspect(connection).get_table_names())
                current = connection.execute(
                    sa.text("SELECT version_num FROM alembic_version")
                ).scalar_one()
            assert current == PARENT
            assert NEW_TABLES.isdisjoint(tables)
            assert NEW_ENUMS.isdisjoint(_enum_names())
            assert "calibration_record" in tables
            _assert_reference_fk(False)
        finally:
            alembic.command.upgrade(config, "head")

        with db.engine.connect() as connection:
            inspector = sa.inspect(connection)
            tables = set(inspector.get_table_names())
            check_count = sum(
                len(inspector.get_check_constraints(name))
                for name in NEW_TABLES
            )
            foreign_key_count = sum(
                len(inspector.get_foreign_keys(name))
                for name in NEW_TABLES
            )
        assert NEW_TABLES <= tables
        assert NEW_ENUMS <= _enum_names()
        assert check_count == 13
        assert foreign_key_count == 16
        _assert_reference_fk(True)
        alembic.command.check(config)


def test_phase_one_migration_rejects_orphans(app):
    with app.app_context():
        db.session.remove()
        config = _config(app)
        alembic.command.downgrade(config, PARENT)
        try:
            with db.engine.begin() as connection:
                connection.execute(
                    sa.text(
                        'INSERT INTO rubric_config (id, "levelCount") '
                        "VALUES (:id, 3)"
                    ),
                    {"id": "bh0-orphan-rubric"},
                )
                for index, reference_id in enumerate(
                    ("bh0-orphan-ref-a", "bh0-orphan-ref-b")
                ):
                    connection.execute(
                        sa.text(
                            "INSERT INTO quality_score "
                            '(id, "referenceImplId", "scorerType", "scorerId", '
                            '"rubricConfigId", comparable) '
                            "VALUES (:id, :reference, 'SYSTEM', 'test', "
                            ":rubric, true)"
                        ),
                        {
                            "id": f"bh0-orphan-score-{index}",
                            "reference": reference_id,
                            "rubric": "bh0-orphan-rubric",
                        },
                    )

            with pytest.raises(RuntimeError) as exc:
                alembic.command.upgrade(config, REVISION)
            assert "bh0-orphan-ref-a" in str(exc.value)
            assert "bh0-orphan-ref-b" in str(exc.value)

            with db.engine.connect() as connection:
                rows = connection.execute(
                    sa.text(
                        'SELECT "referenceImplId" FROM quality_score '
                        'WHERE "rubricConfigId" = :rubric '
                        'ORDER BY "referenceImplId"'
                    ),
                    {"rubric": "bh0-orphan-rubric"},
                ).scalars().all()
                tables = set(sa.inspect(connection).get_table_names())
                current = connection.execute(
                    sa.text("SELECT version_num FROM alembic_version")
                ).scalar_one()
            assert rows == ["bh0-orphan-ref-a", "bh0-orphan-ref-b"]
            assert current == PARENT
            assert NEW_TABLES.isdisjoint(tables)
            assert NEW_ENUMS.isdisjoint(_enum_names())
        finally:
            with db.engine.begin() as connection:
                connection.execute(
                    sa.text(
                        'DELETE FROM quality_score WHERE "rubricConfigId" = :id'
                    ),
                    {"id": "bh0-orphan-rubric"},
                )
                connection.execute(
                    sa.text("DELETE FROM rubric_config WHERE id = :id"),
                    {"id": "bh0-orphan-rubric"},
                )
            alembic.command.upgrade(config, "head")


@pytest.mark.parametrize("kind", list(KindEnum))
def test_case_accepts_valid_kind(db_session, kind):
    problem = _problem(db_session, "bh0-p")
    case = _case(db_session, "bh0-case", problem.id, kind)
    assert case.kind == kind
    if kind != KindEnum.PERF:
        assert case.verdictOnly is False


@pytest.mark.parametrize(
    ("kind", "changes", "marker"),
    [
        (
            KindEnum.PERF,
            {"verdictOnly": False},
            "ck_test_case_kind_perf",
        ),
        (
            KindEnum.PERF,
            {"expectedOutput": "1"},
            "ck_test_case_kind_perf",
        ),
        (
            KindEnum.PERF,
            {"oracleType": OracleType.IMPORTED},
            "ck_test_case_kind_perf",
        ),
        (
            KindEnum.PERF,
            {"edgeType": "boundary"},
            "ck_test_case_kind_perf",
        ),
        (
            KindEnum.EDGE,
            {"edgeType": None},
            "ck_test_case_kind_edge",
        ),
        (
            KindEnum.EDGE,
            {"expectedOutput": None},
            "ck_test_case_kind_edge",
        ),
        (
            KindEnum.MAIN,
            {"edgeType": "boundary"},
            "ck_test_case_kind_main",
        ),
        (
            KindEnum.MAIN,
            {"expectedOutput": None},
            "ck_test_case_kind_main",
        ),
    ],
)
def test_case_rejects_invalid_kind(db_session, kind, changes, marker):
    problem = _problem(db_session, "bh0-p")
    _reject(
        db_session,
        lambda: _case(db_session, "bh0-case", problem.id, kind, **changes),
        marker,
    )


def test_case_source_key_unique_within_problem(db_session):
    first = _problem(db_session, "bh0-p1")
    second = _problem(db_session, "bh0-p2")
    _case(db_session, "bh0-case1", first.id, sourceCaseKey="shared")
    _case(db_session, "bh0-case2", second.id, sourceCaseKey="shared")
    _reject(
        db_session,
        lambda: _case(
            db_session, "bh0-case3", first.id, sourceCaseKey="shared"
        ),
        "uq_test_case_problemId",
    )


@pytest.mark.parametrize("verdict", [Verdict.AC, Verdict.CE])
def test_result_verdict(db_session, verdict):
    problem = _problem(db_session, "bh0-p")
    submission = _submission(db_session, "bh0-sub", problem.id)
    case = _case(db_session, "bh0-case", problem.id)

    def insert():
        return _add(
            db_session,
            ResultModel(
                submissionId=submission.id,
                testCaseId=case.id,
                problemId=problem.id,
                verdict=verdict,
            ),
        )

    if verdict == Verdict.CE:
        _reject(db_session, insert, "ck_test_result_verdict_not_ce")
    else:
        assert insert().verdict == Verdict.AC


@pytest.mark.parametrize("wrong_side", ["submission", "test_case"])
def test_result_composite_fk(db_session, wrong_side):
    first = _problem(db_session, "bh0-p1")
    second = _problem(db_session, "bh0-p2")
    submission = _submission(db_session, "bh0-sub", first.id)
    case = _case(db_session, "bh0-case", second.id)
    problem_id = second.id if wrong_side == "submission" else first.id
    marker = (
        "fk_test_result_submissionId_submission"
        if wrong_side == "submission"
        else "fk_test_result_testCaseId_test_case"
    )
    _reject(
        db_session,
        lambda: _add(
            db_session,
            ResultModel(
                submissionId=submission.id,
                testCaseId=case.id,
                problemId=problem_id,
                verdict=Verdict.AC,
            ),
        ),
        marker,
    )


@pytest.mark.parametrize("axis", ["timeTypical", "timeWorst", "spaceWorst"])
def test_approach_raw_not_null(db_session, axis):
    problem = _problem(db_session, "bh0-p")
    _reject(
        db_session,
        lambda: _approach(
            db_session, "bh0-a", problem.id, **{f"{axis}Raw": None}
        ),
        f"{axis}Raw",
    )


@pytest.mark.parametrize("axis", ["timeTypical", "timeWorst", "spaceWorst"])
@pytest.mark.parametrize("suffix", ["PolyExp", "LogExp"])
def test_approach_polylog_requires_exponents(db_session, axis, suffix):
    problem = _problem(db_session, "bh0-p")
    _reject(
        db_session,
        lambda: _approach(
            db_session, "bh0-a", problem.id, **{f"{axis}{suffix}": None}
        ),
        f"ck_approach_{axis}_polylog",
    )


@pytest.mark.parametrize("axis", ["timeTypical", "timeWorst", "spaceWorst"])
def test_approach_raw_requires_kind(db_session, axis):
    problem = _problem(db_session, "bh0-p")
    _reject(
        db_session,
        lambda: _approach(
            db_session, "bh0-a", problem.id, **{f"{axis}Kind": None}
        ),
        f"ck_approach_{axis}_kind_raw",
    )


@pytest.mark.parametrize(
    ("dominated", "with_target"),
    [(False, False), (True, True), (True, False), (False, True)],
)
def test_approach_dominated_check(db_session, dominated, with_target):
    problem = _problem(db_session, "bh0-p")
    target = _approach(db_session, "bh0-target", problem.id)

    def insert():
        return _approach(
            db_session,
            "bh0-a",
            problem.id,
            isDominated=dominated,
            dominatedById=target.id if with_target else None,
        )

    if dominated == with_target:
        approach = insert()
        assert approach.isDominated is dominated
        assert approach.retention == Retention.ACTIVE
        assert approach.verificationStatus == VerificationStatus.UNVERIFIED
    else:
        _reject(db_session, insert, "ck_approach_is_dominated")


def test_approach_dominated_target_must_share_problem(db_session):
    first = _problem(db_session, "bh0-p1")
    second = _problem(db_session, "bh0-p2")
    target = _approach(db_session, "bh0-target", second.id)
    _reject(
        db_session,
        lambda: _approach(
            db_session,
            "bh0-a",
            first.id,
            isDominated=True,
            dominatedById=target.id,
        ),
        "fk_approach_dominatedById_approach",
    )


def test_reference_unique_approach(db_session):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    _reference(db_session, "bh0-ref1", approach.id)
    _reject(
        db_session,
        lambda: _reference(db_session, "bh0-ref2", approach.id),
        "uq_reference_impl_approachId",
    )


def test_quality_score_reference_fk(db_session):
    _add(db_session, RubricConfig(id="bh0-rubric", levelCount=3))
    _reject(
        db_session,
        lambda: _add(
            db_session,
            QualityScore(
                id="bh0-score",
                referenceImplId="bh0-missing-reference",
                scorerType=ScorerType.SYSTEM,
                scorerId="test",
                rubricConfigId="bh0-rubric",
                comparable=True,
            ),
        ),
        "fk_quality_score_referenceImplId_reference_impl",
    )


def test_quality_score_reference_delete_restricted(db_session):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    reference = _reference(db_session, "bh0-ref", approach.id)
    _add(db_session, RubricConfig(id="bh0-rubric", levelCount=3))
    _add(
        db_session,
        QualityScore(
            id="bh0-score",
            referenceImplId=reference.id,
            scorerType=ScorerType.SYSTEM,
            scorerId="test",
            rubricConfigId="bh0-rubric",
            comparable=True,
        ),
    )
    _reject(
        db_session,
        lambda: db_session.execute(
            sa.delete(ReferenceImpl).where(ReferenceImpl.id == reference.id)
        ),
        "fk_quality_score_referenceImplId_reference_impl",
    )


@pytest.mark.parametrize(
    "verdict", [Verdict.AC, Verdict.TLE, Verdict.MLE, Verdict.WA]
)
def test_perf_expected_verdict(db_session, verdict):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    case = _case(db_session, "bh0-case", problem.id, KindEnum.PERF)

    def insert():
        return _add(
            db_session,
            PerfExpectation(
                approachId=approach.id,
                testCaseId=case.id,
                problemId=problem.id,
                expectedVerdict=verdict,
            ),
        )

    if verdict == Verdict.WA:
        _reject(db_session, insert, "ck_perf_expectation_expected_verdict")
    else:
        assert insert().expectedVerdict == verdict


@pytest.mark.parametrize("wrong_side", ["approach", "test_case"])
def test_perf_composite_fk(db_session, wrong_side):
    first = _problem(db_session, "bh0-p1")
    second = _problem(db_session, "bh0-p2")
    approach = _approach(db_session, "bh0-a", first.id)
    case = _case(db_session, "bh0-case", second.id, KindEnum.PERF)
    problem_id = second.id if wrong_side == "approach" else first.id
    marker = (
        "fk_perf_expectation_approachId_approach"
        if wrong_side == "approach"
        else "fk_perf_expectation_testCaseId_test_case"
    )
    _reject(
        db_session,
        lambda: _add(
            db_session,
            PerfExpectation(
                approachId=approach.id,
                testCaseId=case.id,
                problemId=problem_id,
                expectedVerdict=Verdict.AC,
            ),
        ),
        marker,
    )


@pytest.mark.parametrize("occurrences", [0, 1])
def test_detected_occurrences(db_session, occurrences):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    reference = _reference(db_session, "bh0-ref", approach.id)
    technique = _add(
        db_session, BaseTechnique(id="bh0-technique", nameVi="Test")
    )

    def insert():
        return _add(
            db_session,
            DetectedTechnique(
                referenceImplId=reference.id,
                techniqueId=technique.id,
                occurrences=occurrences,
            ),
        )

    if occurrences == 0:
        _reject(db_session, insert, "ck_detected_technique_occurrences")
    else:
        assert insert().occurrences == 1


@pytest.mark.parametrize(
    "association", [TechniqueUsage, TechniqueTransfer, DetectedTechnique]
)
def test_used_technique_delete_restricted(db_session, association):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    technique = _add(
        db_session, BaseTechnique(id="bh0-technique", nameVi="Test")
    )
    if association is DetectedTechnique:
        reference = _reference(db_session, "bh0-ref", approach.id)
        row = association(
            referenceImplId=reference.id,
            techniqueId=technique.id,
            occurrences=1,
        )
    else:
        row = association(approachId=approach.id, techniqueId=technique.id)
    _add(db_session, row)
    _reject(
        db_session,
        lambda: db_session.execute(
            sa.delete(BaseTechnique).where(BaseTechnique.id == technique.id)
        ),
        f"fk_{association.__tablename__}_techniqueId_base_technique",
    )


def test_approach_delete_cascades(db_session):
    problem = _problem(db_session, "bh0-p")
    approach = _approach(db_session, "bh0-a", problem.id)
    case = _case(db_session, "bh0-case", problem.id, KindEnum.PERF)
    concept = _add(
        db_session, Concept(id="bh0-concept", nameVi="Test", level=Level.L1)
    )
    technique = _add(
        db_session, BaseTechnique(id="bh0-technique", nameVi="Test")
    )
    reference = _reference(db_session, "bh0-ref", approach.id)
    db_session.add_all(
        [
            ApproachConcept(approachId=approach.id, conceptId=concept.id),
            TechniqueUsage(approachId=approach.id, techniqueId=technique.id),
            TechniqueTransfer(approachId=approach.id, techniqueId=technique.id),
            DetectedTechnique(
                referenceImplId=reference.id,
                techniqueId=technique.id,
                occurrences=1,
            ),
            PerfExpectation(
                approachId=approach.id,
                testCaseId=case.id,
                problemId=problem.id,
                expectedVerdict=Verdict.AC,
            ),
        ]
    )
    db_session.flush()

    targets = [
        (ApproachConcept, ApproachConcept.approachId == approach.id),
        (TechniqueUsage, TechniqueUsage.approachId == approach.id),
        (TechniqueTransfer, TechniqueTransfer.approachId == approach.id),
        (ReferenceImpl, ReferenceImpl.id == reference.id),
        (DetectedTechnique, DetectedTechnique.referenceImplId == reference.id),
        (PerfExpectation, PerfExpectation.approachId == approach.id),
    ]
    for model, predicate in targets:
        assert db_session.scalar(
            sa.select(sa.func.count()).select_from(model).where(predicate)
        ) == 1

    db_session.execute(
        sa.delete(Approach).where(Approach.id == approach.id)
    )
    db_session.flush()
    for model, predicate in targets:
        assert db_session.scalar(
            sa.select(sa.func.count()).select_from(model).where(predicate)
        ) == 0
    assert db_session.scalar(
        sa.select(sa.func.count()).select_from(CaseModel).where(
            CaseModel.id == case.id
        )
    ) == 1
    assert db_session.scalar(
        sa.select(sa.func.count()).select_from(BaseTechnique).where(
            BaseTechnique.id == technique.id
        )
    ) == 1


def test_test_result_delete_rules(db_session):
    problem = _problem(db_session, "bh0-p")
    submission = _submission(db_session, "bh0-sub", problem.id)
    case = _case(db_session, "bh0-case", problem.id)
    _add(
        db_session,
        ResultModel(
            submissionId=submission.id,
            testCaseId=case.id,
            problemId=problem.id,
            verdict=Verdict.AC,
        ),
    )
    _reject(
        db_session,
        lambda: db_session.execute(
            sa.delete(CaseModel).where(CaseModel.id == case.id)
        ),
        "fk_test_result_testCaseId_test_case",
    )
    db_session.execute(
        sa.delete(Submission).where(Submission.id == submission.id)
    )
    assert db_session.scalar(
        sa.select(sa.func.count()).select_from(ResultModel).where(
            ResultModel.submissionId == submission.id
        )
    ) == 0