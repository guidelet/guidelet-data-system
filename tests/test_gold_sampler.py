"""G-S6: GOLD and CAL-* sampling rules, relations and reproducibility."""

import random

import pytest
from click.testing import CliRunner
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.extensions import db
from app.labeling.gold_sampler import (
    CAL0_SIZE,
    CAL_PURPOSIVE_SIZE,
    GOLD_TARGETS,
    Candidate,
    SamplingError,
    check_relations,
    draw_sets,
    error_position,
    largest_remainder,
    load_candidates,
    sample_purposive,
    tercile_of,
    tercile_thresholds,
    write_sets,
)
from app.models.eval import EvalSet, EvalSetMember
from app.models.types import DataTier, Language, License, SourcePlatform, Verdict
from app.models.warehouse import Learner, Problem, Submission

GIT_SHA = "a" * 40


def make_candidates(per_cell=60):
    candidates = []
    counter = 0
    for lang in ("C_CPP", "JAVA", "PYTHON"):
        for status in ("AC", "ERR", "TLE_MLE", "CE"):
            if (lang, status) == ("PYTHON", "CE"):
                continue
            for i in range(per_cell):
                counter += 1
                candidates.append(
                    Candidate(
                        submission_id=f"codenet:s{counter:06d}",
                        problem_id=f"codenet-p{i % 3:05d}",
                        lang_group=lang,
                        status_group=status,
                        code_size_tercile=(i % 3) + 1,
                        error_position=("T1", "T2", "T3", "UNSTABLE")[i % 4],
                    )
                )
    return candidates


# --------------------------------------------------------------- pure rules


def test_tercile_thresholds_and_assignment():
    thresholds = tercile_thresholds([10, 20, 30, 40, 50, 60])
    assert thresholds == (20, 40)
    assert [tercile_of(v, thresholds) for v in (10, 20, 21, 40, 41, 60)] == [1, 1, 2, 2, 3, 3]


def test_error_position_rules():
    assert error_position(1, 1) == "UNSTABLE"
    assert error_position(2, 2) == "UNSTABLE"
    assert [error_position(a, 3) for a in (1, 2, 3)] == ["T1", "T2", "T3"]
    assert [error_position(a, 6) for a in range(1, 7)] == ["T1", "T1", "T2", "T2", "T3", "T3"]


def test_largest_remainder_sums_to_total():
    order = ["a", "b", "c"]
    quotas = largest_remainder(20, {"a": 1, "b": 1, "c": 1}, order)
    assert sum(quotas.values()) == 20
    assert quotas == {"a": 7, "b": 7, "c": 6}


def test_gold_targets_total_200_and_python_ce_zero():
    assert sum(GOLD_TARGETS.values()) == 200
    assert GOLD_TARGETS[("PYTHON", "CE")] == 0


def test_draw_sets_sizes_and_relations():
    result = draw_sets(make_candidates(), seed=20261013)
    assert len(result.gold) == 200
    assert len(result.cal0) == CAL0_SIZE
    assert len(result.cala) == CAL_PURPOSIVE_SIZE
    assert len(result.calb) == CAL_PURPOSIVE_SIZE
    gold = {m.submission_id for m in result.gold}
    sets = [{m.submission_id for m in s} for s in (result.cal0, result.cala, result.calb)]
    assert all(s <= gold for s in sets)
    assert not (sets[0] & sets[1]) and not (sets[0] & sets[2]) and not (sets[1] & sets[2])
    assert result.sparse_cells == []
    assert result.gold_cells["PYTHON|CE"] == {
        "target": 0, "available": 0, "actual": 0, "sparse": False, "below_n_min": False
    }


def test_draw_sets_is_reproducible_and_seed_sensitive():
    candidates = make_candidates()
    shuffled = list(candidates)
    random.Random(1).shuffle(shuffled)
    first = draw_sets(candidates, seed=7)
    second = draw_sets(shuffled, seed=7)
    for a, b in ((first.gold, second.gold), (first.cal0, second.cal0),
                 (first.cala, second.cala), (first.calb, second.calb)):
        assert [m.submission_id for m in a] == [m.submission_id for m in b]
    other = draw_sets(candidates, seed=8)
    assert [m.submission_id for m in other.gold] != [m.submission_id for m in first.gold]


def test_sparse_cell_keeps_all_and_does_not_oversample():
    candidates = [c for c in make_candidates() if c.cell != ("JAVA", "TLE_MLE")]
    candidates += [
        Candidate(f"codenet:sj{i}", "codenet-p00000", "JAVA", "TLE_MLE", 1, "T1")
        for i in range(5)
    ]
    result = draw_sets(candidates, seed=1)
    assert result.gold_cells["JAVA|TLE_MLE"]["actual"] == 5
    assert result.gold_cells["JAVA|TLE_MLE"]["sparse"] is True
    assert result.sparse_cells == ["JAVA|TLE_MLE"]
    assert len(result.gold) == 200 - (17 - 5)


def test_purposive_covers_cells_and_reports_uncovered():
    pool = make_candidates(per_cell=6)
    chosen, uncovered = sample_purposive(pool, 40, random.Random(3))
    assert len(chosen) == 40
    covered = {c.cell3 for c in chosen}
    assert len(covered) == 33
    assert uncovered == ["PYTHON|CE|1", "PYTHON|CE|2", "PYTHON|CE|3"]


def test_check_relations_rejects_overlap_and_non_subset():
    gold = make_candidates(per_cell=2)
    with pytest.raises(SamplingError, match="overlap"):
        check_relations(gold, {"A": gold[:3], "B": gold[2:5]})
    outsider = Candidate("codenet:sX", "p", "JAVA", "AC", 1, "T1")
    with pytest.raises(SamplingError, match="subset"):
        check_relations(gold, {"A": [outsider]})


# ------------------------------------------------------------ PostgreSQL


@pytest.fixture
def evalset_session(app):
    with db.engine.connect() as connection:
        transaction = connection.begin()
        connection.execute(text("TRUNCATE eval_set, problem, learner, submission CASCADE"))
        session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()


LANG_OF = {"C_CPP": Language.CPP, "JAVA": Language.JAVA, "PYTHON": Language.PYTHON}
VERDICT_OF = {"AC": Verdict.AC, "ERR": Verdict.WA, "TLE_MLE": Verdict.TLE, "CE": Verdict.CE}


def seed_warehouse(session, per_cell=25):
    for p in range(2):
        session.add(Problem(
            id=f"codenet-p0000{p}", title="t", statement="s", tier=DataTier.BULK,
            sourcePlatform=SourcePlatform.CODENET, sourceId=f"p0000{p}", license=License.CODENET,
        ))
    session.flush()
    n = 0
    for lang, language in LANG_OF.items():
        for status, verdict in VERDICT_OF.items():
            if (lang, status) == ("PYTHON", "CE"):
                continue
            for i in range(per_cell):
                n += 1
                learner = f"codenet:u{n:05d}"
                session.add(Learner(id=learner, source=SourcePlatform.CODENET, sourceUserId=f"u{n:05d}"))
                session.flush()
                session.add(Submission(
                    id=f"codenet:s{n:05d}", learnerId=learner, problemId=f"codenet-p0000{i % 2}",
                    source=SourcePlatform.CODENET, sourceSubmissionId=f"s{n:05d}",
                    originalLanguage=language, code="x", sourceStatusNorm=verdict,
                    codeSizeBytes=100 + i, attemptNumber=1,
                    compiles=verdict != Verdict.CE,
                ))
    # one IE row must be excluded
    session.add(Learner(id="codenet:uIE", source=SourcePlatform.CODENET, sourceUserId="uIE"))
    session.flush()
    session.add(Submission(
        id="codenet:sIE", learnerId="codenet:uIE", problemId="codenet-p00000",
        source=SourcePlatform.CODENET, sourceSubmissionId="sIE", originalLanguage=Language.C,
        code="x", sourceStatusNorm=Verdict.IE, codeSizeBytes=1, attemptNumber=1,
    ))
    session.flush()


def test_load_candidates_excludes_ie_and_marks_unstable(evalset_session):
    seed_warehouse(evalset_session)
    candidates, context = load_candidates(evalset_session, None)
    assert context["excluded"] == {"status:IE": 1}
    assert len(candidates) == 11 * 25
    assert {c.error_position for c in candidates} == {"UNSTABLE"}
    assert set(context["tercile_thresholds"]) == {
        f"codenet-p0000{p}|{lang}" for p in range(2) for lang in ("C_CPP", "JAVA", "PYTHON")
    }


def test_write_sets_persists_and_refuses_rewrite(evalset_session):
    seed_warehouse(evalset_session)
    candidates, context = load_candidates(evalset_session, None)
    result = draw_sets(candidates, seed=11)
    ids = write_sets(evalset_session, result, context, 11, GIT_SHA, ["codenet-p00000"], 1)
    assert ids["GOLD"] == "GOLD-v1"
    sets = {s.id: s for s in evalset_session.scalars(select(EvalSet))}
    assert sets["CAL-A-v1"].parentSetId == "GOLD-v1"
    assert sets["GOLD-v1"].manifest["randomSeed"] == 11
    count = evalset_session.scalar(
        select(db.func.count()).select_from(EvalSetMember).where(EvalSetMember.evalSetId == "GOLD-v1")
    )
    assert count == len(result.gold)
    with pytest.raises(SamplingError, match="immutable"):
        write_sets(evalset_session, result, context, 11, GIT_SHA, ["codenet-p00000"], 1)


def test_cli_requires_git_sha(app, monkeypatch):
    monkeypatch.delenv("INGEST_GIT_SHA", raising=False)
    runner = CliRunner()
    from app.labeling.gold_sampler import sample_gold_command

    with app.app_context():
        result = runner.invoke(sample_gold_command, ["--seed", "1", "--dry-run"])
    assert result.exit_code != 0
    assert "INGEST_GIT_SHA" in result.output
