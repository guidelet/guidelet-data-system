from typing import Optional
from datetime import datetime
from sqlalchemy import String, Float, SmallInteger, Integer, BigInteger, Boolean, CheckConstraint, ForeignKey, UniqueConstraint, ForeignKeyConstraint, DateTime, Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func
from sqlalchemy.dialects.postgresql import JSONB
from app.extensions import db
from app.models.types import ScorerType, NaReason, EvalSetRole

class QualityScore(db.Model):
    __tablename__ = "quality_score"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    referenceImplId: Mapped[Optional[str]] = mapped_column(String)  # Chưa có FK
    submissionId: Mapped[Optional[str]] = mapped_column(ForeignKey("submission.id", ondelete="RESTRICT"))
    scorerType: Mapped[ScorerType] = mapped_column(SQLEnum(ScorerType, name="scorer_type_enum", native_enum=True))
    scorerId: Mapped[str] = mapped_column(String)
    rubricConfigId: Mapped[str] = mapped_column(ForeignKey("rubric_config.id", ondelete="RESTRICT"))
    weightedTotal: Mapped[Optional[float]] = mapped_column(Float)
    comparable: Mapped[bool] = mapped_column(Boolean)
    scoredAt: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint('("referenceImplId" IS NULL) <> ("submissionId" IS NULL)', name="ck_quality_score_xor"),
        CheckConstraint('"weightedTotal" IS NULL OR ("weightedTotal" > 0 AND "weightedTotal" <= 1)', name="ck_quality_score_weighted"),
        UniqueConstraint("id", "rubricConfigId", name="uq_quality_score_id_rubric"),
    )

class CriterionScore(db.Model):
    __tablename__ = "criterion_score"
    qualityScoreId: Mapped[str] = mapped_column(String, primary_key=True)
    criterionId: Mapped[str] = mapped_column(String, primary_key=True)
    rubricConfigId: Mapped[str] = mapped_column(String)
    score: Mapped[Optional[int]] = mapped_column(SmallInteger)
    naReason: Mapped[Optional[NaReason]] = mapped_column(SQLEnum(NaReason, name="na_reason_enum", native_enum=True))
    rationale: Mapped[Optional[str]] = mapped_column(String)
    confidence: Mapped[Optional[float]] = mapped_column(Float)

    __table_args__ = (
        ForeignKeyConstraint(
            ['qualityScoreId', 'rubricConfigId'],
            ['quality_score.id', 'quality_score.rubricConfigId'],
            ondelete='CASCADE'
        ),
        ForeignKeyConstraint(
            ['rubricConfigId', 'criterionId'],
            ['rubric_weight.rubricConfigId', 'rubric_weight.criterionId'],
            ondelete='RESTRICT'
        ),
        CheckConstraint("score IS NULL OR score >= 1", name="ck_criterionscore_score"),
        CheckConstraint('(score IS NULL) = ("naReason" IS NOT NULL)', name="ck_criterionscore_na_reason"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_criterionscore_confidence"),
    )

class EvidenceLine(db.Model):
    __tablename__ = "evidence_line"
    qualityScoreId: Mapped[str] = mapped_column(String, primary_key=True)
    criterionId: Mapped[str] = mapped_column(String, primary_key=True)
    lineNumber: Mapped[int] = mapped_column(Integer, primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ['qualityScoreId', 'criterionId'],
            ['criterion_score.qualityScoreId', 'criterion_score.criterionId'],
            ondelete='CASCADE'
        ),
        CheckConstraint('"lineNumber" >= 1', name="ck_evidenceline_line_number"),
    )

class EvalSet(db.Model):
    __tablename__ = "eval_set"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    role: Mapped[EvalSetRole] = mapped_column(SQLEnum(EvalSetRole, name="eval_set_role_enum", native_enum=True))
    parentSetId: Mapped[Optional[str]] = mapped_column(ForeignKey("eval_set.id", ondelete="RESTRICT"))
    randomSeed: Mapped[int] = mapped_column(BigInteger)
    scriptGitSha: Mapped[str] = mapped_column(String)
    manifest: Mapped[dict] = mapped_column(JSONB)
    createdAt: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("(role = 'GOLD') = (\"parentSetId\" IS NULL)", name="ck_evalset_role_gold"),
    )

class EvalSetMember(db.Model):
    __tablename__ = "eval_set_member"
    evalSetId: Mapped[str] = mapped_column(ForeignKey("eval_set.id", ondelete="CASCADE"), primary_key=True)
    submissionId: Mapped[str] = mapped_column(ForeignKey("submission.id", ondelete="RESTRICT"), primary_key=True)
    langGroup: Mapped[str] = mapped_column(String)
    statusGroup: Mapped[str] = mapped_column(String)
    codeSizeTercile: Mapped[int] = mapped_column(SmallInteger)
    errorPosition: Mapped[str] = mapped_column(String)
    sparseCell: Mapped[bool] = mapped_column(Boolean, server_default="false")

    __table_args__ = (
        CheckConstraint("\"langGroup\" IN ('C_CPP','JAVA','PYTHON')", name="ck_evalsetmember_lang_group"),
        CheckConstraint("\"statusGroup\" IN ('AC','ERR','TLE_MLE','CE')", name="ck_evalsetmember_status_group"),
        CheckConstraint('"codeSizeTercile" BETWEEN 1 AND 3', name="ck_evalsetmember_code_size_tercile"),
        CheckConstraint('"errorPosition" IN (\'T1\',\'T2\',\'T3\',\'UNSTABLE\')', name="ck_evalsetmember_error_position"),
    )