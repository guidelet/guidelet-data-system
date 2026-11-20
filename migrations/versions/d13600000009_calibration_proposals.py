"""Create persistent calibration proposals and the practice-only evaluation role."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "d13600000009"
down_revision = "d13600000008"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eval_set_role_enum ADD VALUE IF NOT EXISTS 'CALIBRATION'")
    op.create_table(
        "calibration_proposal",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("target_set_id", sa.Text(), nullable=False, unique=True),
        sa.Column("gold_set_id", sa.Text(), sa.ForeignKey("eval_set.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_set_id", sa.Text(), sa.ForeignKey("eval_set.id", ondelete="RESTRICT")),
        sa.Column("plan", JSONB(), nullable=False),
        sa.Column("review", JSONB(), nullable=False),
    )


def downgrade():
    op.execute("LOCK TABLE calibration_proposal, eval_set IN ACCESS EXCLUSIVE MODE")
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT count(*) FROM calibration_proposal")) or conn.scalar(
        sa.text("SELECT count(*) FROM eval_set WHERE role::text='CALIBRATION'")
    ):
        raise RuntimeError("Calibration proposals or practice sets exist")
    op.drop_table("calibration_proposal")
    op.drop_constraint(op.f("ck_eval_set_role_gold"), "eval_set", type_="check")
    op.execute("ALTER TYPE eval_set_role_enum RENAME TO eval_set_role_enum_practice")
    op.execute("CREATE TYPE eval_set_role_enum AS ENUM ('GOLD','CAL0','CALA','CALB','CALC','CALD')")
    op.execute("ALTER TABLE eval_set ALTER COLUMN role TYPE eval_set_role_enum USING role::text::eval_set_role_enum")
    op.execute("DROP TYPE eval_set_role_enum_practice")
    op.create_check_constraint(op.f("ck_eval_set_role_gold"), "eval_set", """(role = 'GOLD') = ("parentSetId" IS NULL)""")
