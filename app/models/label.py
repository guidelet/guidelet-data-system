from datetime import datetime
from decimal import Decimal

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
from app.models.types import (
    ComplexityKind,
    FidelityCheck,
    Language,
    Level,
    NaReason,
    Retention,
    ScorerType,
    Verdict,
    VerificationStatus,
    complexity_checks,
    complexity_columns,
)


class QualityScore(db.Model):
    __tablename__ = "quality_score"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    referenceImplId: Mapped[str | None] = mapped_column(
        Text, ForeignKey("reference_impl.id", ondelete="RESTRICT")
    )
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


class Approach(db.Model):
    __tablename__ = "approach"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    problemId: Mapped[str] = mapped_column(
        ForeignKey("problem.id", ondelete="RESTRICT")
    )
    nameVi: Mapped[str] = mapped_column(Text)
    ideaSummary: Mapped[str] = mapped_column(Text)
    prerequisiteLevel: Mapped[Level | None] = mapped_column(
        SQLEnum(Level, name="level_enum", native_enum=True)
    )

    _tTyp = complexity_columns("timeTypical", raw_nullable=False)
    timeTypicalRaw: Mapped[str] = _tTyp["timeTypicalRaw"]
    timeTypicalPolyExp: Mapped[Decimal | None] = _tTyp["timeTypicalPolyExp"]
    timeTypicalLogExp: Mapped[int | None] = _tTyp["timeTypicalLogExp"]
    timeTypicalKind: Mapped[ComplexityKind | None] = _tTyp["timeTypicalKind"]

    _tWor = complexity_columns("timeWorst", raw_nullable=False)
    timeWorstRaw: Mapped[str] = _tWor["timeWorstRaw"]
    timeWorstPolyExp: Mapped[Decimal | None] = _tWor["timeWorstPolyExp"]
    timeWorstLogExp: Mapped[int | None] = _tWor["timeWorstLogExp"]
    timeWorstKind: Mapped[ComplexityKind | None] = _tWor["timeWorstKind"]

    _sWor = complexity_columns("spaceWorst", raw_nullable=False)
    spaceWorstRaw: Mapped[str] = _sWor["spaceWorstRaw"]
    spaceWorstPolyExp: Mapped[Decimal | None] = _sWor["spaceWorstPolyExp"]
    spaceWorstLogExp: Mapped[int | None] = _sWor["spaceWorstLogExp"]
    spaceWorstKind: Mapped[ComplexityKind | None] = _sWor["spaceWorstKind"]

    isDominated: Mapped[bool] = mapped_column(Boolean)
    dominatedById: Mapped[str | None] = mapped_column(Text)
    retention: Mapped[Retention] = mapped_column(
        SQLEnum(Retention, name="retention_enum", native_enum=True),
        server_default="ACTIVE",
    )
    teaches: Mapped[str] = mapped_column(Text)
    worstCaseNote: Mapped[str | None] = mapped_column(Text)
    verificationStatus: Mapped[VerificationStatus] = mapped_column(
        SQLEnum(
            VerificationStatus,
            name="verification_status_enum",
            native_enum=True,
        ),
        server_default="UNVERIFIED",
    )

    __table_args__ = (
        UniqueConstraint("id", "problemId"),
        ForeignKeyConstraint(
            ["dominatedById", "problemId"],
            ["approach.id", "approach.problemId"],
            ondelete="RESTRICT",
        ),
        *complexity_checks("approach", "timeTypical"),
        *complexity_checks("approach", "timeWorst"),
        *complexity_checks("approach", "spaceWorst"),
        CheckConstraint(
            '"isDominated" = ("dominatedById" IS NOT NULL)', name="is_dominated"
        ),
    )


class ApproachConcept(db.Model):
    __tablename__ = "approach_concept"
    approachId: Mapped[str] = mapped_column(
        ForeignKey("approach.id", ondelete="CASCADE"), primary_key=True
    )
    conceptId: Mapped[str] = mapped_column(
        ForeignKey("concept.id", ondelete="RESTRICT"), primary_key=True
    )


class TechniqueUsage(db.Model):
    __tablename__ = "technique_usage"
    approachId: Mapped[str] = mapped_column(
        ForeignKey("approach.id", ondelete="CASCADE"), primary_key=True
    )
    techniqueId: Mapped[str] = mapped_column(
        ForeignKey("base_technique.id", ondelete="RESTRICT"), primary_key=True
    )


class TechniqueTransfer(db.Model):
    __tablename__ = "technique_transfer"
    approachId: Mapped[str] = mapped_column(
        ForeignKey("approach.id", ondelete="CASCADE"), primary_key=True
    )
    techniqueId: Mapped[str] = mapped_column(
        ForeignKey("base_technique.id", ondelete="RESTRICT"), primary_key=True
    )


class ReferenceImpl(db.Model):
    __tablename__ = "reference_impl"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    approachId: Mapped[str] = mapped_column(
        ForeignKey("approach.id", ondelete="CASCADE"), unique=True
    )
    language: Mapped[Language] = mapped_column(
        SQLEnum(Language, name="language_enum", native_enum=True)
    )
    code: Mapped[str] = mapped_column(Text)
    fidelityCheck: Mapped[FidelityCheck | None] = mapped_column(
        SQLEnum(FidelityCheck, name="fidelity_check_enum", native_enum=True)
    )
    fidelityNote: Mapped[str | None] = mapped_column(Text)
    reviewedBy: Mapped[str | None] = mapped_column(Text)


class DetectedTechnique(db.Model):
    __tablename__ = "detected_technique"
    referenceImplId: Mapped[str] = mapped_column(
        ForeignKey("reference_impl.id", ondelete="CASCADE"), primary_key=True
    )
    techniqueId: Mapped[str] = mapped_column(
        ForeignKey("base_technique.id", ondelete="RESTRICT"), primary_key=True
    )
    occurrences: Mapped[int] = mapped_column(Integer)

    __table_args__ = (CheckConstraint("occurrences >= 1", name="occurrences"),)


class PerfExpectation(db.Model):
    __tablename__ = "perf_expectation"
    approachId: Mapped[str] = mapped_column(Text, primary_key=True)
    testCaseId: Mapped[str] = mapped_column(Text, primary_key=True)
    problemId: Mapped[str] = mapped_column(Text)
    expectedVerdict: Mapped[Verdict] = mapped_column(
        SQLEnum(Verdict, name="verdict_enum", native_enum=True)
    )

    __table_args__ = (
        ForeignKeyConstraint(
            ["approachId", "problemId"],
            ["approach.id", "approach.problemId"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["testCaseId", "problemId"],
            ["test_case.id", "test_case.problemId"],
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            '"expectedVerdict" IN (\'AC\', \'TLE\', \'MLE\')',
            name="expected_verdict",
        ),
    )