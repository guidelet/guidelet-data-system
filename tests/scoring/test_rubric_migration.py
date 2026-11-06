"""Real PostgreSQL 16 upgrade/seed/downgrade preserves nonempty legacy tables."""
import json
from pathlib import Path
from uuid import uuid4

import pytest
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


def test_upgrade_seed_repeat_and_clean_downgrade_preserve_all_old_rows(rubric_old_schema):
    before = snapshot()
    upgrade()
    check()
    after_migration = snapshot()
    assert before == after_migration
    assert {t: len(v) for t, v in before.items()} == {"calibration_record": 2, "quality_score": 2, "rubric_config": 3, "rubric_weight": 12}
    report = seed_rubric(db.session, RubricSeedOptions(SEEDS))
    assert report["before"] == report["legacy_after"] == audit_summary(before)
    assert report["after"]["calibration_record"] == report["before"]["calibration_record"]
    assert report["after"]["quality_score"] == report["before"]["quality_score"]
    seeded = snapshot()
    seed_rubric(db.session, RubricSeedOptions(SEEDS))
    assert snapshot() == seeded
    downgrade(revision="d13600000004")
    assert snapshot() == seeded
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
                assert c.scalar(text("SELECT version_num FROM alembic_version")) == "d13600000005"
                assert c.scalar(text("SELECT count(*) FROM quality_score")) == 0
                assert c.scalar(text("SELECT count(*) FROM calibration_record")) == 0
            print("RUBRIC_EMPTY_DB PostgreSQL16; base-to-d13600000005 upgrade PASS; model check PASS")
    finally:
        with isolated.app_context():
            db.session.remove()
            db.engine.dispose()
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE "{name}"'))
        admin.dispose()
