"""Widen exactly three calibration CHECKs; preserve all existing rows.

Explicit PR 2 exception approved by the user: only CAL-D/4 is added to the
previous valid combinations. No column, enum or data modification here.
"""
from alembic import op
import sqlalchemy as sa

revision = "d13600000003"
down_revision = "d13600000002"
branch_labels = None
depends_on = None

OLD = {
    "phase": "phase IN ('CAL-A','CAL-B','CAL-C','GOLD','SMOKE')",
    "measurement_number": '"measurementNumber" BETWEEN 1 AND 3',
    "phase_measurement": "(phase IN ('CAL-A','CAL-B','CAL-C')) = (\"measurementNumber\" IS NOT NULL)",
}
NEW = {
    "phase": "phase IN ('CAL-A','CAL-B','CAL-C','CAL-D','GOLD','SMOKE')",
    "measurement_number": '("measurementNumber" BETWEEN 1 AND 3) OR (phase = \'CAL-D\' AND "measurementNumber" = 4)',
    "phase_measurement": "(phase IN ('CAL-A','CAL-B','CAL-C') AND \"measurementNumber\" IS NOT NULL AND \"measurementNumber\" BETWEEN 1 AND 3) OR (phase = 'CAL-D' AND \"measurementNumber\" IS NOT NULL AND \"measurementNumber\" = 4) OR (phase IN ('GOLD','SMOKE') AND \"measurementNumber\" IS NULL)",
}


def _replace(definitions):
    # DDL already needs this lock; take it before the count so concurrent
    # scoring cannot produce a misleading before/after discrepancy.
    op.execute("LOCK TABLE calibration_record IN ACCESS EXCLUSIVE MODE")
    bind = op.get_bind()
    before = bind.scalar(sa.text("SELECT count(*) FROM calibration_record"))
    print(f"CALD_CONSTRAINT_ROWS before={before}")
    for suffix in definitions:
        op.drop_constraint(op.f("ck_calibration_record_" + suffix), "calibration_record", type_="check")
    for suffix, expression in definitions.items():
        op.create_check_constraint(op.f("ck_calibration_record_" + suffix), "calibration_record", expression)
    after = bind.scalar(sa.text("SELECT count(*) FROM calibration_record"))
    print(f"CALD_CONSTRAINT_ROWS after={after} unchanged={before == after}")
    if before != after:
        raise RuntimeError("calibration_record row count changed; transaction must roll back")


def upgrade():
    _replace(NEW)


def downgrade():
    op.execute("LOCK TABLE calibration_record IN ACCESS EXCLUSIVE MODE")
    used = op.get_bind().scalar(sa.text("SELECT count(*) FROM calibration_record WHERE phase='CAL-D' OR \"measurementNumber\"=4"))
    if used:
        raise RuntimeError("CAL-D/4 is in use; refusing downgrade without deleting or altering data")
    _replace(OLD)
