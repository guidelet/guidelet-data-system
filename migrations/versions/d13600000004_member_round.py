"""Add nullable fixed calibration-member round; leave old members NULL."""
from alembic import op
import sqlalchemy as sa

revision = "d13600000004"
down_revision = "d13600000003"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("eval_set_member", sa.Column("round", sa.SmallInteger(), nullable=True))
    op.create_check_constraint(op.f("ck_eval_set_member_round"), "eval_set_member", '"round" IS NULL OR "round" IN (1, 2)')


def downgrade():
    if op.get_bind().scalar(sa.text('SELECT count(*) FROM eval_set_member WHERE "round" IS NOT NULL')):
        raise RuntimeError("Member rounds are in use; refusing downgrade without losing round data")
    op.drop_constraint(op.f("ck_eval_set_member_round"), "eval_set_member", type_="check")
    op.drop_column("eval_set_member", "round")
