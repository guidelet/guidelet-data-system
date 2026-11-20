from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    SmallInteger,
    Text,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.extensions import db
from app.models.types import EvalSetRole


class EvalSet(db.Model):
    __tablename__ = "eval_set"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    role: Mapped[EvalSetRole] = mapped_column(
        SQLEnum(EvalSetRole, name="eval_set_role_enum", native_enum=True)
    )
    parentSetId: Mapped[str | None] = mapped_column(
        ForeignKey("eval_set.id", ondelete="RESTRICT")
    )
    randomSeed: Mapped[int] = mapped_column(BigInteger)
    scriptGitSha: Mapped[str] = mapped_column(Text)
    manifest: Mapped[dict] = mapped_column(JSONB)
    createdAt: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            "(role = 'GOLD') = (\"parentSetId\" IS NULL)", name="role_gold"
        ),
    )


class EvalSetMember(db.Model):
    __tablename__ = "eval_set_member"
    evalSetId: Mapped[str] = mapped_column(
        ForeignKey("eval_set.id", ondelete="CASCADE"), primary_key=True
    )
    submissionId: Mapped[str] = mapped_column(
        ForeignKey("submission.id", ondelete="RESTRICT"), primary_key=True
    )
    langGroup: Mapped[str] = mapped_column(Text)
    statusGroup: Mapped[str] = mapped_column(Text)
    codeSizeTercile: Mapped[int] = mapped_column(SmallInteger)
    errorPosition: Mapped[str] = mapped_column(Text)
    sparseCell: Mapped[bool] = mapped_column(Boolean, server_default="false")
    round: Mapped[int | None] = mapped_column(SmallInteger)

    __table_args__ = (
        CheckConstraint('"round" IS NULL OR "round" IN (1, 2)', name="round"),
        CheckConstraint(
            "\"langGroup\" IN ('C_CPP','JAVA','PYTHON')", name="lang_group"
        ),
        CheckConstraint(
            "\"statusGroup\" IN ('AC','ERR','TLE_MLE','CE')", name="status_group"
        ),
        CheckConstraint('"codeSizeTercile" BETWEEN 1 AND 3', name="code_size_tercile"),
        CheckConstraint(
            "\"errorPosition\" IN ('T1','T2','T3','UNSTABLE')", name="error_position"
        ),
    )


class CalibrationProposal(db.Model):
    __tablename__ = "calibration_proposal"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    target_set_id: Mapped[str] = mapped_column(Text, unique=True)
    gold_set_id: Mapped[str] = mapped_column(ForeignKey("eval_set.id", ondelete="RESTRICT"))
    created_set_id: Mapped[str | None] = mapped_column(ForeignKey("eval_set.id", ondelete="RESTRICT"))
    plan: Mapped[dict] = mapped_column(JSONB)
    review: Mapped[dict] = mapped_column(JSONB)
