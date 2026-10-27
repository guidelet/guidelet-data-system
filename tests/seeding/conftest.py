from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.seeding import seed_loader

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def seed_session(app, monkeypatch, transaction_connection):
    connection = transaction_connection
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


