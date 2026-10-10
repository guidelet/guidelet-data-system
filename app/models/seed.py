from typing import Optional
from decimal import Decimal
from sqlalchemy import String, Float, SmallInteger, Boolean, CheckConstraint, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column
from app.extensions import db
from app.models.types import Level, ComplexityKind, complexity_columns, complexity_checks


class Concept(db.Model):
    __tablename__ = "concept"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    nameVi: Mapped[str] = mapped_column(String)
    level: Mapped[Level] = mapped_column(SQLEnum(Level, name="level_enum", native_enum=True))
    category: Mapped[Optional[str]] = mapped_column(String)


class ConceptPrerequisite(db.Model):
    __tablename__ = "concept_prerequisite"
    conceptId: Mapped[str] = mapped_column(ForeignKey("concept.id", ondelete="CASCADE"), primary_key=True)
    prerequisiteId: Mapped[str] = mapped_column(ForeignKey("concept.id", ondelete="CASCADE"), primary_key=True)
    __table_args__ = (CheckConstraint('"conceptId" <> "prerequisiteId"', name="ck_concept_prereq_diff"),)


class BaseTechnique(db.Model):
    __tablename__ = "base_technique"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    nameVi: Mapped[str] = mapped_column(String)
    category: Mapped[Optional[str]] = mapped_column(String)
    level: Mapped[Optional[Level]] = mapped_column(SQLEnum(Level, name="level_enum", native_enum=True))

    _tTyp = complexity_columns("timeTypical")
    timeTypicalRaw: Mapped[Optional[str]] = _tTyp["timeTypicalRaw"]
    timeTypicalPolyExp: Mapped[Optional[Decimal]] = _tTyp["timeTypicalPolyExp"]
    timeTypicalLogExp: Mapped[Optional[int]] = _tTyp["timeTypicalLogExp"]
    timeTypicalKind: Mapped[Optional[ComplexityKind]] = _tTyp["timeTypicalKind"]

    _tWor = complexity_columns("timeWorst")
    timeWorstRaw: Mapped[Optional[str]] = _tWor["timeWorstRaw"]
    timeWorstPolyExp: Mapped[Optional[Decimal]] = _tWor["timeWorstPolyExp"]
    timeWorstLogExp: Mapped[Optional[int]] = _tWor["timeWorstLogExp"]
    timeWorstKind: Mapped[Optional[ComplexityKind]] = _tWor["timeWorstKind"]

    _sWor = complexity_columns("spaceWorst")
    spaceWorstRaw: Mapped[Optional[str]] = _sWor["spaceWorstRaw"]
    spaceWorstPolyExp: Mapped[Optional[Decimal]] = _sWor["spaceWorstPolyExp"]
    spaceWorstLogExp: Mapped[Optional[int]] = _sWor["spaceWorstLogExp"]
    spaceWorstKind: Mapped[Optional[ComplexityKind]] = _sWor["spaceWorstKind"]

    rationale: Mapped[Optional[str]] = mapped_column(String)
    variantOfId: Mapped[Optional[str]] = mapped_column(ForeignKey("base_technique.id", ondelete="RESTRICT"))
    inScope: Mapped[bool] = mapped_column(Boolean, server_default="true")

    __table_args__ = (
        *complexity_checks("base_technique", "timeTypical"),
        *complexity_checks("base_technique", "timeWorst"),
        *complexity_checks("base_technique", "spaceWorst"),
        CheckConstraint('"variantOfId" <> id', name="ck_base_technique_variant"),
    )


class Criterion(db.Model):
    __tablename__ = "criterion"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    nameVi: Mapped[str] = mapped_column(String)


class RubricConfig(db.Model):
    __tablename__ = "rubric_config"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    confidenceThreshold: Mapped[Optional[float]] = mapped_column(Float)
    gateThreshold: Mapped[Optional[float]] = mapped_column(Float)
    levelCount: Mapped[int] = mapped_column(SmallInteger)
    notes: Mapped[Optional[str]] = mapped_column(String)
    __table_args__ = (
        CheckConstraint('"confidenceThreshold" >= 0 AND "confidenceThreshold" <= 1', name="ck_rubricconfig_confidence"),
        CheckConstraint('"gateThreshold" >= 0', name="ck_rubricconfig_gate"),
        CheckConstraint('"levelCount" IN (3, 4)', name="ck_rubricconfig_level_count"),
    )


class RubricWeight(db.Model):
    __tablename__ = "rubric_weight"
    rubricConfigId: Mapped[str] = mapped_column(ForeignKey("rubric_config.id", ondelete="CASCADE"), primary_key=True)
    criterionId: Mapped[str] = mapped_column(ForeignKey("criterion.id", ondelete="RESTRICT"), primary_key=True)
    weight: Mapped[float] = mapped_column(Float)
    __table_args__ = (CheckConstraint("weight > 0", name="ck_rubricweight_weight"),)