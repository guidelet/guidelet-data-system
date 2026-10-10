from typing import Optional
from decimal import Decimal
from datetime import datetime
from sqlalchemy import String, SmallInteger, Integer, Boolean, CheckConstraint, ForeignKey, UniqueConstraint, DateTime, \
    Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB
from app.extensions import db
from app.models.types import Level, DataTier, SourcePlatform, License, TestCoverage, ComplexityKind, Language, Verdict, \
    complexity_columns, complexity_checks


class Problem(db.Model):
    __tablename__ = "problem"
    id: Mapped[str] = mapped_column(String, primary_key=True)

    # Nhóm gán nhãn
    title: Mapped[str] = mapped_column(String)
    statement: Mapped[str] = mapped_column(String)

    _optTime = complexity_columns("optimalTime")
    optimalTimeRaw: Mapped[Optional[str]] = _optTime["optimalTimeRaw"]
    optimalTimePolyExp: Mapped[Optional[Decimal]] = _optTime["optimalTimePolyExp"]
    optimalTimeLogExp: Mapped[Optional[int]] = _optTime["optimalTimeLogExp"]
    optimalTimeKind: Mapped[Optional[ComplexityKind]] = _optTime["optimalTimeKind"]

    minLevel: Mapped[Optional[Level]] = mapped_column(SQLEnum(Level, name="level_enum", native_enum=True))
    maxLevel: Mapped[Optional[Level]] = mapped_column(SQLEnum(Level, name="level_enum", native_enum=True))
    singleApproachReason: Mapped[Optional[str]] = mapped_column(String)
    tier: Mapped[DataTier] = mapped_column(SQLEnum(DataTier, name="data_tier_enum", native_enum=True))

    # Nhóm nguồn
    sourcePlatform: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True))
    sourceId: Mapped[str] = mapped_column(String)
    sourceUrl: Mapped[Optional[str]] = mapped_column(String)
    license: Mapped[License] = mapped_column(SQLEnum(License, name="license_enum", native_enum=True))
    externalDifficulty: Mapped[Optional[str]] = mapped_column(String)

    constraintLevel: Mapped[Optional[int]] = mapped_column(SmallInteger)
    constraintText: Mapped[Optional[str]] = mapped_column(String)
    testCoverage: Mapped[TestCoverage] = mapped_column(
        SQLEnum(TestCoverage, name="test_coverage_enum", native_enum=True), server_default="NONE")
    perfDiscriminates: Mapped[Optional[bool]] = mapped_column(Boolean)
    specialJudge: Mapped[bool] = mapped_column(Boolean, server_default="false")
    inputSpec: Mapped[Optional[dict]] = mapped_column(JSONB)

    __table_args__ = (
        *complexity_checks("problem", "optimalTime"),
        CheckConstraint('"constraintLevel" >= 1', name="ck_problem_constraint_level"),
        UniqueConstraint("sourcePlatform", "sourceId", name="uq_problem_source_platform_id"),
    )


class Learner(db.Model):
    __tablename__ = "learner"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True))
    sourceUserId: Mapped[str] = mapped_column(String)
    createdAt: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("source", "sourceUserId", name="uq_learner_source_userid"),
    )


class Submission(db.Model):
    __tablename__ = "submission"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    learnerId: Mapped[str] = mapped_column(ForeignKey("learner.id", ondelete="RESTRICT"))
    problemId: Mapped[str] = mapped_column(ForeignKey("problem.id", ondelete="RESTRICT"), index=True)
    source: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True))
    sourceSubmissionId: Mapped[str] = mapped_column(String)

    originalLanguage: Mapped[Language] = mapped_column(SQLEnum(Language, name="language_enum", native_enum=True))
    sourceLanguageRaw: Mapped[Optional[str]] = mapped_column(String)
    code: Mapped[str] = mapped_column(String)

    submittedAt: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    attemptNumber: Mapped[Optional[int]] = mapped_column(Integer)
    compiles: Mapped[Optional[bool]] = mapped_column(Boolean)

    sourceStatus: Mapped[Optional[str]] = mapped_column(String)
    sourceStatusNorm: Mapped[Optional[Verdict]] = mapped_column(SQLEnum(Verdict, name="verdict_enum", native_enum=True))
    sourcePassedTests: Mapped[Optional[int]] = mapped_column(Integer)
    sourceTotalTests: Mapped[Optional[int]] = mapped_column(Integer)

    cpuTimeMs: Mapped[Optional[int]] = mapped_column(Integer)
    memoryKb: Mapped[Optional[int]] = mapped_column(Integer)
    codeSizeBytes: Mapped[Optional[int]] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint('"attemptNumber" >= 1', name="ck_submission_attempt_number"),
        CheckConstraint('"sourcePassedTests" >= 0', name="ck_submission_source_passed_tests"),
        CheckConstraint('"sourceTotalTests" >= 1', name="ck_submission_source_total_tests"),
        UniqueConstraint("source", "sourceSubmissionId", name="uq_submission_source_submission_id"),
        UniqueConstraint("id", "problemId", name="uq_submission_id_problem_id"),
        db.Index('idx_submission_learner_problem_date', "learnerId", "problemId", "submittedAt"),
    )