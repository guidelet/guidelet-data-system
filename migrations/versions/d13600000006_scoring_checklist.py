"""Nullable checklist audit; existing records remain NULL."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d13600000006"
down_revision = "d13600000005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("calibration_record", sa.Column("checklist", postgresql.JSONB(), nullable=True))


def downgrade():
    op.execute(sa.text("LOCK TABLE calibration_record IN ACCESS EXCLUSIVE MODE"))
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM calibration_record WHERE checklist IS NOT NULL")):
        raise RuntimeError("Checklist data exists; refusing to discard audit data")
    op.drop_column("calibration_record", "checklist")
