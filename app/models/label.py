from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.extensions import db
from app.models.types import NaReason, ScorerType


class QualityScore(db.Model):
    __tablename__ = "quality_score"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    referenceImplId: Mapped[str | None] = mapped_column(Text)
    submissionId: Mapped[str | None] = mapped_column(
        ForeignKey("submission.id", ondelete="RESTRICT")
    )
    scorerType: Mapped[ScorerType] = mapped_column(
        SQLEnum(ScorerType, name="scorer_type_enum", native_enum=True)
    )
    scorerId: Mapped[str] = mapped_column(Text)
    rubricConfigId: Mapped[str] = mapped_column(
        ForeignKey("rubric_config.id", ondelete="RESTRICT")
    )
    weightedTotal: Mapped[float | None] = mapped_column(Float)
    comparable: Mapped[bool] = mapped_column(Boolean)
    scoredAt: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (
        CheckConstraint(
            '("referenceImplId" IS NULL) <> ("submissionId" IS NULL)', name="xor"
        ),
        CheckConstraint(
            '"weightedTotal" IS NULL OR ("weightedTotal" > 0 AND "weightedTotal" <= 1)',
            name="weighted",
        ),
        UniqueConstraint("id", "rubricConfigId", name="id_rubric"),
    )


class CriterionScore(db.Model):
    __tablename__ = "criterion_score"
    qualityScoreId: Mapped[str] = mapped_column(Text, primary_key=True)
    criterionId: Mapped[str] = mapped_column(Text, primary_key=True)
    rubricConfigId: Mapped[str] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(SmallInteger)
    naReason: Mapped[NaReason | None] = mapped_column(
        SQLEnum(NaReason, name="na_reason_enum", native_enum=True)
    )
    rationale: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (
        ForeignKeyConstraint(
            ["qualityScoreId", "rubricConfigId"],
            ["quality_score.id", "quality_score.rubricConfigId"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["rubricConfigId", "criterionId"],
            ["rubric_weight.rubricConfigId", "rubric_weight.criterionId"],
            ondelete="RESTRICT",
        ),
        CheckConstraint("score IS NULL OR score >= 1", name="score"),
        CheckConstraint('(score IS NULL) = ("naReason" IS NOT NULL)', name="na_reason"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="confidence"),
    )


class EvidenceLine(db.Model):
    __tablename__ = "evidence_line"
    qualityScoreId: Mapped[str] = mapped_column(Text, primary_key=True)
    criterionId: Mapped[str] = mapped_column(Text, primary_key=True)
    lineNumber: Mapped[int] = mapped_column(Integer, primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["qualityScoreId", "criterionId"],
            ["criterion_score.qualityScoreId", "criterion_score.criterionId"],
            ondelete="CASCADE",
        ),
        CheckConstraint('"lineNumber" >= 1', name="line_number"),
    )
