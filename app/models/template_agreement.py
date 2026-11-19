from sqlalchemy import Boolean, CheckConstraint, ForeignKey, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class TemplateAgreement(db.Model):
    __tablename__ = "template_agreement"
    eval_set_id: Mapped[str] = mapped_column(Text, primary_key=True)
    submission_id: Mapped[str] = mapped_column(Text, primary_key=True)
    proposed_by: Mapped[str] = mapped_column(Text)
    confirmed_by: Mapped[str | None] = mapped_column(Text)
    mask: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (
        ForeignKeyConstraint(
            ["eval_set_id", "submission_id"],
            ["eval_set_member.evalSetId", "eval_set_member.submissionId"],
            ondelete="CASCADE",
        ),
        CheckConstraint("confirmed_by IS NULL OR confirmed_by <> proposed_by", name="different_raters"),
    )



class EvalSetScoringConfig(db.Model):
    __tablename__ = "eval_set_scoring_config"
    eval_set_id: Mapped[str] = mapped_column(ForeignKey("eval_set.id", ondelete="CASCADE"), primary_key=True)
    rubric_id: Mapped[str] = mapped_column(ForeignKey("rubric_config.id", ondelete="RESTRICT"))
    require_template_agreement: Mapped[bool] = mapped_column(Boolean)
