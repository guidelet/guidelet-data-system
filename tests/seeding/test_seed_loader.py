"""Seed integration tests use the Alembic-built PostgreSQL test database."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models.seed import Concept, ConceptPrerequisite
from app.models.types import Level
from app.seeding import seed_loader

SOURCE = Path(__file__).resolve().parents[2] / "seeds"




def snapshot(session):
    tables = [
        model.__table__ for model in seed_loader.MODELS
    ]
    tables.append(ConceptPrerequisite.__table__)
    with session.begin():
        return {
            table.name: session.execute(
                select(table).order_by(*table.primary_key)
            ).all()
            for table in tables
        }


def test_seed_load_twice_is_unchanged(app, seed_session):
    runner = app.test_cli_runner()
    first = runner.invoke(args=["seed", "load"])
    assert first.exit_code == 0, first.output
    before = snapshot(seed_session)

    second = runner.invoke(args=["seed", "load"])
    assert second.exit_code == 0, second.output
    assert snapshot(seed_session) == before
    assert "add=0, delete=0" in second.output
    assert len(before["base_technique"]) == 172
    assert len(before["concept"]) == 46
    assert len(before["criterion"]) == 4
    baseline = json.loads((SOURCE.parent / "tests/fixtures/rubric_seed_before_v13.json").read_text(encoding="utf-8"))
    assert baseline["base_sha"] == "14aaf5e3926296d2a66d4deaa722bcfb81b19aba"
    old_versions = {"v1.0", "v1.1", "v1.2"}
    old_configs = [tuple(row) for row in before["rubric_config"] if row[0] in old_versions]
    old_weights = [tuple(row) for row in before["rubric_weight"] if row[0] in old_versions]
    assert len(old_configs) == 3
    assert len(old_weights) == 12
    assert old_configs == [tuple(row) for row in baseline["rubric_config"]]
    assert old_weights == [tuple(row) for row in baseline["rubric_weight"]]
    assert len(before["rubric_config"]) == 5
    assert len(before["rubric_weight"]) == 20
    assert [tuple(row) for row in before["rubric_weight"] if row[0] == "v1.3"] == [
        ("v1.3", "B1", 1.5), ("v1.3", "B2", 1.0),
        ("v1.3", "B3", 0.5), ("v1.3", "B4", 1.0),
    ]
    assert [tuple(row) for row in before['rubric_weight'] if row[0] == 'v1.4'] == [
        ('v1.4', 'B1', 1.5), ('v1.4', 'B2', 1.0),
        ('v1.4', 'B3', 0.5), ('v1.4', 'B4', 1.0),
    ]


def test_dry_run_does_not_write(app, seed_session):
    before = snapshot(seed_session)
    result = app.test_cli_runner().invoke(
        args=["seed", "load", "--dry-run"]
    )
    assert result.exit_code == 0, result.output
    assert "DRY-RUN: no data written" in result.output
    assert "prerequisite: add=" in result.output
    assert snapshot(seed_session) == before


def test_sync_deletes_stale_edges_and_keeps_external_concepts(
    app, seed_session
):
    with seed_session.begin():
        seed_session.add_all([
            Concept(
                id="data-type",
                nameVi="old",
                level=Level.L1,
            ),
            Concept(
                id="external-seed-test",
                nameVi="External",
                level=Level.L1,
            ),
        ])
        seed_session.flush()
        seed_session.add_all([
            ConceptPrerequisite(
                conceptId="data-type",
                prerequisiteId="external-seed-test",
            ),
            ConceptPrerequisite(
                conceptId="external-seed-test",
                prerequisiteId="data-type",
            ),
        ])

    before = snapshot(seed_session)
    runner = app.test_cli_runner()
    preview = runner.invoke(
        args=["seed", "load", "--dry-run"]
    )
    assert preview.exit_code == 0, preview.output
    assert "delete=1" in preview.output
    assert (
        "Concept outside source: external-seed-test"
        in preview.output
    )
    assert snapshot(seed_session) == before

    result = runner.invoke(args=["seed", "load"])
    assert result.exit_code == 0, result.output
    with seed_session.begin():
        assert (
            seed_session.get(
                Concept, "external-seed-test"
            ).nameVi == "External"
        )
        assert seed_session.get(
            ConceptPrerequisite,
            ("data-type", "external-seed-test"),
        ) is None
        assert seed_session.get(
            ConceptPrerequisite,
            ("external-seed-test", "data-type"),
        ) is not None
        assert (
            seed_session.get(Concept, "data-type").nameVi
            != "old"
        )


@pytest.mark.parametrize("dry_run", [False, True])
@pytest.mark.parametrize("failure", ["D0.8", "cycle"])
def test_invalid_graph_is_rejected(
    app, seed_session, monkeypatch, dry_run, failure
):
    seed_loader.load_seed(seed_session, SOURCE)
    before = snapshot(seed_session)
    data, edges = seed_loader.read_sources(SOURCE)
    data = deepcopy(data)

    if failure == "D0.8":
        for row in data[Concept]:
            if row["id"] == "data-type":
                row["level"] = Level.L5
    else:
        edges.add(("data-type", "variable"))

    monkeypatch.setattr(
        seed_loader,
        "read_sources",
        lambda directory: (data, edges),
    )
    arguments = ["seed", "load"] + (
        ["--dry-run"] if dry_run else []
    )
    result = app.test_cli_runner().invoke(args=arguments)
    assert result.exit_code != 0
    assert f"{failure}:" in result.output
    assert "transaction rolled back" in result.output
    assert snapshot(seed_session) == before
