"""Add the open-r1 license without changing existing enum values.

Revision ID: d13600000001
Revises: b0a100000002
"""

from alembic import op
import sqlalchemy as sa

revision = "d13600000001"
down_revision = "b0a100000002"
branch_labels = None
depends_on = None


def upgrade():
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE license_enum ADD VALUE IF NOT EXISTS 'OPENR1_ODC_BY'")


def downgrade():
    # Refuse to rewrite or delete ingested data. Empty-schema downgrade is clean.
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT count(*) FROM problem WHERE license::text = 'OPENR1_ODC_BY'")):
        raise RuntimeError("OPENR1_ODC_BY is in use; downgrade would alter existing data")
    op.execute("ALTER TYPE license_enum RENAME TO license_enum_openr1")
    op.execute("CREATE TYPE license_enum AS ENUM ('MIT', 'UNSTATED', 'CODEFORCES_TOS', 'CODENET')")
    op.execute('ALTER TABLE problem ALTER COLUMN license TYPE license_enum USING license::text::license_enum')
    op.execute("DROP TYPE license_enum_openr1")
