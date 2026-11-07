"""Statement matching never verifies; explicit human confirmation is audited."""
import json
from pathlib import Path

import pytest
from scoring_helpers import score_form
from sqlalchemy import delete, select

from app.models.problem_symbols import ProblemSymbolLookup
from app.models.seed import RubricConfig, RubricWeight
from app.scoring.rubric_repository import RubricRepository, audit_summary
from app.scoring.rubric_seed import (
    RubricSeedOptions,
    VerifySymbolsOptions,
    seed_rubric,
    verify_symbols,
)
from app.scoring.service import RUBRIC, save_score
from app.scoring.symbols import LOOKUP_PATH, SymbolCheckOptions, check_symbols

SEEDS = Path(__file__).resolve().parents[2] / "seeds"


def test_statement_matches_print_contexts_missing_symbols_and_no_mutations(web, tmp_path):
    (tmp_path / "p02258.html").write_text('<h1>Maximum Profit</h1><p>Given n prices R and R_t, calculate the maximum profit.</p>', encoding="utf-8")
    (tmp_path / "p02412.html").write_text('<p>Given n integers.</p>', encoding="utf-8")
    before = LOOKUP_PATH.read_bytes()
    report = check_symbols(SymbolCheckOptions(tmp_path))
    profit = next(r for r in report if r["problem_id"] == "codenet-p02258")
    assert profit["verified"] is False
    assert all(row["found"] for row in profit["symbols"])
    assert all("Given n prices" in row["excerpts"][0]["excerpt"] for row in profit["symbols"])
    missing = next(r for r in report if r["problem_id"] == "codenet-p02412")
    assert {r["symbol"]: r["found"] for r in missing["symbols"]} == {"n": True, "x": False}
    assert next(r for r in report if r["problem_id"] == "codenet-p02257")["status"] == "statement_not_found"
    assert LOOKUP_PATH.read_bytes() == before
    result = web.app.test_cli_runner().invoke(args=["rubric", "check-symbols", "--statements-dir", str(tmp_path)])
    assert result.exit_code == 0, result.output
    assert "READ_ONLY" in result.output
    rows = [json.loads(line.split(" ", 1)[1]) for line in result.output.splitlines() if line.startswith("SYMBOL_CHECK ")]
    assert len(rows) == 12 and not any(r["verified"] for r in rows)
    assert web.session.scalar(select(ProblemSymbolLookup).limit(1)) is None


def test_seed_only_adds_v13_preserves_all_old_rows_and_is_idempotent(web, monkeypatch):
    with monkeypatch.context() as old:
        old.setitem(RUBRIC, "rubricConfigId", "v1.2")
        save_score(web.session, web.set_id, web.identifiers[0], "hau", score_form())
    web.session.execute(delete(RubricWeight).where(RubricWeight.rubricConfigId == "v1.3"))
    web.session.execute(delete(RubricConfig).where(RubricConfig.id == "v1.3"))
    # An existing older config must not be reset to CSV by this rubric-only seed.
    web.session.get(RubricConfig, "v1.1").notes = "Historical local annotation"
    web.session.commit()
    before = RubricRepository(web.session).snapshot()
    report = seed_rubric(web.session, RubricSeedOptions(SEEDS))
    assert report["legacy_unchanged"]
    assert report["before"] == report["legacy_after"] == audit_summary(before)
    assert report["after"]["rubric_config"]["count"] == report["before"]["rubric_config"]["count"] + 1
    assert report["after"]["rubric_weight"]["count"] == report["before"]["rubric_weight"]["count"] + 4
    for table in ("calibration_record", "quality_score"):
        assert report["before"][table] == report["after"][table]
    first = RubricRepository(web.session).snapshot()
    repeat = seed_rubric(web.session, RubricSeedOptions(SEEDS))
    assert RubricRepository(web.session).snapshot() == first
    assert repeat["before"] == repeat["after"] == repeat["legacy_after"]
    symbols = list(web.session.scalars(select(ProblemSymbolLookup)))
    assert len(symbols) == 12 and all(not row.verified for row in symbols)
    print("RUBRIC_SEED_PRESERVATION " + json.dumps(report))


def test_explicit_confirmation_records_person_time_and_source_and_seed_never_resets_it(web):
    seed_rubric(web.session, RubricSeedOptions(SEEDS))
    with pytest.raises(ValueError, match="complete stored symbol list"):
        verify_symbols(web.session, VerifySymbolsOptions("codenet-p02258", "hau", "statements/p02258.html", ("n",)))
    result = verify_symbols(web.session, VerifySymbolsOptions("codenet-p02258", "hau", "statements/p02258.html sha256:reviewed", ("n", "R", "R_t")))
    assert result["verified"] and result["verified_by"] == "hau" and result["verified_at"]
    row = web.session.get(ProblemSymbolLookup, "codenet-p02258")
    stamp = row.verified_at
    assert row.source_reference == "statements/p02258.html sha256:reviewed"
    with pytest.raises(ValueError, match="Already verified"):
        verify_symbols(web.session, VerifySymbolsOptions("codenet-p02258", "khoi", "other", ("n", "R", "R_t")))
    seed_rubric(web.session, RubricSeedOptions(SEEDS))
    web.session.expire_all()
    same = web.session.get(ProblemSymbolLookup, "codenet-p02258")
    assert same.verified and same.verified_by == "hau" and same.verified_at == stamp
    assert same.source_reference == result["source_reference"]


def test_conflicting_existing_v13_seed_is_rejected_without_overwrite(web):
    seed_rubric(web.session, RubricSeedOptions(SEEDS))
    web.session.get(RubricConfig, "v1.3").notes = "Different existing content"
    web.session.commit()
    before = RubricRepository(web.session).snapshot()
    with pytest.raises(ValueError, match="refusing overwrite"):
        seed_rubric(web.session, RubricSeedOptions(SEEDS))
    assert RubricRepository(web.session).snapshot() == before


def test_readonly_audit_reports_all_old_tables_without_changes(web):
    from app.extensions import db
    # Emulate the CLI's fresh transaction after a preceding healthz test may
    # have used the session-scoped test app's separate global session.
    db.session.remove()
    before = RubricRepository(web.session).snapshot()
    result = web.app.test_cli_runner().invoke(args=["rubric", "audit"])
    assert result.exit_code == 0, result.output
    report = json.loads(result.output.split("RUBRIC_READ_ONLY_AUDIT ", 1)[1])
    assert set(report) == {"calibration_record", "quality_score", "rubric_config", "rubric_weight"}
    assert all(set(value) == {"count", "sha256"} for value in report.values())
    assert RubricRepository(web.session).snapshot() == before
