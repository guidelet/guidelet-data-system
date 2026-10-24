"""Seed integration tests use the Alembic-built PostgreSQL test database."""

from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.extensions import db
from app.models.seed import Concept, ConceptPrerequisite
from app.models.types import Level
from app.seeding import seed_loader

SOURCE = Path(__file__).resolve().parents[1] / "seeds"


@pytest.fixture
def seed_session(app, monkeypatch):
    with db.engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text(
            "TRUNCATE concept, concept_prerequisite, base_technique, "
            "criterion, rubric_config, rubric_weight CASCADE"
        ))
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
        )
        monkeypatch.setattr(
            seed_loader, "db", SimpleNamespace(session=session)
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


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
    assert len(before["rubric_config"]) == 2
    assert len(before["rubric_weight"]) == 8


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
