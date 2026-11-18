"""Normalization audit schema only; data conversion requires a private manifest."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d13600000007"
down_revision = "d13600000006"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("normalization_journal",
        sa.Column("submissionId", sa.Text(), sa.ForeignKey("submission.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("rule", sa.Text(), primary_key=True),
        sa.Column("sha256Before", sa.Text(), nullable=False),
        sa.Column("sha256After", sa.Text(), nullable=False),
        sa.Column("originalCode", sa.Text(), nullable=False),
        sa.Column("originalCodeSizeBytes", sa.Integer(), nullable=True),
        sa.Column("pendingReview", postgresql.JSONB(), nullable=False),
        sa.Column("appliedAt", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False))
    op.create_table("normalization_score_snapshot",
        sa.Column("submissionId", sa.Text(), primary_key=True),
        sa.Column("rule", sa.Text(), primary_key=True),
        sa.Column("qualityScoreId", sa.Text(), primary_key=True),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("createdAt", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["submissionId", "rule"], ["normalization_journal.submissionId", "normalization_journal.rule"], ondelete="RESTRICT"))
    op.execute("""CREATE FUNCTION reject_normalization_audit_changes() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'Normalization audit is append-only'; END; $$""")
    for table in ("normalization_journal", "normalization_score_snapshot"):
        op.execute(f'CREATE TRIGGER immutable_audit BEFORE UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION reject_normalization_audit_changes()')


def downgrade():
    op.execute("LOCK TABLE normalization_journal, normalization_score_snapshot IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM normalization_journal")):
        raise RuntimeError("Normalization audit exists; refusing to discard snapshots or journal")
    op.drop_table("normalization_score_snapshot")
    op.drop_table("normalization_journal")
    op.execute("DROP FUNCTION reject_normalization_audit_changes()")
