import random
import re
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import delete, select, text

from app.models.calibration import (
    CalibrationRecord,
    calibration_record_id_seq,
    quality_score_id_seq,
)
from app.models.eval import EvalSet, EvalSetMember
from app.models.label import CriterionScore, EvidenceLine, QualityScore
from app.models.seed import RubricConfig, RubricWeight
from app.models.types import EvalSetRole, NaReason, ScorerType
from app.models.warehouse import Submission

LOCAL_TIMEZONE = timezone(timedelta(hours=7))
RATERS = frozenset({"hau", "khoi"})
RUBRIC_VERSION = "v1.1"
CRITERIA = ("B1", "B2", "B3", "B4")
ROLE_PHASE = {
    EvalSetRole.CALA: ("CAL-A", 1),
    EvalSetRole.CALB: ("CAL-B", 2),
    EvalSetRole.CALC: ("CAL-C", 3),
    EvalSetRole.GOLD: ("GOLD", None),
    EvalSetRole.CAL0: ("SMOKE", None),
}


class ScoringRejected(ValueError):
    """A scoring operation was rejected without partial writes."""


def validate_rater(rater_id):
    if rater_id not in RATERS:
        raise ScoringRejected("Người chấm không hợp lệ.")


def code_lines(code):
    return code.splitlines()


def shuffled_submission_ids(session, eval_set_id, rater_id):
    validate_rater(rater_id)
    identifiers = sorted(session.scalars(
        select(EvalSetMember.submissionId).where(
            EvalSetMember.evalSetId == eval_set_id
        )
    ).all())
    random.Random(f"{eval_set_id}:{rater_id}").shuffle(identifiers)
    return identifiers


def own_records(session, eval_set_id, rater_id):
    validate_rater(rater_id)
    return session.execute(
        select(CalibrationRecord, QualityScore)
        .join(
            QualityScore,
            CalibrationRecord.qualityScoreId == QualityScore.id,
        )
        .where(
            CalibrationRecord.evalSetId == eval_set_id,
            QualityScore.scorerId == rater_id,
            QualityScore.scorerType == ScorerType.HUMAN,
        )
        .order_by(CalibrationRecord.id)
        .execution_options(populate_existing=True)
    ).all()


def effective_records(session, eval_set_id, rater_id):
    records = own_records(session, eval_set_id, rater_id)
    superseded = {
        record.correctionOfId
        for record, _ in records
        if record.correctionOfId is not None
    }
    result = {}
    for record, quality in records:
        if record.id in superseded:
            continue
        if quality.submissionId in result:
            raise ScoringRejected(
                "Có nhiều bản hiệu lực cho cùng bài và người chấm."
            )
        result[quality.submissionId] = (record, quality)
    return result


def parse_evidence(value, line_count):
    if value is None or value == "":
        return []
    if not isinstance(value, str):
        raise ScoringRejected("Bằng chứng phải là chuỗi số dòng.")

    lines = set()
    for part in value.split(","):
        match = re.fullmatch(
            r"([0-9]+)(?:\.\.([0-9]+))?",
            part.strip(),
        )
        if match is None:
            raise ScoringRejected(
                "Bằng chứng phải có dạng 12,15..18."
            )
        first = int(match[1])
        last = int(match[2]) if match[2] is not None else first
        if not 1 <= first <= last <= line_count:
            raise ScoringRejected(
                f"Số dòng bằng chứng phải trong 1..{line_count}, "
                "đầu khoảng không lớn hơn cuối khoảng."
            )
        lines.update(range(first, last + 1))
    return sorted(lines)


def weighted_total(scores, weights, level_count):
    included = [
        criterion
        for criterion, score in scores.items()
        if score is not None
    ]
    if not included:
        return None
    numerator = sum(
        scores[criterion] * weights[criterion]
        for criterion in included
    )
    denominator = sum(
        level_count * weights[criterion]
        for criterion in included
    )
    return numerator / denominator


def format_identifier(prefix, number, now):
    year = now.astimezone(LOCAL_TIMEZONE).year
    return f"{prefix}{year}-{number:04d}"


def _lock(session, eval_set_id, rater_id):
    session.execute(
        text(
            "SELECT pg_advisory_xact_lock("
            "hashtextextended(:scoring_key, 0))"
        ),
        {"scoring_key": f"scoring:{eval_set_id}:{rater_id}"},
    )


def _optional_text(form, name):
    value = form.get(name)
    if value is not None and not isinstance(value, str):
        raise ScoringRejected(f"{name} phải là văn bản.")
    return value or None


def _validate_form(form, line_count):
    scores = {}
    reasons = {}
    evidence = {}
    rationales = {}

    for criterion in ("B1", "B2", "B3"):
        value = form.get(f"{criterion}_level")
        if (
            criterion == "B1"
            and value == NaReason.NOT_APPLICABLE_BY_RUBRIC.value
        ):
            score = None
            reason = NaReason.NOT_APPLICABLE_BY_RUBRIC
        elif (
            type(value) is int and value in (1, 2, 3, 4)
        ) or (
            isinstance(value, str) and value in ("1", "2", "3", "4")
        ):
            score = int(value)
            reason = None
        else:
            raise ScoringRejected(
                f"{criterion}: chọn mức 1–4"
                + (" hoặc N/A." if criterion == "B1" else ".")
            )

        lines = parse_evidence(
            form.get(f"{criterion}_evidence"), line_count
        )
        if score in (1, 2) and not lines:
            raise ScoringRejected(
                f"{criterion}: mức 1–2 phải có số dòng bằng chứng."
            )
        scores[criterion] = score
        reasons[criterion] = reason
        evidence[criterion] = lines
        rationales[criterion] = _optional_text(
            form, f"{criterion}_rationale"
        )

    scores["B4"] = None
    reasons["B4"] = NaReason.NO_TEST_DATA
    evidence["B4"] = []
    rationales["B4"] = None

    notes = {
        name: _optional_text(form, name)
        for name in (
            "freeNotes",
            "questionsAsked",
            "uncoveredNotes",
            "raterExperience",
        )
    }
    return scores, reasons, evidence, rationales, notes


def save_score(session, eval_set_id, submission_id, rater_id, form):
    validate_rater(rater_id)

    with session.begin_nested():
        _lock(session, eval_set_id, rater_id)
        eval_set = session.get(EvalSet, eval_set_id)
        member = session.get(
            EvalSetMember, (eval_set_id, submission_id)
        )
        if eval_set is None or member is None:
            raise ScoringRejected("Bài không thuộc tập chấm.")

        submission = session.get(Submission, submission_id)
        scores, reasons, evidence, rationales, notes = _validate_form(
            form, len(code_lines(submission.code))
        )

        config = session.get(RubricConfig, RUBRIC_VERSION)
        weights = dict(session.execute(
            select(RubricWeight.criterionId, RubricWeight.weight)
            .where(RubricWeight.rubricConfigId == RUBRIC_VERSION)
        ).all())
        if (
            config is None
            or config.levelCount != 4
            or set(weights) != set(CRITERIA)
        ):
            raise ScoringRejected(
                "Chưa có đầy đủ barem v1.1; cần chạy seed load."
            )
        total = weighted_total(scores, weights, config.levelCount)
        current = effective_records(
            session, eval_set_id, rater_id
        ).get(submission_id)
        now = datetime.now(UTC)

        if current is not None and current[0].submittedAt is None:
            record, quality = current
            session.execute(
                delete(EvidenceLine).where(
                    EvidenceLine.qualityScoreId == quality.id
                )
            )
            session.execute(
                delete(CriterionScore).where(
                    CriterionScore.qualityScoreId == quality.id
                )
            )
        else:
            quality = QualityScore(
                id=format_identifier(
                    "QSC",
                    session.scalar(quality_score_id_seq.next_value()),
                    now,
                ),
                submissionId=submission_id,
                scorerType=ScorerType.HUMAN,
                scorerId=rater_id,
                rubricConfigId=RUBRIC_VERSION,
                comparable=False,
                scoredAt=now,
            )
            session.add(quality)
            session.flush()
            phase, measurement = ROLE_PHASE[eval_set.role]
            record = CalibrationRecord(
                id=format_identifier(
                    "CAL",
                    session.scalar(
                        calibration_record_id_seq.next_value()
                    ),
                    now,
                ),
                qualityScoreId=quality.id,
                evalSetId=eval_set_id,
                phase=phase,
                measurementNumber=measurement,
                correctionOfId=current[0].id if current else None,
                submittedAt=now if current else None,
            )
            session.add(record)

        quality.weightedTotal = total
        quality.comparable = False
        quality.scoredAt = now
        for name, value in notes.items():
            setattr(record, name, value)

        session.add_all([
            CriterionScore(
                qualityScoreId=quality.id,
                criterionId=criterion,
                rubricConfigId=RUBRIC_VERSION,
                score=scores[criterion],
                naReason=reasons[criterion],
                rationale=rationales[criterion],
            )
            for criterion in CRITERIA
        ])
        session.flush()
        session.add_all([
            EvidenceLine(
                qualityScoreId=quality.id,
                criterionId=criterion,
                lineNumber=line,
            )
            for criterion in CRITERIA
            for line in evidence[criterion]
        ])
        session.flush()
        return record


def submit_set(session, eval_set_id, rater_id):
    validate_rater(rater_id)

    with session.begin_nested():
        _lock(session, eval_set_id, rater_id)
        if session.get(EvalSet, eval_set_id) is None:
            raise ScoringRejected("Không tìm thấy tập chấm.")

        members = set(session.scalars(
            select(EvalSetMember.submissionId).where(
                EvalSetMember.evalSetId == eval_set_id
            )
        ).all())
        current = effective_records(session, eval_set_id, rater_id)
        missing = sorted(members - set(current))
        if missing:
            raise ScoringRejected(
                "Chưa chấm đủ bài: " + ", ".join(missing)
            )

        now = datetime.now(UTC)
        for record, _ in own_records(
            session, eval_set_id, rater_id
        ):
            if record.submittedAt is None:
                record.submittedAt = now
        session.flush()
        return len(members)