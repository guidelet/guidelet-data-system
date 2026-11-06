"""Add independent, human-verified problem-symbol reference; no data rewrite."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d13600000005"
down_revision = "d13600000004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "problem_symbol_lookup",
        sa.Column("problem_id", sa.Text(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("symbols", postgresql.JSONB(), nullable=False),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("source_reference", sa.Text(), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("verified_by", sa.Text()),
        sa.Column("verified_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("jsonb_typeof(symbols) = 'array'", name=op.f("ck_problem_symbol_lookup_symbols_array")),
        sa.CheckConstraint("(verified AND verified_by IS NOT NULL AND length(trim(verified_by)) > 0 AND verified_at IS NOT NULL) OR (NOT verified AND verified_by IS NULL AND verified_at IS NULL)", name=op.f("ck_problem_symbol_lookup_verification")),
    )


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM problem_symbol_lookup WHERE verified")):
        raise RuntimeError("Verified symbol references exist; refusing to discard human verification")
    op.drop_table("problem_symbol_lookup")
