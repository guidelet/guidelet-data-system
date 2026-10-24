import random
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.calibration import CalibrationRecord
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import CriterionScore, EvidenceLine, QualityScore
from app.models.types import (
    DataTier,
    EvalSetRole,
    Language,
    License,
    NaReason,
    SourcePlatform,
)
from app.models.warehouse import Learner, Problem, Submission
from app.scoring.service import (
    ScoringRejected,
    effective_records,
    format_identifier,
    own_records,
    save_score,
    shuffled_submission_ids,
    submit_set,
    weighted_total,
)
from app.seeding.seed_loader import load_seed

SEEDS = Path(__file__).resolve().parents[1] / "seeds"


@pytest.fixture
def scoring_data(db_session):
    with Session(
        bind=db_session.connection(),
        join_transaction_mode="create_savepoint",
    ) as seed_session:
        load_seed(seed_session, SEEDS)

    db_session.add_all([
        Problem(
            id="scoring-problem",
            title="Scoring test",
            statement="<p>Test statement</p>",
            sourcePlatform=SourcePlatform.DIRECT,
            sourceId="scoring-problem",
            license=License.MIT,
            tier=DataTier.CURATED,
        ),
        Learner(
            id="scoring-learner",
            source=SourcePlatform.DIRECT,
            sourceUserId="scoring-learner",
        ),
        EvalSet(
            id="scoring-gold",
            role=EvalSetRole.GOLD,
            randomSeed=1,
            scriptGitSha="test",
            manifest={},
        ),
    ])
    db_session.flush()
    db_session.add(EvalSet(
        id="scoring-cal-a",
        role=EvalSetRole.CALA,
        parentSetId="scoring-gold",
        randomSeed=1,
        scriptGitSha="test",
        manifest={},
    ))
    identifiers = [f"scoring-sub-{number:02d}" for number in range(12)]
    db_session.add_all([
        Submission(
            id=identifier,
            learnerId="scoring-learner",
            problemId="scoring-problem",
            source=SourcePlatform.DIRECT,
            sourceSubmissionId=identifier,
            originalLanguage=Language.PYTHON,
            code="a = 1\nb = 2\nc = 3\nprint(a + b + c)\n",
        )
        for identifier in identifiers
    ])
    db_session.flush()
    db_session.add_all([
        EvalSetMember(
            evalSetId="scoring-cal-a",
            submissionId=identifier,
            langGroup="PYTHON",
            statusGroup="AC",
            codeSizeTercile=1,
            errorPosition="T1",
        )
        for identifier in identifiers
    ])
    db_session.flush()
    return "scoring-cal-a", identifiers


def form(**changes):
    return {
        "B1_level": "2",
        "B2_level": "3",
        "B3_level": "4",
        "B1_evidence": "1,2..3,2",
        "B2_evidence": "4",
        "B3_evidence": "1..2",
        "B1_rationale": "Two responsibilities",
        "freeNotes": "Independent first impression",
        "questionsAsked": "A question",
        "uncoveredNotes": "An uncovered case",
        "raterExperience": "3 years",
        **changes,
    }


def counts(session):
    return tuple(
        session.scalar(select(func.count()).select_from(model))
        for model in (
            QualityScore,
            CriterionScore,
            EvidenceLine,
            CalibrationRecord,
        )
    )


def test_save_score_and_weighted_total(db_session, scoring_data):
    eval_set, identifiers = scoring_data
    record = save_score(
        db_session, eval_set, identifiers[0], "hau", form()
    )
    quality = db_session.get(QualityScore, record.qualityScoreId)
    criteria = {
        row.criterionId: row
        for row in db_session.scalars(
            select(CriterionScore).where(
                CriterionScore.qualityScoreId == quality.id
            )
        )
    }
    assert set(criteria) == {"B1", "B2", "B3", "B4"}
    # (2*1.5 + 3*1 + 4*0.5) / (4*1.5 + 4*1 + 4*0.5) = 8/12.
    assert quality.weightedTotal == pytest.approx(8 / 12)
    assert quality.comparable is False
    assert quality.rubricConfigId == "v1.1"
    assert criteria["B4"].score is None
    assert criteria["B4"].naReason == NaReason.NO_TEST_DATA
    assert criteria["B1"].rationale == "Two responsibilities"
    assert set(db_session.execute(
        select(EvidenceLine.criterionId, EvidenceLine.lineNumber)
        .where(EvidenceLine.qualityScoreId == quality.id)
    ).all()) == {
        ("B1", 1), ("B1", 2), ("B1", 3),
        ("B2", 4), ("B3", 1), ("B3", 2),
    }
    assert record.phase == "CAL-A"
    assert record.measurementNumber == 1
    assert record.submittedAt is None
    assert record.freeNotes == "Independent first impression"
    assert record.questionsAsked == "A question"
    assert record.uncoveredNotes == "An uncovered case"
    assert record.raterExperience == "3 years"
    assert re.fullmatch(r"CAL[0-9]{4}-[0-9]{4,}", record.id)
    assert re.fullmatch(r"QSC[0-9]{4}-[0-9]{4,}", quality.id)


def test_b1_na_excludes_both_numerator_and_denominator(
    db_session, scoring_data
):
    eval_set, identifiers = scoring_data
    record = save_score(
        db_session,
        eval_set,
        identifiers[0],
        "hau",
        form(
            B1_level="NOT_APPLICABLE_BY_RUBRIC",
            B1_evidence="",
        ),
    )
    quality = db_session.get(QualityScore, record.qualityScoreId)
    # (3*1 + 4*0.5) / (4*1 + 4*0.5) = 5/6.
    assert quality.weightedTotal == pytest.approx(5 / 6)
    b1 = db_session.get(CriterionScore, (quality.id, "B1"))
    assert b1.score is None
    assert b1.naReason == NaReason.NOT_APPLICABLE_BY_RUBRIC


@pytest.mark.parametrize(
    "changes",
    [
        {"B1_evidence": ""},
        {"B2_level": "1", "B2_evidence": ""},
        {"B3_level": "2", "B3_evidence": ""},
        {"B1_evidence": "1-2"},
        {"B1_evidence": "1,,2"},
        {"B1_evidence": "3..2"},
        {"B1_evidence": "0"},
        {"B1_evidence": "5"},
        {"B1_evidence": "1..999999999"},
        {"B2_level": None},
        {"B2_level": "NOT_APPLICABLE_BY_RUBRIC"},
        {"B3_level": "5"},
        {"B1_level": True},
        {"B1_level": "1.0"},
        {"B1_evidence": "1", "freeNotes": 123},
    ],
)
def test_invalid_save_writes_nothing(db_session, scoring_data, changes):
    eval_set, identifiers = scoring_data
    before = counts(db_session)
    with pytest.raises(ScoringRejected):
        save_score(
            db_session, eval_set, identifiers[0], "hau", form(**changes)
        )
    assert counts(db_session) == before


def test_update_keeps_ids_and_replaces_evidence(
    db_session, scoring_data
):
    eval_set, identifiers = scoring_data
    first = save_score(
        db_session, eval_set, identifiers[0], "hau", form()
    )
    original = (first.id, first.qualityScoreId)
    before = counts(db_session)
    second = save_score(
        db_session,
        eval_set,
        identifiers[0],
        "hau",
        form(B1_level="4", B1_evidence="4", freeNotes="Updated"),
    )
    assert (second.id, second.qualityScoreId) == original
    after = counts(db_session)
    assert after[0] == before[0]
    assert after[1] == before[1]
    assert after[3] == before[3]
    assert second.freeNotes == "Updated"
    assert db_session.scalars(
        select(EvidenceLine.lineNumber).where(
            EvidenceLine.qualityScoreId == second.qualityScoreId,
            EvidenceLine.criterionId == "B1",
        )
    ).all() == [4]

    with pytest.raises(ScoringRejected):
        save_score(
            db_session,
            eval_set,
            identifiers[0],
            "hau",
            form(B1_evidence="999"),
        )
    assert counts(db_session) == after
    db_session.refresh(second)
    assert second.freeNotes == "Updated"


def test_submit_and_correction_chain(db_session, scoring_data):
    eval_set, identifiers = scoring_data
    first = save_score(
        db_session, eval_set, identifiers[0], "hau", form()
    )
    before = counts(db_session)
    with pytest.raises(ScoringRejected, match="Chưa chấm đủ"):
        submit_set(db_session, eval_set, "hau")
    assert counts(db_session) == before
    assert first.submittedAt is None

    for identifier in identifiers[1:]:
        save_score(db_session, eval_set, identifier, "hau", form())
    assert submit_set(db_session, eval_set, "hau") == len(identifiers)
    assert all(
        record.submittedAt is not None
        for record, _ in own_records(db_session, eval_set, "hau")
    )
    submitted_at = first.submittedAt
    assert submit_set(db_session, eval_set, "hau") == len(identifiers)
    assert first.submittedAt == submitted_at

    second = save_score(
        db_session,
        eval_set,
        identifiers[0],
        "hau",
        form(freeNotes="Correction one"),
    )
    third = save_score(
        db_session,
        eval_set,
        identifiers[0],
        "hau",
        form(freeNotes="Correction two"),
    )
    assert second.id != first.id
    assert second.qualityScoreId != first.qualityScoreId
    assert second.correctionOfId == first.id
    assert third.correctionOfId == second.id
    assert second.submittedAt is not None
    assert third.submittedAt is not None
    assert first.freeNotes == "Independent first impression"
    assert second.freeNotes == "Correction one"
    assert effective_records(
        db_session, eval_set, "hau"
    )[identifiers[0]][0].id == third.id


def test_raters_have_independent_records(db_session, scoring_data):
    eval_set, identifiers = scoring_data
    hau = save_score(
        db_session, eval_set, identifiers[0], "hau", form()
    )
    assert effective_records(db_session, eval_set, "khoi") == {}
    khoi = save_score(
        db_session,
        eval_set,
        identifiers[0],
        "khoi",
        form(freeNotes="Khoi private notes"),
    )
    assert khoi.id != hau.id
    assert [
        record.id
        for record, _ in own_records(db_session, eval_set, "hau")
    ] == [hau.id]
    assert [
        record.id
        for record, _ in own_records(db_session, eval_set, "khoi")
    ] == [khoi.id]


def test_shuffle_matches_specification(db_session, scoring_data):
    eval_set, identifiers = scoring_data
    orders = {}
    for rater in ("hau", "khoi"):
        expected = sorted(identifiers)
        random.Random(f"{eval_set}:{rater}").shuffle(expected)
        actual = shuffled_submission_ids(db_session, eval_set, rater)
        assert actual == expected
        assert shuffled_submission_ids(
            db_session, eval_set, rater
        ) == actual
        orders[rater] = actual
    assert orders["hau"] != orders["khoi"]


@pytest.mark.parametrize(
    ("eval_set", "submission", "rater"),
    [
        ("missing-set", "scoring-sub-00", "hau"),
        ("scoring-cal-a", "missing-submission", "hau"),
        ("scoring-cal-a", "scoring-sub-00", "other"),
    ],
)
def test_invalid_scope_writes_nothing(
    db_session, scoring_data, eval_set, submission, rater
):
    before = counts(db_session)
    with pytest.raises(ScoringRejected):
        save_score(db_session, eval_set, submission, rater, form())
    assert counts(db_session) == before


@pytest.mark.parametrize(
    ("role", "phase", "measurement"),
    [
        (EvalSetRole.CAL0, "SMOKE", None),
        (EvalSetRole.CALB, "CAL-B", 2),
        (EvalSetRole.CALC, "CAL-C", 3),
    ],
)
def test_role_phase_mapping(
    db_session, scoring_data, role, phase, measurement
):
    eval_set, identifiers = scoring_data
    db_session.get(EvalSet, eval_set).role = role
    db_session.flush()
    record = save_score(
        db_session, eval_set, identifiers[0], "hau", form()
    )
    assert record.phase == phase
    assert record.measurementNumber == measurement


def test_identifier_uses_local_year_and_minimum_padding():
    now = datetime(2026, 12, 31, 18, 0, tzinfo=UTC)
    assert format_identifier("CAL", 7, now) == "CAL2027-0007"
    assert format_identifier("QSC", 10000, now) == "QSC2027-10000"


def test_weighted_total_without_scores_is_null():
    assert weighted_total(
        {"B1": None, "B4": None},
        {"B1": 1.5, "B4": 1.0},
        4,
    ) is None