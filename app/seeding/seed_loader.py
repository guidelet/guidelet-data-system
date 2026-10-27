"""Load the authoritative Seed sources in one PostgreSQL transaction."""

from __future__ import annotations

import csv
import re
import unicodedata
from collections import Counter
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext
from openpyxl import load_workbook
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.common.complexity import ComplexityStorageError, parse_complexity
from app.extensions import db
from app.models.seed import (
    BaseTechnique,
    Concept,
    ConceptPrerequisite,
    Criterion,
    RubricConfig,
    RubricWeight,
)
from app.models.types import ComplexityKind, Level

AXES = {
    "timeTypical": "time_typical",
    "timeWorst": "time_worst",
    "spaceWorst": "space_worst",
}
MODELS = (Concept, BaseTechnique, Criterion, RubricConfig, RubricWeight)


class SeedRejected(ValueError):
    def __init__(self, violations):
        self.violations = violations
        super().__init__("Seed rejected")


def _excel(path, sheet, required):
    workbook = load_workbook(path, read_only=True, data_only=False)
    try:
        rows = workbook[sheet].iter_rows(values_only=True)
        headers = next(rows)
        if any(name not in headers for name in required):
            raise SeedRejected([f"{path.name}: missing required headers"])
        for number, values in enumerate(rows, 2):
            record = dict(zip(headers, values, strict=True))
            if all(record[name] is None for name in required):
                continue
            if any(
                isinstance(record[name], str) and record[name].startswith("=")
                for name in required
            ):
                raise SeedRejected([
                    f"{path.name}:{number}: formula is not seed data"
                ])
            yield record
    finally:
        workbook.close()


def _slug(name):
    value = unicodedata.normalize(
        "NFD", name.replace("đ", "d").replace("Đ", "D")
    )
    value = "".join(
        character
        for character in value
        if not unicodedata.combining(character)
    )
    return re.sub("[^a-z0-9]", "-", value.lower())


def _csv(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def read_sources(directory: Path) -> tuple[dict, list]:
    data = {model: [] for model in MODELS}
    edges = set()
    violations = []
    concept_headers = (
        "id", "nameVi", "level", "category", "prerequisites"
    )
    for row in _excel(
        directory / "Concept.xlsx", "Concept", concept_headers
    ):
        try:
            record = {
                name: row[name] for name in concept_headers[:-1]
            }
            record["level"] = Level(record["level"])
            if not record["id"] or not record["nameVi"]:
                raise ValueError("id/nameVi required")
            data[Concept].append(record)
            for prerequisite in re.split(
                r"[,;\r\n]", row["prerequisites"] or ""
            ):
                if prerequisite.strip():
                    edges.add((record["id"], prerequisite.strip()))
        except (TypeError, ValueError) as error:
            violations.append(f"Concept {row['id']!r}: {error}")

    category = None
    headers = (
        "Phân loại",
        "Kỹ thuật cơ sở",
        "Mức đề xuất",
        "time_typical",
        "time_worst",
        "space_worst",
        "Cơ sở phân tích",
        "inScope",
    )
    for row in _excel(
        directory / "BaseTechnique.xlsx", "Bảng tra cứu", headers
    ):
        if row["Phân loại"] is not None:
            category = row["Phân loại"]
        name = row["Kỹ thuật cơ sở"]
        try:
            if not isinstance(name, str) or not name:
                raise ValueError("nameVi required")
            if not isinstance(row["inScope"], bool):
                raise ValueError("inScope must be boolean")
            record = {
                "id": _slug(name),
                "nameVi": name,
                "category": category,
                "level": (
                    Level(row["Mức đề xuất"])
                    if row["Mức đề xuất"] else None
                ),
                "rationale": row["Cơ sở phân tích"],
                "variantOfId": None,
                "inScope": row["inScope"],
            }
            for axis, header in AXES.items():
                try:
                    value = parse_complexity(row[header])
                    record.update({
                        f"{axis}Raw": value.raw,
                        f"{axis}PolyExp": value.poly_exp,
                        f"{axis}LogExp": value.log_exp,
                        f"{axis}Kind": value.kind,
                    })
                except (ComplexityStorageError, TypeError) as error:
                    violations.append(
                        f"({record['id']}, {axis}, "
                        f"{row[header]!r}): {error}"
                    )
            data[BaseTechnique].append(record)
        except (TypeError, ValueError) as error:
            violations.append(f"BaseTechnique {name!r}: {error}")

    data[Criterion] = _csv(directory / "criterion.csv")
    for row in _csv(directory / "rubric_config.csv"):
        try:
            data[RubricConfig].append({
                "id": row["id"],
                "confidenceThreshold": (
                    float(row["confidenceThreshold"])
                    if row["confidenceThreshold"] else None
                ),
                "gateThreshold": (
                    float(row["gateThreshold"])
                    if row["gateThreshold"] else None
                ),
                "levelCount": int(row["levelCount"]),
                "notes": row["notes"] or None,
            })
        except ValueError as error:
            violations.append(f"RubricConfig {row['id']!r}: {error}")

    for row in _csv(directory / "rubric_weight.csv"):
        try:
            data[RubricWeight].append({
                **row, "weight": float(row["weight"])
            })
        except ValueError as error:
            violations.append(f"RubricWeight {row!r}: {error}")

    for model, records in data.items():
        keys = [
            column.name for column in model.__table__.primary_key
        ]
        counts = Counter(
            tuple(record[key] for key in keys)
            for record in records
        )
        violations.extend(
            f"{model.__tablename__}: duplicate key {key!r}"
            for key, count in sorted(counts.items())
            if count > 1
        )
    if violations:
        raise SeedRejected(violations)
    return data, edges


def graph_violations(levels: dict, edges: list) -> list[str]:
    violations = []
    graph = {identifier: set() for identifier in levels}
    for concept, prerequisite in sorted(edges):
        if concept not in levels or prerequisite not in levels:
            violations.append(
                f"missing Concept: ({concept}, {prerequisite})"
            )
            continue
        if levels[prerequisite].value > levels[concept].value:
            violations.append(
                f"D0.8: ({concept}, {prerequisite}): "
                f"{levels[prerequisite].value} > "
                f"{levels[concept].value}"
            )
        graph[concept].add(prerequisite)

    # Every simple directed cycle is emitted once, starting at its smallest id.
    def visit(start, path):
        for following in sorted(graph[path[-1]]):
            if following == start:
                violations.append(
                    "cycle: " + " -> ".join([*path, start])
                )
            elif following > start and following not in path:
                visit(start, [*path, following])

    for identifier in sorted(graph):
        visit(identifier, [identifier])
    return violations


def _emit_distribution(records):
    for scope, subset in (
        ("all", records),
        ("inScope", [row for row in records if row["inScope"]]),
    ):
        for axis in AXES:
            counts = Counter(
                row[f"{axis}Kind"] for row in subset
            )
            values = ", ".join(
                f"{kind.value}={counts[kind]}"
                for kind in ComplexityKind
            )
            click.echo(
                f"kind {scope} rows={len(subset)} {axis}: "
                f"{values}, NULL={counts[None]}"
            )
    for row in records:
        for axis in AXES:
            if row[f"{axis}Kind"] == ComplexityKind.UNKNOWN:
                click.echo(
                    f"UNKNOWN ({row['id']}, {axis}, "
                    f"{row[f'{axis}Raw']!r})"
                )


def load_seed(session: Session, directory: Path, *, dry_run: bool=False) -> None:
    with session.begin():
        data, desired_edges = read_sources(directory)

        # Serialize Seed writers so validation and writes use the same graph.
        session.execute(text(
            "LOCK TABLE concept, concept_prerequisite, base_technique, "
            "criterion, rubric_config, rubric_weight "
            "IN SHARE ROW EXCLUSIVE MODE"
        ))
        levels = dict(
            session.execute(select(Concept.id, Concept.level)).all()
        )
        source_ids = {row["id"] for row in data[Concept]}
        extras = sorted(set(levels) - source_ids)
        levels.update({
            row["id"]: row["level"] for row in data[Concept]
        })
        existing_edges = set(session.execute(select(
            ConceptPrerequisite.conceptId,
            ConceptPrerequisite.prerequisiteId,
        )).all())
        resulting_edges = {
            edge for edge in existing_edges
            if edge[0] not in source_ids
        } | desired_edges
        added = resulting_edges - existing_edges
        removed = existing_edges - resulting_edges

        click.echo(
            f"prerequisite: add={len(added)}, delete={len(removed)}"
        )
        for identifier in extras:
            click.echo(f"Concept outside source: {identifier}")

        violations = graph_violations(levels, resulting_edges)
        d08_count = sum(
            item.startswith("D0.8:") for item in violations
        )
        click.echo(f"D0.8 violations={d08_count}")
        _emit_distribution(data[BaseTechnique])
        for model, records in data.items():
            click.echo(
                f"source {model.__tablename__}: rows={len(records)}"
            )
        if violations:
            raise SeedRejected(violations)
        if dry_run:
            click.echo("DRY-RUN: no data written")
            return

        for model, records in data.items():
            table = model.__table__
            keys = [column.name for column in table.primary_key]
            for record in records:
                statement = insert(table).values(**record)
                session.execute(statement.on_conflict_do_update(
                    index_elements=keys,
                    set_={
                        key: statement.excluded[key]
                        for key in record if key not in keys
                    },
                ))

        for concept, prerequisite in sorted(removed):
            session.execute(delete(ConceptPrerequisite).where(
                ConceptPrerequisite.conceptId == concept,
                ConceptPrerequisite.prerequisiteId == prerequisite,
            ))
        for concept, prerequisite in sorted(added):
            session.execute(insert(ConceptPrerequisite).values(
                conceptId=concept,
                prerequisiteId=prerequisite,
            ))
        session.expire_all()
    click.echo("SEED LOAD: committed")


@click.group("seed")
def seed_cli() -> None:
    """Manage the Seed layer."""


@seed_cli.command("load")
@click.option(
    "--dry-run",
    is_flag=True,
    help="Validate and print changes without writing.",
)
@with_appcontext
def load_command(dry_run: bool) -> None:
    try:
        load_seed(
            db.session,
            Path(current_app.root_path).parent / "seeds",
            dry_run=dry_run,
        )
    except SeedRejected as error:
        for violation in error.violations:
            click.echo(violation)
        raise click.ClickException(
            "Seed rejected; transaction rolled back"
        ) from error