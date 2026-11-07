"""Unverified-only atomic refreshes and notation-aware read-only evidence."""
import json
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.models.problem_symbols import ProblemSymbolLookup
from app.scoring.rubric_repository import RubricRepository
from app.scoring.rubric_seed import (
    RubricSeedOptions,
    VerifySymbolsOptions,
    seed_rubric,
    update_unverified_symbols,
    verify_symbols,
)
from app.scoring.symbols import (
    LOOKUP_PATH,
    SymbolCheckOptions,
    check_symbols,
    read_lookup,
    symbol_occurrences,
)

SEEDS = Path(__file__).parents[2] / "seeds"


def snapshot(session):
    return {row.problem_id: {c.name: getattr(row, c.name) for c in row.__table__.columns}
            for row in session.scalars(select(ProblemSymbolLookup))}


def legacy_rows(session):
    seed_rubric(session, RubricSeedOptions(SEEDS))
    changes = {
        "codenet-p02258": (["n", "R", "R_t"], "`n`, `R` (R_t)"),
        "codenet-p02268": (["n", "S", "q", "T"], "`n`, `S`, `q`, `T`"),
        "codenet-p02393": (["a", "b", "c"], "`a`, `b`, `c`"),
        "codenet-p02408": (["n", "S", "H", "C", "D"], "`n`, chất `S`, `H`, `C`, `D`, số"),
    }
    for identifier, (symbols, source_text) in changes.items():
        row = session.get(ProblemSymbolLookup, identifier)
        row.symbols, row.source_text = symbols, source_text
    session.commit()
    return set(changes)


def test_lookup_corrections_exactly_match_approved_data():
    rows = {r.problem_id: r for r in read_lookup()}
    assert rows["codenet-p02268"].symbols == ["n", "S", "q", "T", "C"]
    assert rows["codenet-p02393"].symbols == []
    assert rows["codenet-p02393"].source_text == "Đề không đặt tên biến (three integers)"
    assert rows["codenet-p02408"].symbols == ["n", "S", "H", "C", "D"]
    assert "số" not in rows["codenet-p02408"].source_text
    assert rows["codenet-p02258"].symbols == ["n", "R", "R_t"]
    assert "R = dạng mảng của R_t trong code" in rows["codenet-p02258"].source_text


def test_update_all_twelve_logs_every_change_and_is_idempotent(web):
    changed = legacy_rows(web.session)
    before = snapshot(web.session)
    legacy = RubricRepository(web.session).snapshot()
    report = update_unverified_symbols(web.session, LOOKUP_PATH)
    after = snapshot(web.session)
    assert (report["checked"], report["updated"], report["unchanged"]) == (12, 4, 8)
    assert {row["problem_id"] for row in report["updates"]} == changed
    for row in report["updates"]:
        assert row["before"] == before[row["problem_id"]]
        assert row["after"] == after[row["problem_id"]]
    assert len(after) == 12 and all(not row["verified"] for row in after.values())
    assert all(after[key] == value for key, value in before.items() if key not in changed)
    assert RubricRepository(web.session).snapshot() == legacy
    assert update_unverified_symbols(web.session, LOOKUP_PATH) == {"checked": 12, "updated": 0, "unchanged": 12, "updates": []}
    assert snapshot(web.session) == after


def test_verified_row_blocks_entire_batch_and_preserves_confirmation(web):
    legacy_rows(web.session)
    verify_symbols(web.session, VerifySymbolsOptions("codenet-p02418", "hau", "reviewed source", ("s", "p")))
    before = snapshot(web.session)
    with pytest.raises(ValueError, match="Already verified: codenet-p02418"):
        update_unverified_symbols(web.session, LOOKUP_PATH)
    web.session.expire_all()
    assert snapshot(web.session) == before


def test_guard_refreshes_cached_row_before_testing_verified(web):
    legacy_rows(web.session)
    cached = web.session.get(ProblemSymbolLookup, "codenet-p02257")
    assert not cached.verified
    # Mimic DB state newer than the identity map (e.g. a completed verifier).
    web.session.execute(text("UPDATE problem_symbol_lookup SET verified=true, verified_by='hau', verified_at=now() WHERE problem_id='codenet-p02257'"))
    assert not cached.verified
    with pytest.raises(ValueError, match="Already verified: codenet-p02257"):
        update_unverified_symbols(web.session, LOOKUP_PATH)


@pytest.mark.parametrize("mutation, message", [("missing", "Unknown problem reference"), ("verified", "must remain unverified")])
def test_invalid_refresh_never_partially_updates(web, tmp_path, mutation, message):
    legacy_rows(web.session)
    before = snapshot(web.session)
    rows = json.loads(LOOKUP_PATH.read_text())
    if mutation == "missing":
        rows.append({**rows[-1], "problem_id": "codenet-p99999"})
    else:
        rows[-1]["verified"] = True
    lookup = tmp_path / "lookup.json"
    lookup.write_text(json.dumps(rows))
    with pytest.raises(ValueError, match=message):
        update_unverified_symbols(web.session, lookup)
    web.session.expire_all()
    assert snapshot(web.session) == before


def test_cli_emits_committed_before_after_and_summary(web, monkeypatch):
    from types import SimpleNamespace

    from app.scoring import rubric_cli
    legacy_rows(web.session)
    # The web fixture owns an external transaction invisible to another session.
    monkeypatch.setattr(rubric_cli, "db", SimpleNamespace(session=web.session))
    result = web.app.test_cli_runner().invoke(args=["rubric", "update-symbols"])
    assert result.exit_code == 0, result.output
    updates = [json.loads(line.split(" ", 1)[1]) for line in result.output.splitlines() if line.startswith("SYMBOL_UPDATED ")]
    assert len(updates) == 4 and all(row["before"] != row["after"] for row in updates)
    assert all(not row["after"]["verified"] for row in updates)
    summary = json.loads(result.output.split("SYMBOL_UPDATE_SUMMARY ")[1])
    assert summary == {"checked": 12, "updated": 4, "unchanged": 8}
    verify_symbols(web.session, VerifySymbolsOptions("codenet-p02418", "hau", "reviewed", ("s", "p")))
    before = snapshot(web.session)
    result = web.app.test_cli_runner().invoke(args=["rubric", "update-symbols"])
    assert result.exit_code != 0 and "Already verified" in result.output
    assert "SYMBOL_UPDATED " not in result.output
    assert snapshot(web.session) == before


@pytest.mark.parametrize("body,symbol,expected", [
    ("separated by a single space", "a", False),
    ("Write a program and a line with a number.", "a", False),
    ("A single space separates values.", "A", False),
    ("$a$", "a", True),
    ("integers a , b , c", "a", True),
    ("Case i:", "i", True),
    ("integer a is given", "a", True),
    ("a and b", "a", True),
    ("alpha banana Cases index", "a", False),
    ("R_t", "R", False),
    ("$R_t$", "R_t", True),
])
def test_only_standalone_notation_not_articles_or_word_fragments(body, symbol, expected):
    assert bool(list(symbol_occurrences(body, symbol))) is expected


def test_readonly_checker_does_not_report_article_or_script_as_symbol(tmp_path):
    (tmp_path / "codenet-p02398.html").write_text('<p>separated by a single space</p><script>let a = 3;</script><p><b>a</b>lpha <em>b</em>anana <i>c</i>ases</p>')
    before = LOOKUP_PATH.read_bytes()
    report = check_symbols(SymbolCheckOptions(tmp_path))
    row = next(r for r in report if r["problem_id"] == "codenet-p02398")
    assert not any(s["found"] for s in row["symbols"])
    assert row["file_sha256"] and not row["verified"]
    assert LOOKUP_PATH.read_bytes() == before
