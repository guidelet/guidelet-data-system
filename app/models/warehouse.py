from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    SmallInteger,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.types import (
    ComplexityKind,
    DataTier,
    Language,
    Level,
    License,
    SourcePlatform,
    TestCoverage,
    Verdict,
    complexity_checks,
    complexity_columns,
)


class Problem(db.Model):
    """Source upserts refresh only the source field group.

    Source: title, statement, sourcePlatform, sourceId, sourceUrl,
    license, externalDifficulty, constraintText.
    Assigned: optimalTime*, minLevel, maxLevel, singleApproachReason,
    tier, constraintLevel, testCoverage, perfDiscriminates,
    specialJudge, inputSpec. Ingestion preserves existing assignments.
    """

    __tablename__ = "problem"
    id: Mapped[str] = mapped_column(Text, primary_key=True)

    title: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(Text)

    _optTime = complexity_columns("optimalTime")
    optimalTimeRaw: Mapped[str | None] = _optTime["optimalTimeRaw"]
    optimalTimePolyExp: Mapped[Decimal | None] = _optTime["optimalTimePolyExp"]
    optimalTimeLogExp: Mapped[int | None] = _optTime["optimalTimeLogExp"]
    optimalTimeKind: Mapped[ComplexityKind | None] = _optTime["optimalTimeKind"]

    minLevel: Mapped[Level | None] = mapped_column(
        SQLEnum(Level, name="level_enum", native_enum=True)
    )
    maxLevel: Mapped[Level | None] = mapped_column(
        SQLEnum(Level, name="level_enum", native_enum=True)
    )
    singleApproachReason: Mapped[str | None] = mapped_column(Text)
    tier: Mapped[DataTier] = mapped_column(
        SQLEnum(DataTier, name="data_tier_enum", native_enum=True)
    )

    sourcePlatform: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True)
    )
    sourceId: Mapped[str] = mapped_column(Text)
    sourceUrl: Mapped[str | None] = mapped_column(Text)
    license: Mapped[License] = mapped_column(
        SQLEnum(License, name="license_enum", native_enum=True)
    )
    externalDifficulty: Mapped[str | None] = mapped_column(Text)

    constraintLevel: Mapped[int | None] = mapped_column(SmallInteger)
    constraintText: Mapped[str | None] = mapped_column(Text)
    testCoverage: Mapped[TestCoverage] = mapped_column(
        SQLEnum(TestCoverage, name="test_coverage_enum", native_enum=True),
        server_default="NONE",
    )
    perfDiscriminates: Mapped[bool | None] = mapped_column(Boolean)
    specialJudge: Mapped[bool] = mapped_column(Boolean, server_default="false")
    inputSpec: Mapped[dict | None] = mapped_column(JSONB)

    __table_args__ = (
        *complexity_checks("problem", "optimalTime"),
        CheckConstraint('"constraintLevel" >= 1', name="constraint_level"),
        UniqueConstraint("sourcePlatform", "sourceId", name="source_platform_id"),
    )


class Learner(db.Model):
    __tablename__ = "learner"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    source: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True)
    )
    sourceUserId: Mapped[str] = mapped_column(Text)
    createdAt: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (UniqueConstraint("source", "sourceUserId", name="source_userid"),)


class Submission(db.Model):
    __tablename__ = "submission"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    learnerId: Mapped[str] = mapped_column(
        ForeignKey("learner.id", ondelete="RESTRICT")
    )
    problemId: Mapped[str] = mapped_column(
        ForeignKey("problem.id", ondelete="RESTRICT"), index=True
    )
    source: Mapped[SourcePlatform] = mapped_column(
        SQLEnum(SourcePlatform, name="source_platform_enum", native_enum=True)
    )
    sourceSubmissionId: Mapped[str] = mapped_column(Text)

    originalLanguage: Mapped[Language] = mapped_column(
        SQLEnum(Language, name="language_enum", native_enum=True)
    )
    sourceLanguageRaw: Mapped[str | None] = mapped_column(Text)
    code: Mapped[str] = mapped_column(Text)

    submittedAt: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attemptNumber: Mapped[int | None] = mapped_column(Integer)
    compiles: Mapped[bool | None] = mapped_column(Boolean)

    sourceStatus: Mapped[str | None] = mapped_column(Text)
    sourceStatusNorm: Mapped[Verdict | None] = mapped_column(
        SQLEnum(Verdict, name="verdict_enum", native_enum=True)
    )
    sourcePassedTests: Mapped[int | None] = mapped_column(Integer)
    sourceTotalTests: Mapped[int | None] = mapped_column(Integer)

    cpuTimeMs: Mapped[int | None] = mapped_column(Integer)
    memoryKb: Mapped[int | None] = mapped_column(Integer)
    codeSizeBytes: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint('"attemptNumber" >= 1', name="attempt_number"),
        CheckConstraint('"sourcePassedTests" >= 0', name="source_passed_tests"),
        CheckConstraint('"sourceTotalTests" >= 1', name="source_total_tests"),
        UniqueConstraint("source", "sourceSubmissionId", name="source_submission_id"),
        UniqueConstraint("id", "problemId", name="id_problem_id"),
        db.Index(
            "idx_submission_learner_problem_date",
            "learnerId",
            "problemId",
            "submittedAt",
        ),
    )
