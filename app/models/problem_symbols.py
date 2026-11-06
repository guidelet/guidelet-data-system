"""Independent problem-notation reference; human verification is explicit."""
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.extensions import db


class ProblemSymbolLookup(db.Model):
    __tablename__ = "problem_symbol_lookup"
    problem_id: Mapped[str] = mapped_column(Text, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    symbols: Mapped[list] = mapped_column(JSONB)
    source_text: Mapped[str] = mapped_column(Text)
    source_reference: Mapped[str] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, server_default="false")
    verified_by: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("jsonb_typeof(symbols) = 'array'", name="symbols_array"),
        CheckConstraint("(verified AND verified_by IS NOT NULL AND length(trim(verified_by)) > 0 AND verified_at IS NOT NULL) OR (NOT verified AND verified_by IS NULL AND verified_at IS NULL)", name="verification"),
    )
