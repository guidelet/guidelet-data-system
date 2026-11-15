"""Additive rubric seed persistence and legacy-data audit queries."""
import hashlib

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from app.models.problem_symbols import ProblemSymbolLookup
from app.models.seed import RubricConfig, RubricWeight

AUDIT_TABLES = ("calibration_record", "quality_score", "rubric_config", "rubric_weight")


class RubricRepository:
    def __init__(self, session):
        self.session = session

    def lock_seed(self):
        self.session.execute(text("LOCK TABLE calibration_record, quality_score, criterion_score, evidence_line, rubric_config, rubric_weight, problem_symbol_lookup IN SHARE ROW EXCLUSIVE MODE"))

    def snapshot(self, include_details=False):
        # Row text comes from PostgreSQL JSONB, including every stored column.
        tables = (*AUDIT_TABLES, 'criterion_score', 'evidence_line') if include_details else AUDIT_TABLES
        return {table: self.session.scalars(text(f"SELECT to_jsonb(t)::text FROM {table} t ORDER BY to_jsonb(t)::text")).all() for table in tables}

    def read_only_snapshot(self):
        self.session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        return self.snapshot()

    def add_version(self, config, weights, references):
        for model, rows in ((RubricConfig, [config]), (RubricWeight, weights)):
            for row in rows:
                self.session.execute(insert(model).values(**row).on_conflict_do_nothing())
                keys = [col.name for col in model.__table__.primary_key]
                where = [getattr(model, key) == row[key] for key in keys]
                existing = self.session.scalar(select(model).where(*where))
                if any(getattr(existing, key) != value for key, value in row.items()):
                    raise ValueError(f"Existing {model.__tablename__} differs; refusing overwrite")
        for reference in references:
            self.session.execute(insert(ProblemSymbolLookup).values(**reference.model_dump()).on_conflict_do_nothing())

    def symbol_reference(self, problem_id):
        return self.session.scalar(select(ProblemSymbolLookup).where(ProblemSymbolLookup.problem_id == problem_id).with_for_update().execution_options(populate_existing=True))


def audit_summary(rows):
    return {table: {"count": len(values), "sha256": hashlib.sha256("\n".join(values).encode()).hexdigest()} for table, values in rows.items()}
