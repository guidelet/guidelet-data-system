from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Float, ForeignKey, SmallInteger, Text
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db
from app.models.types import (
    ComplexityKind,
    Level,
    complexity_checks,
    complexity_columns,
)


class Concept(db.Model):
    __tablename__ = "concept"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    nameVi: Mapped[str] = mapped_column(Text)
    level: Mapped[Level] = mapped_column(
        SQLEnum(Level, name="level_enum", native_enum=True)
    )
    category: Mapped[str | None] = mapped_column(Text)


class ConceptPrerequisite(db.Model):
    __tablename__ = "concept_prerequisite"
    conceptId: Mapped[str] = mapped_column(
        ForeignKey("concept.id", ondelete="CASCADE"), primary_key=True
    )
    prerequisiteId: Mapped[str] = mapped_column(
        ForeignKey("concept.id", ondelete="CASCADE"), primary_key=True
    )
    __table_args__ = (
        CheckConstraint('"conceptId" <> "prerequisiteId"', name="concept_prereq_diff"),
    )


class BaseTechnique(db.Model):
    __tablename__ = "base_technique"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    nameVi: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text)
    level: Mapped[Level | None] = mapped_column(
        SQLEnum(Level, name="level_enum", native_enum=True)
    )

    _tTyp = complexity_columns("timeTypical")
    timeTypicalRaw: Mapped[str | None] = _tTyp["timeTypicalRaw"]
    timeTypicalPolyExp: Mapped[Decimal | None] = _tTyp["timeTypicalPolyExp"]
    timeTypicalLogExp: Mapped[int | None] = _tTyp["timeTypicalLogExp"]
    timeTypicalKind: Mapped[ComplexityKind | None] = _tTyp["timeTypicalKind"]

    _tWor = complexity_columns("timeWorst")
    timeWorstRaw: Mapped[str | None] = _tWor["timeWorstRaw"]
    timeWorstPolyExp: Mapped[Decimal | None] = _tWor["timeWorstPolyExp"]
    timeWorstLogExp: Mapped[int | None] = _tWor["timeWorstLogExp"]
    timeWorstKind: Mapped[ComplexityKind | None] = _tWor["timeWorstKind"]

    _sWor = complexity_columns("spaceWorst")
    spaceWorstRaw: Mapped[str | None] = _sWor["spaceWorstRaw"]
    spaceWorstPolyExp: Mapped[Decimal | None] = _sWor["spaceWorstPolyExp"]
    spaceWorstLogExp: Mapped[int | None] = _sWor["spaceWorstLogExp"]
    spaceWorstKind: Mapped[ComplexityKind | None] = _sWor["spaceWorstKind"]

    rationale: Mapped[str | None] = mapped_column(Text)
    variantOfId: Mapped[str | None] = mapped_column(
        ForeignKey("base_technique.id", ondelete="RESTRICT")
    )
    inScope: Mapped[bool] = mapped_column(Boolean, server_default="true")

    __table_args__ = (
        *complexity_checks("base_technique", "timeTypical"),
        *complexity_checks("base_technique", "timeWorst"),
        *complexity_checks("base_technique", "spaceWorst"),
        CheckConstraint('"variantOfId" <> id', name="variant"),
    )


class Criterion(db.Model):
    __tablename__ = "criterion"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    nameVi: Mapped[str] = mapped_column(Text)


class RubricConfig(db.Model):
    __tablename__ = "rubric_config"
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    confidenceThreshold: Mapped[float | None] = mapped_column(Float)
    gateThreshold: Mapped[float | None] = mapped_column(Float)
    levelCount: Mapped[int] = mapped_column(SmallInteger)
    notes: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        CheckConstraint(
            '"confidenceThreshold" >= 0 AND "confidenceThreshold" <= 1',
            name="confidence",
        ),
        CheckConstraint('"gateThreshold" >= 0', name="gate"),
        CheckConstraint('"levelCount" IN (3, 4)', name="level_count"),
    )


class RubricWeight(db.Model):
    __tablename__ = "rubric_weight"
    rubricConfigId: Mapped[str] = mapped_column(
        ForeignKey("rubric_config.id", ondelete="CASCADE"), primary_key=True
    )
    criterionId: Mapped[str] = mapped_column(
        ForeignKey("criterion.id", ondelete="RESTRICT"), primary_key=True
    )
    weight: Mapped[float] = mapped_column(Float)
    __table_args__ = (CheckConstraint("weight > 0", name="weight"),)
