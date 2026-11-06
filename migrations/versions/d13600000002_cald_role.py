"""Add CALD without altering existing evaluation-set roles or records."""
from alembic import op
import sqlalchemy as sa

revision = "d13600000002"
down_revision = "d13600000001"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE eval_set_role_enum ADD VALUE IF NOT EXISTS 'CALD'")


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM eval_set WHERE role::text='CALD'")):
        raise RuntimeError("CALD is in use; downgrade would alter existing sets")
    # Rebind the unchanged check to the restored enum type (its parsed GOLD
    # literal otherwise retains the old type OID after ALTER TYPE RENAME).
    op.drop_constraint(op.f("ck_eval_set_role_gold"), "eval_set", type_="check")
    op.execute("ALTER TYPE eval_set_role_enum RENAME TO eval_set_role_enum_cald")
    op.execute("CREATE TYPE eval_set_role_enum AS ENUM ('GOLD','CAL0','CALA','CALB','CALC')")
    op.execute("ALTER TABLE eval_set ALTER COLUMN role TYPE eval_set_role_enum USING role::text::eval_set_role_enum")
    op.execute("DROP TYPE eval_set_role_enum_cald")
    op.create_check_constraint(op.f("ck_eval_set_role_gold"), "eval_set", '(role = \'GOLD\') = ("parentSetId" IS NULL)')
