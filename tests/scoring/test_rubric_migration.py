"""Real PostgreSQL 16 upgrade/seed/downgrade preserves nonempty legacy tables."""
import json
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from flask import current_app
from flask_migrate import check, downgrade, upgrade
from sqlalchemy import create_engine, inspect, text

from app import create_app
from app.extensions import db
from app.scoring.rubric_repository import RubricRepository, audit_summary
from app.scoring.rubric_seed import (
    RubricSeedOptions,
    VerifySymbolsOptions,
    seed_rubric,
    verify_symbols,
)
from app.seeding.seed_loader import load_seed

SEEDS = Path(__file__).resolve().parents[2] / "seeds"


@pytest.fixture
def rubric_old_schema(app):
    name = "rubric_schema_" + uuid4().hex
    url = db.engine.url.set(database=name)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        assert 160000 <= int(c.scalar(text("SHOW server_version_num"))) < 170000
        c.execute(text(f'CREATE DATABASE "{name}"'))
    isolated = create_app({"SQLALCHEMY_DATABASE_URI": url, "TESTING": True})
    try:
        with isolated.app_context():
            upgrade(revision="d13600000004")
            load_seed(db.session, SEEDS)
            with db.engine.begin() as c:
                # Reconstruct the pre-v1.3 database even after newer seeds exist.
                c.execute(text('DELETE FROM rubric_weight WHERE "rubricConfigId"=\'v1.4\''))
                c.execute(text("DELETE FROM rubric_config WHERE id='v1.4'"))
                c.execute(text('DELETE FROM rubric_weight WHERE "rubricConfigId"=\'v1.3\''))
                c.execute(text("DELETE FROM rubric_config WHERE id='v1.3'"))
                c.execute(text('INSERT INTO eval_set(id,role,"randomSeed","scriptGitSha",manifest) VALUES (\'legacy\',\'GOLD\',1,\'test\',\'{}\')'))
                c.execute(text('INSERT INTO learner(id,source,"sourceUserId") VALUES (\'legacy\',\'DIRECT\',\'legacy\')'))
                c.execute(text('INSERT INTO problem(id,title,statement,tier,"sourcePlatform","sourceId",license) VALUES (\'legacy\',\'Task\',\'Task\',\'BULK\',\'DIRECT\',\'legacy\',\'MIT\')'))
                c.execute(text('INSERT INTO submission(id,"learnerId","problemId",source,"sourceSubmissionId","originalLanguage",code) VALUES (\'legacy\',\'legacy\',\'legacy\',\'DIRECT\',\'legacy\',\'PYTHON\',\'pass\')'))
                for version in ("v1.1", "v1.2"):
                    c.execute(text('INSERT INTO quality_score(id,"submissionId","scorerType","scorerId","rubricConfigId",comparable) VALUES (:version,\'legacy\',\'HUMAN\',:version,:version,false)'), {"version": version})
                    c.execute(text('INSERT INTO calibration_record(id,"qualityScoreId","evalSetId",phase) VALUES (:version,:version,\'legacy\',\'GOLD\')'), {"version": version})
            yield
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()


def snapshot():
    rows = RubricRepository(db.session).snapshot()
    db.session.commit()
    return rows


def old_columns(rows):
    # Only the newly added nullable column is excluded; every old value stays checked.
    return {table: sorted(json.dumps({k: v for k, v in json.loads(row).items() if k != "checklist"}, sort_keys=True) for row in values) for table, values in rows.items()}


def test_upgrade_seed_repeat_and_clean_downgrade_preserve_all_old_rows(rubric_old_schema):
    before = snapshot()
    upgrade()
    check()
    after_migration = snapshot()
    assert old_columns(before) == old_columns(after_migration)
    assert db.session.scalar(text("SELECT count(*) FROM calibration_record WHERE checklist IS NOT NULL")) == 0
    db.session.commit()
    assert {t: len(v) for t, v in before.items()} == {"calibration_record": 2, "quality_score": 2, "rubric_config": 3, "rubric_weight": 12}
    report = seed_rubric(db.session, RubricSeedOptions(SEEDS))
    assert report["before"] == report["legacy_after"] == audit_summary(after_migration)
    assert report["after"]["calibration_record"] == report["before"]["calibration_record"]
    assert report["after"]["quality_score"] == report["before"]["quality_score"]
    seeded = snapshot()
    seed_rubric(db.session, RubricSeedOptions(SEEDS))
    assert snapshot() == seeded
    downgrade(revision="d13600000004")
    assert old_columns(snapshot()) == old_columns(seeded)
    assert "problem_symbol_lookup" not in inspect(db.engine).get_table_names()
    print("RUBRIC_MIGRATION_AUDIT " + json.dumps({"before": audit_summary(before), "after_migration": audit_summary(after_migration), "seed": report, "repeat_seed_unchanged": True, "downgrade_old_rows_unchanged": True}))


def test_verified_symbol_downgrade_refuses_without_losing_data(rubric_old_schema):
    upgrade()
    seed_rubric(db.session, RubricSeedOptions(SEEDS))
    verify_symbols(db.session, VerifySymbolsOptions("codenet-p02257", "reviewer", "fixture statements/p02257.html", ("N",)))
    before = snapshot()
    with pytest.raises(SystemExit):
        downgrade(revision="d13600000004")
    db.session.rollback()
    assert snapshot() == before
    assert db.session.scalar(text("SELECT verified_by FROM problem_symbol_lookup WHERE problem_id='codenet-p02257'")) == "reviewer"


def test_empty_postgresql16_upgrade_and_model_check(app):
    name = "rubric_empty_" + uuid4().hex
    url = db.engine.url.set(database=name)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        assert 160000 <= int(c.scalar(text("SHOW server_version_num"))) < 170000
        c.execute(text(f'CREATE DATABASE "{name}"'))
    isolated = create_app({"SQLALCHEMY_DATABASE_URI": url, "TESTING": True})
    try:
        with isolated.app_context():
            assert inspect(db.engine).get_table_names() == []
            upgrade()
            check()
            with db.engine.connect() as c:
                config = Config("migrations/alembic.ini")
                config.set_main_option("script_location", "migrations")
                script = ScriptDirectory.from_config(config)
                assert "d13600000005" in {revision.revision for revision in script.walk_revisions()}
                assert c.scalar(text("SELECT version_num FROM alembic_version")) == script.get_current_head()
                assert c.scalar(text("SELECT count(*) FROM quality_score")) == 0
                assert c.scalar(text("SELECT count(*) FROM calibration_record")) == 0
            print("RUBRIC_EMPTY_DB PostgreSQL16; base-to-current-head (includes d13600000005) upgrade PASS; model check PASS")
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()


def test_checklist_migration_keeps_old_columns_and_refuses_audit_loss(rubric_old_schema):
    before = snapshot()
    upgrade()
    after = snapshot()
    assert old_columns(before) == old_columns(after)
    columns = {row["name"]: row for row in inspect(db.engine).get_columns("calibration_record")}
    assert columns["checklist"]["nullable"]
    assert db.session.scalar(text("SELECT count(*) FROM calibration_record WHERE checklist IS NOT NULL")) == 0
    db.session.commit()
    db.session.execute(text("UPDATE calibration_record SET checklist='{}'::jsonb WHERE id='v1.1'"))
    db.session.commit()
    with pytest.raises(SystemExit):
        downgrade(revision="d13600000005")
    db.session.rollback()
    assert db.session.scalar(text("SELECT checklist FROM calibration_record WHERE id='v1.1'")) == {}
    assert old_columns(snapshot()) == old_columns(before)


def test_checklist_downgrade_refuses_concurrent_committed_answer(rubric_old_schema):
    upgrade()
    isolated = current_app._get_current_object()
    with db.engine.connect() as connection:
        relation = connection.scalar(text("SELECT 'calibration_record'::regclass::oid"))
    outcome = []

    def rollback_schema():
        with isolated.app_context():
            try:
                downgrade(revision="d13600000005")
            except SystemExit:
                outcome.append("refused")
            else:
                outcome.append("discarded")
            finally:
                db.session.remove()

    with db.engine.connect() as writer:
        transaction = writer.begin()
        writer.execute(text("UPDATE calibration_record SET checklist='{}'::jsonb WHERE id='v1.1'"))
        worker = Thread(target=rollback_schema, daemon=True)
        worker.start()
        try:
            deadline = monotonic() + 5
            waiting = False
            while monotonic() < deadline:
                with db.engine.connect() as observer:
                    waiting = observer.scalar(text("SELECT EXISTS(SELECT 1 FROM pg_locks WHERE relation=:relation AND NOT granted)"), {"relation": relation})
                if waiting:
                    break
                sleep(.01)
            assert waiting, "Downgrade must wait for the in-flight writer"
            transaction.commit()
        finally:
            if transaction.is_active:
                transaction.rollback()
            worker.join(timeout=10)
    assert not worker.is_alive()
    assert outcome == ["refused"]
    assert db.session.scalar(text("SELECT checklist FROM calibration_record WHERE id='v1.1'")) == {}
