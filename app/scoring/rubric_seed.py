"""Rubric-only add-if-absent seeding, with before/after legacy fingerprints."""
import csv
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.common.uow import UnitOfWork
from app.scoring.rubric import load_rubric
from app.scoring.rubric_repository import RubricRepository, audit_summary
from app.scoring.symbols import read_lookup


@dataclass(frozen=True)
class RubricSeedOptions:
    directory: Path
    version: str = "v1.3"


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def audit_rubric(session):
    with UnitOfWork(session, mode="request"):
        return audit_summary(RubricRepository(session).read_only_snapshot())


def seed_rubric(session, options):
    version = options.version
    rubric = load_rubric(version)
    suffix = "_v1.5" if version == "v1.5" else ""
    configs = [r for r in csv_rows(options.directory / f"rubric_config{suffix}.csv") if r["id"] == version]
    weights = [r for r in csv_rows(options.directory / f"rubric_weight{suffix}.csv") if r["rubricConfigId"] == version]
    if len(configs) != 1 or Counter(r["criterionId"] for r in weights) != Counter({k: 1 for k in ("B1", "B2", "B3", "B4")}):
        raise ValueError(f"Expected one {version} configuration and exactly four weights")
    config = {**configs[0], "levelCount": int(configs[0]["levelCount"])}
    for name in ("confidenceThreshold", "gateThreshold"):
        config[name] = float(config[name]) if config[name] else None
    weights = [{**r, "weight": float(r["weight"])} for r in weights]
    if config["levelCount"] != rubric["parameters"]["level_count"]:
        raise ValueError("Seed level count differs from rubric")
    references = read_lookup(options.directory / "problem_symbols_v1.3.json")
    if any(row.verified for row in references):
        raise ValueError("Initial symbol seed must remain unverified")
    with UnitOfWork(session, mode="request"):
        repository = RubricRepository(session)
        repository.lock_seed()
        before = repository.snapshot(include_details=version in ('v1.4', 'v1.5'))
        repository.add_version(config, weights, references)
        after = repository.snapshot(include_details=version in ('v1.4', 'v1.5'))
        for table in before:
            if Counter(before[table]) - Counter(after[table]):
                raise ValueError(f"Legacy {table} rows changed; refusing commit")
            if table in ("calibration_record", "quality_score", "criterion_score", "evidence_line") and before[table] != after[table]:
                raise ValueError(f"Unexpected {table} change")
        old_after = {table: [row for row in after[table] if row in set(before[table])] for table in before}
        report = {"before": audit_summary(before), "after": audit_summary(after), "legacy_after": audit_summary(old_after), "legacy_unchanged": True}
    return report


@dataclass(frozen=True)
class VerifySymbolsOptions:
    problem_id: str
    verified_by: str
    source_reference: str
    symbols: tuple[str, ...]


def verify_symbols(session, options):
    if not options.verified_by.strip() or not options.source_reference.strip():
        raise ValueError("Verifier identity and inspected source are required")
    with UnitOfWork(session, mode="request"):
        row = RubricRepository(session).symbol_reference(options.problem_id)
        if row is None:
            raise ValueError("Unknown problem reference; seed first")
        if row.verified:
            raise ValueError("Already verified; refusing to replace the verification record")
        if set(options.symbols) != set(row.symbols) or len(options.symbols) != len(row.symbols):
            raise ValueError("Confirm exactly the complete stored symbol list")
        row.verified = True
        row.verified_by = options.verified_by.strip()
        row.verified_at = datetime.now(UTC)
        row.source_reference = options.source_reference.strip()
        result = {"problem_id": row.problem_id, "symbols": row.symbols, "verified": True, "verified_by": row.verified_by, "verified_at": row.verified_at.isoformat(), "source_reference": row.source_reference}
    return result


def update_unverified_symbols(session, lookup_path):
    """Atomically refresh existing unverified references, never seed or verify."""
    references = sorted(read_lookup(lookup_path), key=lambda row: row.problem_id)
    if any(row.verified for row in references):
        raise ValueError("Updates must remain unverified")
    updates = []
    with UnitOfWork(session, mode="request"):
        repository = RubricRepository(session)
        for reference in references:
            row = repository.symbol_reference(reference.problem_id)
            if row is None:
                raise ValueError(f"Unknown problem reference {reference.problem_id}; seed first")
            if row.verified:
                raise ValueError(f"Already verified: {row.problem_id}; refusing update")
            before = {column.name: getattr(row, column.name) for column in row.__table__.columns}
            values = reference.model_dump()
            if any(getattr(row, key) != value for key, value in values.items()):
                for key, value in values.items():
                    setattr(row, key, value)
                after = {column.name: getattr(row, column.name) for column in row.__table__.columns}
                updates.append({"problem_id": row.problem_id, "before": before, "after": after})
    return {"checked": len(references), "updated": len(updates), "unchanged": len(references) - len(updates), "updates": updates}
