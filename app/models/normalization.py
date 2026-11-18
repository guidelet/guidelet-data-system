"""Append-only source normalization and original scoring-record audit."""
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, ForeignKeyConstraint, Integer, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class NormalizationJournal(db.Model):
    __tablename__ = "normalization_journal"
    submissionId: Mapped[str] = mapped_column(ForeignKey("submission.id", ondelete="RESTRICT"), primary_key=True)
    rule: Mapped[str] = mapped_column(Text, primary_key=True)
    sha256Before: Mapped[str] = mapped_column(Text)
    sha256After: Mapped[str] = mapped_column(Text)
    originalCode: Mapped[str] = mapped_column(Text)
    originalCodeSizeBytes: Mapped[int | None] = mapped_column(Integer)
    pendingReview: Mapped[list] = mapped_column(JSONB)
    appliedAt: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class NormalizationScoreSnapshot(db.Model):
    __tablename__ = "normalization_score_snapshot"
    submissionId: Mapped[str] = mapped_column(Text, primary_key=True)
    rule: Mapped[str] = mapped_column(Text, primary_key=True)
    qualityScoreId: Mapped[str] = mapped_column(Text, primary_key=True)
    payload: Mapped[dict] = mapped_column(JSONB)
    createdAt: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (ForeignKeyConstraint(
        ["submissionId", "rule"], ["normalization_journal.submissionId", "normalization_journal.rule"], ondelete="RESTRICT"),)
