"""Allow a set to choose single-rater template confirmation."""
import sqlalchemy as sa
from alembic import op

revision = "d13600000010"
down_revision = "d13600000009"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("eval_set_scoring_config", sa.Column("template_agreement_mode", sa.Text(), server_default="dual", nullable=False))
    op.create_check_constraint(op.f("ck_eval_set_scoring_config_template_agreement_mode"), "eval_set_scoring_config",
                               "template_agreement_mode IN ('dual', 'single')")
    op.add_column("template_agreement", sa.Column("agreement_mode", sa.Text(), server_default="dual", nullable=False))
    op.add_column("template_agreement", sa.Column("confirmed_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(op.f("ck_template_agreement_agreement_mode"), "template_agreement", "agreement_mode IN ('dual', 'single')")
    op.drop_constraint(op.f("ck_template_agreement_different_raters"), "template_agreement", type_="check")
    op.create_check_constraint(op.f("ck_template_agreement_different_raters"), "template_agreement",
                               "agreement_mode <> 'dual' OR confirmed_by IS NULL OR confirmed_by <> proposed_by")
    op.create_check_constraint(op.f("ck_template_agreement_single_confirmation"), "template_agreement",
                               "agreement_mode <> 'single' OR confirmed_by IS NULL OR (confirmed_by = proposed_by AND confirmed_at IS NOT NULL)")


def downgrade():
    op.execute("LOCK TABLE template_agreement IN ACCESS EXCLUSIVE MODE")
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM template_agreement WHERE agreement_mode = 'single')")):
        raise RuntimeError("Single-rater template agreements exist")
    for name in ("single_confirmation", "different_raters", "agreement_mode"):
        op.drop_constraint(op.f(f"ck_template_agreement_{name}"), "template_agreement", type_="check")
    op.create_check_constraint(op.f("ck_template_agreement_different_raters"), "template_agreement",
                               "confirmed_by IS NULL OR confirmed_by <> proposed_by")
    op.drop_column("template_agreement", "confirmed_at")
    op.drop_column("template_agreement", "agreement_mode")
    op.drop_constraint(op.f("ck_eval_set_scoring_config_template_agreement_mode"), "eval_set_scoring_config", type_="check")
    op.drop_column("eval_set_scoring_config", "template_agreement_mode")
