"""Add calibration records and scoring ID sequences.

Revision ID: c731e94b6201
Revises: af9a6ca01001
"""

from alembic import op
import sqlalchemy as sa

revision = "c731e94b6201"
down_revision = "af9a6ca01001"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    sa.Sequence("quality_score_id_seq").create(bind)
    sa.Sequence("calibration_record_id_seq").create(bind)

    op.create_table(
        "calibration_record",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("qualityScoreId", sa.Text(), nullable=False),
        sa.Column("evalSetId", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("measurementNumber", sa.SmallInteger(), nullable=True),
        sa.Column("raterExperience", sa.Text(), nullable=True),
        sa.Column("freeNotes", sa.Text(), nullable=True),
        sa.Column("questionsAsked", sa.Text(), nullable=True),
        sa.Column("uncoveredNotes", sa.Text(), nullable=True),
        sa.Column("correctionOfId", sa.Text(), nullable=True),
        sa.Column(
            "submittedAt",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "createdAt",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "phase IN ('CAL-A','CAL-B','CAL-C','GOLD','SMOKE')",
            name=op.f("ck_calibration_record_phase"),
        ),
        sa.CheckConstraint(
            '"measurementNumber" BETWEEN 1 AND 3',
            name=op.f("ck_calibration_record_measurement_number"),
        ),
        sa.CheckConstraint(
            "(phase IN ('CAL-A','CAL-B','CAL-C')) "
            '= ("measurementNumber" IS NOT NULL)',
            name=op.f("ck_calibration_record_phase_measurement"),
        ),
        sa.ForeignKeyConstraint(
            ["qualityScoreId"],
            ["quality_score.id"],
            name=op.f(
                "fk_calibration_record_qualityScoreId_quality_score"
            ),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evalSetId"],
            ["eval_set.id"],
            name=op.f("fk_calibration_record_evalSetId_eval_set"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["correctionOfId"],
            ["calibration_record.id"],
            name=op.f(
                "fk_calibration_record_correctionOfId_calibration_record"
            ),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint(
            "id",
            name=op.f("pk_calibration_record"),
        ),
        sa.UniqueConstraint(
            "qualityScoreId",
            name=op.f("uq_calibration_record_qualityScoreId"),
        ),
        sa.UniqueConstraint(
            "correctionOfId",
            name=op.f("uq_calibration_record_correctionOfId"),
        ),
    )
    op.create_index(
        op.f("ix_calibration_record_evalSetId"),
        "calibration_record",
        ["evalSetId"],
        unique=False,
    )


def downgrade():
    op.drop_index(
        op.f("ix_calibration_record_evalSetId"),
        table_name="calibration_record",
    )
    op.drop_table("calibration_record")

    bind = op.get_bind()
    sa.Sequence("calibration_record_id_seq").drop(bind)
    sa.Sequence("quality_score_id_seq").drop(bind)