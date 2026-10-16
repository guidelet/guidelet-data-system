"""Add phase-one warehouse and label models.

Revision ID: b0a100000002
Revises: c731e94b6201
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "b0a100000002"
down_revision = "c731e94b6201"
branch_labels = None
depends_on = None


TEST_KIND = postgresql.ENUM(
    "MAIN", "EDGE", "PERF", name="test_kind_enum", create_type=False
)
TEST_ORIGIN = postgresql.ENUM(
    "IMPORTED", "AUTHORED", "GENERATED",
    name="test_origin_enum", create_type=False,
)
ORACLE_TYPE = postgresql.ENUM(
    "CONSENSUS", "LLM", "NONE", "IMPORTED",
    name="oracle_type_enum", create_type=False,
)
RETENTION = postgresql.ENUM(
    "ACTIVE", "RETIRED", name="retention_enum", create_type=False
)
VERIFICATION_STATUS = postgresql.ENUM(
    "UNVERIFIED", "VERIFIED",
    name="verification_status_enum", create_type=False,
)
FIDELITY_CHECK = postgresql.ENUM(
    "PASSED", "INCOMPLETE", "FLAGGED",
    name="fidelity_check_enum", create_type=False,
)

NEW_ENUMS = (
    TEST_KIND,
    TEST_ORIGIN,
    ORACLE_TYPE,
    RETENTION,
    VERIFICATION_STATUS,
    FIDELITY_CHECK,
)

LEVEL = postgresql.ENUM(
    "L1", "L2", "L3", "L4", "L5", name="level_enum", create_type=False
)
LANGUAGE = postgresql.ENUM(
    "C", "CPP", "JAVA", "PYTHON", name="language_enum", create_type=False
)
VERDICT = postgresql.ENUM(
    "AC", "WA", "RTE", "OLE", "TLE", "MLE", "ILE", "IE", "SKIPPED", "CE",
    name="verdict_enum", create_type=False,
)
COMPLEXITY_KIND = postgresql.ENUM(
    "POLYLOG", "EXPONENTIAL", "MULTIVARIATE", "UNKNOWN",
    name="complexity_kind_enum", create_type=False,
)


def _complexity_columns(axis):
    return (
        sa.Column(f"{axis}Raw", sa.Text(), nullable=False),
        sa.Column(f"{axis}PolyExp", sa.Numeric(6, 3), nullable=True),
        sa.Column(f"{axis}LogExp", sa.SmallInteger(), nullable=True),
        sa.Column(f"{axis}Kind", COMPLEXITY_KIND, nullable=True),
    )


def _complexity_checks(axis):
    return (
        sa.CheckConstraint(
            f'("{axis}Kind" IS NULL) = ("{axis}Raw" IS NULL)',
            name=op.f(f"ck_approach_{axis}_kind_raw"),
        ),
        sa.CheckConstraint(
            f'"{axis}Kind" IS DISTINCT FROM \'POLYLOG\' OR '
            f'("{axis}PolyExp" IS NOT NULL AND "{axis}LogExp" IS NOT NULL)',
            name=op.f(f"ck_approach_{axis}_polylog"),
        ),
    )


def upgrade():
    bind = op.get_bind()
    for enum_type in NEW_ENUMS:
        enum_type.create(bind, checkfirst=False)

    op.create_table(
        "test_case",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("problemId", sa.Text(), nullable=False),
        sa.Column("kind", TEST_KIND, nullable=False),
        sa.Column("input", sa.Text(), nullable=False),
        sa.Column("expectedOutput", sa.Text(), nullable=True),
        sa.Column(
            "verdictOnly", sa.Boolean(), server_default="false", nullable=False
        ),
        sa.Column("edgeType", sa.Text(), nullable=True),
        sa.Column("origin", TEST_ORIGIN, nullable=False),
        sa.Column("oracleType", ORACLE_TYPE, nullable=False),
        sa.Column("originNote", sa.Text(), nullable=True),
        sa.Column("sourceCaseKey", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "kind <> 'PERF' OR "
            '("verdictOnly" AND "expectedOutput" IS NULL '
            'AND "oracleType" = \'NONE\' AND "edgeType" IS NULL)',
            name=op.f("ck_test_case_kind_perf"),
        ),
        sa.CheckConstraint(
            "kind <> 'EDGE' OR "
            '("edgeType" IS NOT NULL AND "expectedOutput" IS NOT NULL)',
            name=op.f("ck_test_case_kind_edge"),
        ),
        sa.CheckConstraint(
            "kind <> 'MAIN' OR "
            '("edgeType" IS NULL AND "expectedOutput" IS NOT NULL)',
            name=op.f("ck_test_case_kind_main"),
        ),
        sa.ForeignKeyConstraint(
            ["problemId"], ["problem.id"],
            name=op.f("fk_test_case_problemId_problem"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_test_case")),
        sa.UniqueConstraint(
            "problemId", "sourceCaseKey", name=op.f("uq_test_case_problemId")
        ),
        sa.UniqueConstraint("id", "problemId", name=op.f("uq_test_case_id")),
    )

    op.create_table(
        "test_result",
        sa.Column("submissionId", sa.Text(), nullable=False),
        sa.Column("testCaseId", sa.Text(), nullable=False),
        sa.Column("problemId", sa.Text(), nullable=False),
        sa.Column("verdict", VERDICT, nullable=False),
        sa.Column("runtimeMs", sa.Integer(), nullable=True),
        sa.Column("memoryKb", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "verdict <> 'CE'", name=op.f("ck_test_result_verdict_not_ce")
        ),
        sa.ForeignKeyConstraint(
            ["submissionId", "problemId"],
            ["submission.id", "submission.problemId"],
            name=op.f("fk_test_result_submissionId_submission"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["testCaseId", "problemId"],
            ["test_case.id", "test_case.problemId"],
            name=op.f("fk_test_result_testCaseId_test_case"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "submissionId", "testCaseId", name=op.f("pk_test_result")
        ),
    )

    op.create_table(
        "approach",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("problemId", sa.Text(), nullable=False),
        sa.Column("nameVi", sa.Text(), nullable=False),
        sa.Column("ideaSummary", sa.Text(), nullable=False),
        sa.Column("prerequisiteLevel", LEVEL, nullable=True),
        *_complexity_columns("timeTypical"),
        *_complexity_columns("timeWorst"),
        *_complexity_columns("spaceWorst"),
        sa.Column("isDominated", sa.Boolean(), nullable=False),
        sa.Column("dominatedById", sa.Text(), nullable=True),
        sa.Column(
            "retention", RETENTION, server_default="ACTIVE", nullable=False
        ),
        sa.Column("teaches", sa.Text(), nullable=False),
        sa.Column("worstCaseNote", sa.Text(), nullable=True),
        sa.Column(
            "verificationStatus", VERIFICATION_STATUS,
            server_default="UNVERIFIED", nullable=False,
        ),
        *_complexity_checks("timeTypical"),
        *_complexity_checks("timeWorst"),
        *_complexity_checks("spaceWorst"),
        sa.CheckConstraint(
            '"isDominated" = ("dominatedById" IS NOT NULL)',
            name=op.f("ck_approach_is_dominated"),
        ),
        sa.ForeignKeyConstraint(
            ["problemId"], ["problem.id"],
            name=op.f("fk_approach_problemId_problem"), ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["dominatedById", "problemId"],
            ["approach.id", "approach.problemId"],
            name=op.f("fk_approach_dominatedById_approach"), ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approach")),
        sa.UniqueConstraint("id", "problemId", name=op.f("uq_approach_id")),
    )

    op.create_table(
        "approach_concept",
        sa.Column("approachId", sa.Text(), nullable=False),
        sa.Column("conceptId", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["approachId"], ["approach.id"],
            name=op.f("fk_approach_concept_approachId_approach"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["conceptId"], ["concept.id"],
            name=op.f("fk_approach_concept_conceptId_concept"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "approachId", "conceptId", name=op.f("pk_approach_concept")
        ),
    )

    op.create_table(
        "technique_usage",
        sa.Column("approachId", sa.Text(), nullable=False),
        sa.Column("techniqueId", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["approachId"], ["approach.id"],
            name=op.f("fk_technique_usage_approachId_approach"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["techniqueId"], ["base_technique.id"],
            name=op.f("fk_technique_usage_techniqueId_base_technique"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "approachId", "techniqueId", name=op.f("pk_technique_usage")
        ),
    )

    op.create_table(
        "technique_transfer",
        sa.Column("approachId", sa.Text(), nullable=False),
        sa.Column("techniqueId", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["approachId"], ["approach.id"],
            name=op.f("fk_technique_transfer_approachId_approach"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["techniqueId"], ["base_technique.id"],
            name=op.f("fk_technique_transfer_techniqueId_base_technique"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "approachId", "techniqueId", name=op.f("pk_technique_transfer")
        ),
    )

    op.create_table(
        "reference_impl",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("approachId", sa.Text(), nullable=False),
        sa.Column("language", LANGUAGE, nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("fidelityCheck", FIDELITY_CHECK, nullable=True),
        sa.Column("fidelityNote", sa.Text(), nullable=True),
        sa.Column("reviewedBy", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["approachId"], ["approach.id"],
            name=op.f("fk_reference_impl_approachId_approach"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reference_impl")),
        sa.UniqueConstraint(
            "approachId", name=op.f("uq_reference_impl_approachId")
        ),
    )

    op.create_table(
        "detected_technique",
        sa.Column("referenceImplId", sa.Text(), nullable=False),
        sa.Column("techniqueId", sa.Text(), nullable=False),
        sa.Column("occurrences", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "occurrences >= 1", name=op.f("ck_detected_technique_occurrences")
        ),
        sa.ForeignKeyConstraint(
            ["referenceImplId"], ["reference_impl.id"],
            name=op.f("fk_detected_technique_referenceImplId_reference_impl"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["techniqueId"], ["base_technique.id"],
            name=op.f("fk_detected_technique_techniqueId_base_technique"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "referenceImplId", "techniqueId", name=op.f("pk_detected_technique")
        ),
    )

    op.create_table(
        "perf_expectation",
        sa.Column("approachId", sa.Text(), nullable=False),
        sa.Column("testCaseId", sa.Text(), nullable=False),
        sa.Column("problemId", sa.Text(), nullable=False),
        sa.Column("expectedVerdict", VERDICT, nullable=False),
        sa.CheckConstraint(
            '"expectedVerdict" IN (\'AC\', \'TLE\', \'MLE\')',
            name=op.f("ck_perf_expectation_expected_verdict"),
        ),
        sa.ForeignKeyConstraint(
            ["approachId", "problemId"],
            ["approach.id", "approach.problemId"],
            name=op.f("fk_perf_expectation_approachId_approach"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["testCaseId", "problemId"],
            ["test_case.id", "test_case.problemId"],
            name=op.f("fk_perf_expectation_testCaseId_test_case"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "approachId", "testCaseId", name=op.f("pk_perf_expectation")
        ),
    )

    orphans = bind.execute(
        sa.text(
            'SELECT DISTINCT qs."referenceImplId" '
            "FROM quality_score AS qs "
            'LEFT JOIN reference_impl AS ri ON ri.id = qs."referenceImplId" '
            'WHERE qs."referenceImplId" IS NOT NULL AND ri.id IS NULL '
            'ORDER BY qs."referenceImplId"'
        )
    ).scalars().all()
    if orphans:
        raise RuntimeError(
            "Cannot add quality_score.referenceImplId foreign key; "
            f"orphan referenceImplId values: {orphans!r}"
        )

    op.create_foreign_key(
        op.f("fk_quality_score_referenceImplId_reference_impl"),
        "quality_score",
        "reference_impl",
        ["referenceImplId"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade():
    op.drop_constraint(
        op.f("fk_quality_score_referenceImplId_reference_impl"),
        "quality_score",
        type_="foreignkey",
    )
    op.drop_table("perf_expectation")
    op.drop_table("detected_technique")
    op.drop_table("reference_impl")
    op.drop_table("technique_transfer")
    op.drop_table("technique_usage")
    op.drop_table("approach_concept")
    op.drop_table("approach")
    op.drop_table("test_result")
    op.drop_table("test_case")

    bind = op.get_bind()
    for enum_type in reversed(NEW_ENUMS):
        enum_type.drop(bind, checkfirst=False)