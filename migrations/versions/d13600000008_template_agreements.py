"""Persist two-rater template agreement for each set member."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d13600000008"
down_revision = "d13600000007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "eval_set_scoring_config",
        sa.Column("eval_set_id", sa.Text(), sa.ForeignKey("eval_set.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("rubric_id", sa.Text(), sa.ForeignKey("rubric_config.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("require_template_agreement", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "template_agreement",
        sa.Column("eval_set_id", sa.Text(), primary_key=True),
        sa.Column("submission_id", sa.Text(), primary_key=True),
        sa.Column("proposed_by", sa.Text(), nullable=False),
        sa.Column("confirmed_by", sa.Text()),
        sa.Column("mask", JSONB(), nullable=False),
        sa.ForeignKeyConstraint(
            ["eval_set_id", "submission_id"],
            ["eval_set_member.evalSetId", "eval_set_member.submissionId"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "confirmed_by IS NULL OR confirmed_by <> proposed_by",
            name=op.f("ck_template_agreement_different_raters"),
        ),
    )


def downgrade():
    op.execute("LOCK TABLE template_agreement IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM template_agreement")):
        raise RuntimeError("Template agreements exist")
    op.drop_table("template_agreement")
    op.drop_table("eval_set_scoring_config")
