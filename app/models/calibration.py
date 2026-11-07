from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Sequence,
    SmallInteger,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db

quality_score_id_seq = Sequence(
    "quality_score_id_seq",
    metadata=db.metadata,
)
calibration_record_id_seq = Sequence(
    "calibration_record_id_seq",
    metadata=db.metadata,
)


class CalibrationRecord(db.Model):
    __tablename__ = "calibration_record"

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    qualityScoreId: Mapped[str] = mapped_column(
        Text,
        ForeignKey("quality_score.id", ondelete="CASCADE"),
        unique=True,
    )
    evalSetId: Mapped[str] = mapped_column(
        Text,
        ForeignKey("eval_set.id", ondelete="RESTRICT"),
        index=True,
    )
    phase: Mapped[str] = mapped_column(Text)
    measurementNumber: Mapped[int | None] = mapped_column(SmallInteger)
    raterExperience: Mapped[str | None] = mapped_column(Text)
    freeNotes: Mapped[str | None] = mapped_column(Text)
    questionsAsked: Mapped[str | None] = mapped_column(Text)
    uncoveredNotes: Mapped[str | None] = mapped_column(Text)
    checklist: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    correctionOfId: Mapped[str | None] = mapped_column(
        Text,
        ForeignKey("calibration_record.id", ondelete="RESTRICT"),
        unique=True,
    )
    submittedAt: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
    )
    createdAt: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    __table_args__ = (
        CheckConstraint(
            "phase IN ('CAL-A','CAL-B','CAL-C','CAL-D','GOLD','SMOKE')",
            name="phase",
        ),
        CheckConstraint(
            '("measurementNumber" BETWEEN 1 AND 3) OR '
            '(phase = \'CAL-D\' AND "measurementNumber" = 4)',
            name="measurement_number",
        ),
        CheckConstraint(
            "(phase IN ('CAL-A','CAL-B','CAL-C') AND "
            '"measurementNumber" IS NOT NULL AND "measurementNumber" BETWEEN 1 AND 3) '
            'OR (phase = \'CAL-D\' AND "measurementNumber" IS NOT NULL AND "measurementNumber" = 4) '
            "OR (phase IN ('GOLD','SMOKE') AND \"measurementNumber\" IS NULL)",
            name="phase_measurement",
        ),
    )
