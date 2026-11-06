"""v2 sampler invariants on PostgreSQL 16 with real Alembic migrations."""

import json
import random
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.common.uow import UnitOfWork
from app.labeling import mixed_repository
from app.labeling.mixed_sampling import (
    QUOTAS,
    REDISTRIBUTED_QUOTAS,
    MixedCandidate,
    assign_fixed_rounds,
    draw_subsets,
    match_openr1,
    redistribution_policy,
    validate_sets,
)
from app.labeling.mixed_service import MixedSampleOptions, run_mixed_sample
from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import QualityScore
from app.models.seed import RubricConfig
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    ScorerType,
    SourcePlatform,
    Verdict,
)
from app.models.warehouse import Learner, Problem, Submission
from app.scoring.service import ROLE_PHASE, ordered_submission_ids

pytestmark = pytest.mark.usefixtures("app")


@pytest.fixture
def corpus(evalset_session, tmp_path):
    session = evalset_session
    session.expire_on_commit = False
    with UnitOfWork(session, mode="request"):
        session.add(
            Problem(
                id="codenet-p",
                title="Old",
                statement="old",
                sourcePlatform=SourcePlatform.CODENET,
                sourceId="p",
                license=License.CODENET,
                tier=DataTier.BULK,
            )
        )
        session.add(
            Learner(id="learner", source=SourcePlatform.CODENET, sourceUserId="learner")
        )
        session.add(RubricConfig(id="mixed-old-rubric", levelCount=4))
        for name, role in (
            ("GOLD-v1", EvalSetRole.GOLD),
            ("CAL-0-v1", EvalSetRole.CAL0),
            ("CAL-A-v1", EvalSetRole.CALA),
            ("CAL-B-v1", EvalSetRole.CALB),
        ):
            session.add(
                EvalSet(
                    id=name,
                    role=role,
                    parentSetId=None if role == EvalSetRole.GOLD else "GOLD-v1",
                    randomSeed=1,
                    scriptGitSha="a" * 40,
                    manifest={"old": name},
                )
            )
            session.flush()
        for index in range(200):
            language = (Language.C, Language.JAVA, Language.PYTHON)[index % 3]
            status = ("AC", "ERR", "TLE_MLE", "CE")[index % 4]
            sid = f"old-{index:03d}"
            session.add(
                Submission(
                    id=sid,
                    learnerId="learner",
                    problemId="codenet-p",
                    source=SourcePlatform.CODENET,
                    sourceSubmissionId=sid,
                    originalLanguage=language,
                    sourceStatusNorm=Verdict.AC,
                    code="old",
                    codeSizeBytes=3,
                )
            )
            session.flush()
            membership = dict(
                submissionId=sid,
                langGroup={
                    Language.C: "C_CPP",
                    Language.JAVA: "JAVA",
                    Language.PYTHON: "PYTHON",
                }[language],
                statusGroup=status,
                codeSizeTercile=index % 3 + 1,
                errorPosition="UNSTABLE",
            )
            session.add(EvalSetMember(evalSetId="GOLD-v1", **membership))
            if index < 100:
                session.add(
                    EvalSetMember(
                        evalSetId="CAL-0-v1"
                        if index < 20
                        else "CAL-A-v1"
                        if index < 60
                        else "CAL-B-v1",
                        **membership,
                    )
                )
        session.flush()
        session.add(
            QualityScore(
                id="preserve-score",
                submissionId="old-000",
                scorerType=ScorerType.HUMAN,
                scorerId="hau",
                rubricConfigId="mixed-old-rubric",
                comparable=False,
            )
        )
        session.flush()
        session.add(
            CalibrationRecord(
                id="preserve-calibration",
                qualityScoreId="preserve-score",
                evalSetId="CAL-0-v1",
                phase="SMOKE",
            )
        )
        for lang_index, language in enumerate(
            (Language.CPP, Language.JAVA, Language.PYTHON)
        ):
            for outcome in ("AC", "NOT_AC"):
                for index in range(35):
                    pid = f"cf-{lang_index}-{outcome}-{index}"
                    sid = f"submission-{pid}"
                    session.add(
                        Problem(
                            id=pid,
                            title=pid,
                            statement="Task",
                            sourcePlatform=SourcePlatform.CODEFORCES,
                            sourceId=pid,
                            license=License.OPENR1_ODC_BY,
                            tier=DataTier.BULK,
                            externalDifficulty="800",
                        )
                    )
                    session.flush()
                    verdict = (
                        Verdict.AC
                        if outcome == "AC"
                        else (Verdict.WA, Verdict.TLE, Verdict.CE)[index % 3]
                    )
                    session.add(
                        Submission(
                            id=sid,
                            learnerId="learner",
                            problemId=pid,
                            source=SourcePlatform.CODEFORCES,
                            sourceSubmissionId=sid,
                            originalLanguage=language,
                            sourceStatusNorm=verdict,
                            code="new",
                            codeSizeBytes=index + 1,
                        )
                    )
        session.flush()
        session.add(
            Submission(
                id="skip",
                learnerId="learner",
                problemId="cf-0-AC-0",
                source=SourcePlatform.CODEFORCES,
                sourceSubmissionId="skip",
                originalLanguage=Language.CPP,
                sourceStatusNorm=Verdict.SKIPPED,
                code="skip",
                codeSizeBytes=4,
            )
        )
    return session, MixedSampleOptions(7, "b" * 40, tmp_path)


def snapshot(session):
    with UnitOfWork(session, mode="request"):
        return {
            "sets": [
                (s.id, s.role, s.parentSetId, s.randomSeed, s.scriptGitSha, s.manifest)
                for s in session.scalars(
                    select(EvalSet)
                    .where(
                        EvalSet.id.in_(["GOLD-v1", "CAL-0-v1", "CAL-A-v1", "CAL-B-v1"])
                    )
                    .order_by(EvalSet.id)
                )
            ],
            "members": session.execute(
                select(
                    EvalSetMember.evalSetId,
                    EvalSetMember.submissionId,
                    EvalSetMember.langGroup,
                    EvalSetMember.statusGroup,
                    EvalSetMember.codeSizeTercile,
                    EvalSetMember.errorPosition,
                    EvalSetMember.sparseCell,
                ).where(
                    EvalSetMember.evalSetId.in_(
                        ["GOLD-v1", "CAL-0-v1", "CAL-A-v1", "CAL-B-v1"]
                    )
                )
            ).all(),
            "rubric": session.get(QualityScore, "preserve-score").rubricConfigId,
            "calibration": session.get(CalibrationRecord, "preserve-calibration").phase,
        }


def test_success_reproducibility_and_no_v1_mutations(corpus):
    session, options = corpus
    before = snapshot(session)
    first = run_mixed_sample(session, replace(options, dry_run=True))
    second = run_mixed_sample(session, replace(options, dry_run=True))
    assert first["status"] == second["status"] == "dry_run"
    assert first["sets"] == second["sets"]
    assert first["population"]["excluded_SKIPPED"] == 1
    assert all(
        m["submission_id"] != "skip" for m in first["sets"]["GOLD-v2"]["members"]
    )
    result = run_mixed_sample(session, options)
    assert result["status"] == "written"
    assert result["gold_C_by_source"] == {"CODENET": 33}
    assert all(cell["shortfall"] == 0 for cell in result["cells"])
    assert snapshot(session) == before
    with UnitOfWork(session, mode="request"):
        assert session.scalar(select(func.count()).select_from(EvalSet)) == 8
        for name, size in (
            ("GOLD-v2", 200),
            ("CAL-0-v2", 20),
            ("CAL-C-v1", 40),
            ("CAL-D-v1", 40),
        ):
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(EvalSetMember)
                    .where(EvalSetMember.evalSetId == name)
                )
                == size
            )
        assert session.get(EvalSet, "CAL-D-v1").role == EvalSetRole.CALD
        assert ROLE_PHASE[EvalSetRole.CALD] == ("CAL-D", 4)
        for name in ("GOLD-v2", "CAL-0-v2", "CAL-C-v1", "CAL-D-v1"):
            assert mixed_repository.member_round_mismatches(session, name) == []
        for name in ("CAL-C-v1", "CAL-D-v1"):
            for number in (1, 2):
                rows = mixed_repository.members_for_round(session, name, number)
                assert len(rows) == 20 and all(row.round == number for row in rows)
        assert (
            session.scalar(
                select(func.count())
                .select_from(EvalSetMember)
                .where(
                    EvalSetMember.evalSetId.in_(
                        ["GOLD-v1", "CAL-0-v1", "CAL-A-v1", "CAL-B-v1"]
                    ),
                    EvalSetMember.round.is_not(None),
                )
            )
            == 0
        )
        assert result["sets"]["CAL-C-v1"]["measurementNumber"] == 3
        assert result["sets"]["CAL-D-v1"]["measurementNumber"] == 4
    with pytest.raises(ValueError, match="immutable"):
        run_mixed_sample(session, options)
    assert snapshot(session) == before


@pytest.mark.parametrize("dry_run", [True, False])
def test_shortfall_records_all_filter_stages_and_never_writes(corpus, dry_run):
    session, options = corpus
    with UnitOfWork(session, mode="request"):
        session.query(Problem).filter(Problem.id.like("cf-1-AC-%")).update(
            {Problem.externalDifficulty: "2000"}, synchronize_session=False
        )
    before = snapshot(session)
    result = run_mixed_sample(session, replace(options, dry_run=dry_run))
    assert result["status"] == "blocked_shortfall"
    cell = next(
        c
        for c in result["cells"]
        if (c["language_group"], c["outcome"]) == ("JAVA", "AC")
    )
    assert cell["target"] == cell["shortfall"] == 17
    assert cell["warehouse_rows"] == cell["after_skipped"] == 35
    assert (
        cell["after_rating"]
        == cell["after_unique_problem"]
        == cell["selected_after_global_problem_uniqueness"]
        == 0
    )
    assert all(
        c["selected_after_global_problem_uniqueness"] <= c["target"]
        for c in result["cells"]
    )
    assert result["sets"] == {}
    assert (
        json.loads(Path(result["manifest_path"]).read_text())["status"]
        == "blocked_shortfall"
    )
    with UnitOfWork(session, mode="request"):
        assert session.scalar(select(func.count()).select_from(EvalSet)) == 4
    assert snapshot(session) == before


def test_wrong_codenet_remainder_blocks(corpus):
    session, options = corpus
    with UnitOfWork(session, mode="request"):
        session.query(EvalSetMember).filter_by(
            evalSetId="GOLD-v1", submissionId="old-199"
        ).delete()
    report = run_mixed_sample(session, replace(options, dry_run=True))
    assert report["status"] == "blocked_baseline"
    assert report["codenet_remaining_count"] == 99
    assert report["sets"] == {}


def member(sid, problem, lang, status="AC"):
    return MixedCandidate(sid, problem, "CODEFORCES", lang, lang, status, 1)


def test_maximum_matching_avoids_false_deficits_and_is_reproducible():
    candidates = [
        member("a", "shared", "JAVA"),
        member("b", "java-only", "JAVA"),
        member("c", "shared", "PYTHON"),
    ]
    quotas = {("JAVA", "AC"): 1, ("PYTHON", "AC"): 1}
    chosen, cells = match_openr1(candidates, 3, quotas)
    assert len(chosen) == 2 and all(cell["shortfall"] == 0 for cell in cells.values())
    assert len({m.problem_id for m in chosen}) == 2
    random.Random(1).shuffle(candidates)
    assert match_openr1(candidates, 3, quotas)[0] == chosen
    _, cells = match_openr1(candidates[:1], 3, quotas)
    assert sum(cell["shortfall"] for cell in cells.values()) == 1


def test_global_one_problem_limit_reports_competing_cells():
    candidates = [member("a", "same", "JAVA"), member("b", "same", "PYTHON")]
    chosen, cells = match_openr1(
        candidates, 4, {("JAVA", "AC"): 1, ("PYTHON", "AC"): 1}
    )
    assert len(chosen) == 1 and sum(c["shortfall"] for c in cells.values()) == 1


def test_new_set_order_is_stable_per_rater_and_v1_unchanged(corpus):
    session, options = corpus
    run_mixed_sample(session, options)
    with UnitOfWork(session, mode="request"):
        a = ordered_submission_ids(session, "GOLD-v2", "hau")
        b = ordered_submission_ids(session, "GOLD-v2", "khoi")
        assert a != b and set(a) == set(b) and len(a) == 200
        assert a == ordered_submission_ids(session, "GOLD-v2", "hau")
        assert ordered_submission_ids(
            session, "GOLD-v1", "hau"
        ) == ordered_submission_ids(session, "GOLD-v1", "khoi")


def test_relation_validation_rejects_overlap(corpus):
    session, options = corpus
    result = run_mixed_sample(session, replace(options, dry_run=True))
    gold = [MixedCandidate(**m) for m in result["sets"]["GOLD-v2"]["members"]]
    sets, rounds, remaining = draw_subsets(gold, 7)
    sets["CAL-D-v1"][0] = sets["CAL-C-v1"][0]
    with pytest.raises(ValueError):
        validate_sets(sets, rounds, remaining)


def test_cli_dry_run_emits_manifest_and_blocked_exit(corpus, app, monkeypatch):
    from types import SimpleNamespace

    from app.labeling import mixed_cli

    session, options = corpus
    monkeypatch.setattr(mixed_cli, "db", SimpleNamespace(session=session))
    with UnitOfWork(session, mode="request"):
        session.query(Problem).filter(Problem.id.like("cf-1-AC-%")).update(
            {Problem.externalDifficulty: "2000"}, synchronize_session=False
        )
    result = app.test_cli_runner().invoke(
        args=[
            "evalset",
            "sample-gold-mixed",
            "--seed",
            "7",
            "--git-sha",
            "a" * 40,
            "--manifests-dir",
            str(options.manifests_dir),
            "--dry-run",
        ]
    )
    assert result.exit_code == 1
    assert "blocked_shortfall" in result.output and "MANIFEST" in result.output
    assert "EXCLUDED SKIPPED=1" in result.output and "all C members" in result.output


def test_redistribution_preserves_totals_and_is_exactly_the_approved_plan():
    policy = redistribution_policy()
    assert policy["reason"] == "redistribute_same_verdict"
    expected = {
        ("C_CPP", "AC"): 21,
        ("C_CPP", "NOT_AC"): 14,
        ("JAVA", "AC"): 10,
        ("JAVA", "NOT_AC"): 5,
        ("PYTHON", "AC"): 20,
        ("PYTHON", "NOT_AC"): 30,
    }
    assert REDISTRIBUTED_QUOTAS == expected
    adjusted = dict(QUOTAS)
    for transfer in policy["transfers"]:
        donor = tuple(transfer["from_cell"].split("|"))
        recipient = tuple(transfer["to_cell"].split("|"))
        assert donor[1] == recipient[1]
        assert transfer["reason"] == "redistribute_same_verdict"
        adjusted[donor] -= transfer["count"]
        adjusted[recipient] += transfer["count"]
    assert adjusted == expected
    assert sum(adjusted.values()) == 100
    assert sum(n for (lang, verdict), n in adjusted.items() if verdict == "AC") == 51
    assert (
        sum(n for (lang, verdict), n in adjusted.items() if verdict == "NOT_AC") == 49
    )
    assert (
        sum(t["count"] for t in policy["transfers"] if t["to_cell"] == "PYTHON|NOT_AC")
        == 14
    )


def test_explicit_redistribution_dry_run_records_original_and_effective_quotas(
    corpus, monkeypatch
):
    from collections import Counter

    session, options = corpus
    before = snapshot(session)

    def no_write(*args, **kwargs):
        pytest.fail("dry-run must never call persistence")

    monkeypatch.setattr(mixed_repository, "write_new_sets", no_write)
    options = replace(options, dry_run=True, redistribute_same_verdict=True)
    first = run_mixed_sample(session, options)
    second = run_mixed_sample(session, options)
    assert first["status"] == "dry_run"
    assert first["sets"] == second["sets"]
    members = [MixedCandidate(**row) for row in first["sets"]["GOLD-v2"]["members"]]
    assert len(members) == 200
    openr1 = [m for m in members if m.source == "CODEFORCES"]
    assert Counter(m.binary_cell for m in openr1) == REDISTRIBUTED_QUOTAS
    assert len({m.problem_id for m in openr1}) == 100
    assert first["quota_policy"]["reason"] == "redistribute_same_verdict"
    for cell in first["cells"]:
        key = cell["language_group"], cell["outcome"]
        assert cell["original_target"] == QUOTAS[key]
        assert cell["original_shortfall"] == 0
        assert (
            cell["target"]
            == cell["original_target"]
            + cell["redistributed_in"]
            - cell["redistributed_out"]
        )
        assert cell["shortfall"] == 0
    assert first["sets"]["GOLD-v2"]["quota_policy"] == first["quota_policy"]
    assert snapshot(session) == before


@pytest.mark.parametrize("dry_run", [True, False])
def test_redistribution_recipient_shortage_still_stops_without_further_filling(
    corpus, dry_run
):
    session, options = corpus
    with UnitOfWork(session, mode="request"):
        for index in range(20, 35):
            session.query(Submission).filter_by(
                id=f"submission-cf-2-NOT_AC-{index}"
            ).update(
                {Submission.problemId: f"cf-2-NOT_AC-{index - 20}"},
                synchronize_session=False,
            )
    result = run_mixed_sample(
        session, replace(options, dry_run=dry_run, redistribute_same_verdict=True)
    )
    assert result["status"] == "blocked_shortfall" and result["sets"] == {}
    recipient = next(
        c
        for c in result["cells"]
        if (c["language_group"], c["outcome"]) == ("PYTHON", "NOT_AC")
    )
    assert recipient["original_target"] == 16
    assert recipient["after_rating"] == 35 and recipient["after_unique_problem"] == 20
    assert recipient["target"] == 30 and recipient["shortfall"] == 10
    assert all(
        c["selected_after_global_problem_uniqueness"] <= c["target"]
        for c in result["cells"]
    )
    with UnitOfWork(session, mode="request"):
        assert session.scalar(select(func.count()).select_from(EvalSet)) == 4


def test_cli_explicit_approved_redistribution_flag(corpus, app, monkeypatch):
    from types import SimpleNamespace

    from app.labeling import mixed_cli

    session, options = corpus
    monkeypatch.setattr(mixed_cli, "db", SimpleNamespace(session=session))
    response = app.test_cli_runner().invoke(
        args=[
            "evalset",
            "sample-gold-mixed",
            "--seed",
            "20261106",
            "--git-sha",
            "a" * 40,
            "--manifests-dir",
            str(options.manifests_dir),
            "--dry-run",
            "--redistribute-same-verdict",
        ]
    )
    assert response.exit_code == 0, response.output
    assert "QUOTA_POLICY redistribute_same_verdict" in response.output
    assert (
        "TRANSFER JAVA|AC -> C_CPP|AC count=4 reason=redistribute_same_verdict"
        in response.output
    )
    assert "PYTHON|NOT_AC | 30" in response.output


def test_fixed_rounds_balance_actual_languages_and_do_not_change_membership():
    from collections import Counter

    specs = [
        ("CODENET", "C", 5),
        ("CODENET", "CPP", 5),
        ("CODENET", "JAVA", 5),
        ("CODENET", "PYTHON", 5),
        ("CODEFORCES", "CPP", 9),
        ("CODEFORCES", "JAVA", 3),
        ("CODEFORCES", "PYTHON", 8),
    ]
    pool = [
        MixedCandidate(
            f"{source}-{language}-{index}",
            f"p-{source}-{language}-{index}",
            source,
            language,
            "C_CPP" if language in ("C", "CPP") else language,
            "AC" if index % 2 else "ERR",
            index % 3 + 1,
        )
        for source, language, size in specs
        for index in range(size)
    ]
    first = assign_fixed_rounds(pool, random.Random(20261106))
    second = assign_fixed_rounds(list(reversed(pool)), random.Random(20261106))
    assert {m.submission_id: m.round for m in first} == {
        m.submission_id: m.round for m in second
    }
    assert {m.submission_id for m in first} == {m.submission_id for m in pool}
    assert Counter(m.round for m in first) == {1: 20, 2: 20}
    assert Counter((m.source, m.round) for m in first) == {
        (source, number): 10
        for source in ("CODENET", "CODEFORCES")
        for number in (1, 2)
    }
    for source, language, _ in specs:
        for outcome in ("AC", "NOT_AC"):
            counts = Counter(
                m.round
                for m in first
                if (m.source, m.language, m.binary_cell[1])
                == (source, language, outcome)
            )
            assert abs(counts[1] - counts[2]) <= 1


@pytest.mark.parametrize("bad", ["missing", "19/21", "other_role"])
def test_service_rejects_invalid_fixed_round_membership(corpus, bad):
    session, options = corpus
    plan = run_mixed_sample(session, replace(options, dry_run=True))
    gold = [MixedCandidate(**m) for m in plan["sets"]["GOLD-v2"]["members"]]
    sets, rounds, remaining = draw_subsets(gold, options.seed)
    if bad == "missing":
        sets["CAL-C-v1"][0] = replace(sets["CAL-C-v1"][0], round=None)
    elif bad == "19/21":
        index = next(i for i, m in enumerate(sets["CAL-C-v1"]) if m.round == 1)
        sets["CAL-C-v1"][index] = replace(sets["CAL-C-v1"][index], round=2)
    else:
        sets["GOLD-v2"][0] = replace(sets["GOLD-v2"][0], round=1)
    with pytest.raises(ValueError, match="round"):
        validate_sets(sets, rounds, remaining)


def test_round_manifest_column_mismatch_is_detected(corpus):
    session, options = corpus
    run_mixed_sample(session, options)
    with UnitOfWork(session, mode="request"):
        row = mixed_repository.members_for_round(session, "CAL-C-v1", 1)[0]
        identifier = row.submissionId
        row.round = 2
        session.flush()
        assert mixed_repository.member_round_mismatches(session, "CAL-C-v1") == [
            identifier
        ]


def test_creation_rolls_back_on_round_manifest_column_mismatch(corpus, monkeypatch):
    session, options = corpus
    before = snapshot(session)
    monkeypatch.setattr(
        mixed_repository, "member_round_mismatches", lambda *args: ["injected-mismatch"]
    )
    with pytest.raises(ValueError, match="differ from manifest"):
        run_mixed_sample(session, options)
    with UnitOfWork(session, mode="request"):
        assert session.scalar(select(func.count()).select_from(EvalSet)) == 4
    assert snapshot(session) == before
