from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Text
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
