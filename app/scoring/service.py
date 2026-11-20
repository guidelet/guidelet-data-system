
from __future__ import annotations

import hashlib
import json
import random
import re
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.common.uow import UnitOfWork
from app.models.calibration import (
    CalibrationRecord,
    calibration_record_id_seq,
    quality_score_id_seq,
)
from app.models.eval import EvalSet
from app.models.label import CriterionScore, EvidenceLine, QualityScore
from app.models.template_agreement import EvalSetScoringConfig, TemplateAgreement
from app.models.types import EvalSetRole, NaReason, ScorerType
from app.models.warehouse import Submission
from app.scoring.checklist import build_checklist
from app.scoring.compact import prepare_score, uses_compact
from app.scoring.conditions import prepare_score as prepare_conditions
from app.scoring.conditions import uses_conditions
from app.scoring.indentation import analyze_indentation
from app.scoring.repository import ScoringRepository
from app.scoring.rubric import LATEST_RUBRIC as RUBRIC
from app.scoring.rubric import load_rubric, rubric_view
from app.scoring.rubric_v15 import prepare_v15, score_version
from app.scoring.schemas import (
    IndentationHints,
    RubricContext,
    ScoreSubject,
    ScoringNavigation,
    SetSummary,
    SubmissionSummary,
)
from app.scoring.set_policy import is_archived

LOCAL_TIMEZONE = timezone(timedelta(hours=7))
RATERS = frozenset({"hau", "khoi"})
CRITERIA = ("B1", "B2", "B3", "B4")
ROLE_PHASE = {
    EvalSetRole.CALA: ("CAL-A", 1),
    EvalSetRole.CALB: ("CAL-B", 2),
    EvalSetRole.CALC: ("CAL-C", 3),
    EvalSetRole.CALD: ("CAL-D", 4),
    EvalSetRole.GOLD: ("GOLD", None),
    EvalSetRole.CAL0: ("SMOKE", None),
    EvalSetRole.CALIBRATION: ("SMOKE", None),
}


class ScoringRejected(ValueError):
    """A scoring operation was rejected without partial writes."""


class ScoringNotFound(LookupError):
    """The requested evaluation set or membership does not exist."""


def find_set(session: Session, eval_set_id: str) -> EvalSet:
    result = ScoringRepository(session).eval_set(eval_set_id)
    if result is None:
        raise ScoringNotFound(eval_set_id)
    return result


def score_subject(session: Session, eval_set_id: str, submission_id: str) -> ScoreSubject:
    repository = ScoringRepository(session)
    if repository.member(eval_set_id, submission_id) is None:
        raise ScoringNotFound(submission_id)
    submission = repository.submission(submission_id)
    return ScoreSubject(submission, repository.problem(submission.problemId))


def previous_experience(session: Session, rater: str) -> str:
    return ScoringRepository(session).previous_experience(rater)


def validate_rater(rater_id: str) -> None:
    if rater_id not in RATERS:
        raise ScoringRejected("Người chấm không hợp lệ.")


def code_lines(code: str) -> list[str]:
    return code.splitlines()


def member_rounds(session, eval_set_id):
    repository = ScoringRepository(session)
    eval_set = repository.eval_set(eval_set_id)
    if eval_set is None or eval_set.manifest.get("sampler") != "mixed-v2":
        return {}
    if eval_set.role == EvalSetRole.CAL0:
        result = eval_set.manifest.get("practiceRound", {})
    elif eval_set.role in (EvalSetRole.CALC, EvalSetRole.CALD):
        result = {identifier: number for number in (1, 2) for identifier in repository.member_ids_for_round(eval_set_id, number)}
    else:
        return {}
    if set(result) != set(repository.member_ids(eval_set_id)) or any(number not in (1, 2) for number in result.values()):
        raise ScoringRejected("Tập thiếu thông tin vòng/lượt cố định.")
    return result


def ordered_submission_ids(session: Session, eval_set_id: str, rater_id: str, round_number=None) -> list[str]:
    """Read each problem once: problem, language value, submission identifier."""
    validate_rater(rater_id)
    repository = ScoringRepository(session)
    members = repository.submissions(repository.member_ids(eval_set_id))
    identifiers = [item.id for item in sorted(
        members, key=lambda item: (item.problemId, item.originalLanguage.value, item.id)
    )]
    eval_set = repository.eval_set(eval_set_id)
    rounds = member_rounds(session, eval_set_id)
    if round_number is not None and round_number not in (1, 2):
        raise ScoringRejected("Vòng/lượt phải là 1 hoặc 2.")
    if eval_set is not None and eval_set.manifest.get("sampler") == "mixed-v2":
        if rounds:
            ordered = []
            for number in (1, 2):
                group = [identifier for identifier in identifiers if rounds[identifier] == number]
                seed = hashlib.sha256(f"{eval_set.randomSeed}:{eval_set_id}:{rater_id}:{number}".encode()).digest()
                random.Random(int.from_bytes(seed, "big")).shuffle(group)
                if round_number is None or round_number == number:
                    ordered.extend(group)
            return ordered
        seed = hashlib.sha256(f"{eval_set.randomSeed}:{eval_set_id}:{rater_id}".encode()).digest()
        random.Random(int.from_bytes(seed, "big")).shuffle(identifiers)
    return identifiers

def own_records(session: Session, eval_set_id: str, rater_id: str) -> list[tuple[CalibrationRecord, QualityScore]]:
    validate_rater(rater_id)
    return ScoringRepository(session).records(eval_set_id, rater_id)

def effective_records(session: Session, eval_set_id: str, rater_id: str) -> dict[str, tuple[CalibrationRecord, QualityScore]]:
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


def parse_evidence(value: object, line_count: int) -> list[int]:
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


def weighted_total(scores: dict[str, int | None], weights: dict[str, float], level_count: int) -> float | None:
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


def format_identifier(prefix: str, number: int, now: datetime) -> str:
    year = now.astimezone(LOCAL_TIMEZONE).year
    return f"{prefix}{year}-{number:04d}"


def _lock(session, eval_set_id, rater_id):
    ScoringRepository(session).lock(eval_set_id, rater_id)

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


def save_score(session: Session, eval_set_id: str, submission_id: str, rater_id: str, form: Mapping[str, object]) -> CalibrationRecord:
    validate_rater(rater_id)

    with UnitOfWork(session, mode="nested"):
        if is_archived(eval_set_id):
            raise ScoringRejected("Tập đã lưu trữ — chỉ đọc.")
        _lock(session, eval_set_id, rater_id)
        eval_set = ScoringRepository(session).eval_set(eval_set_id)
        member = ScoringRepository(session).member(eval_set_id, submission_id)
        if eval_set is None or member is None:
            raise ScoringRejected("Bài không thuộc tập chấm.")

        # Share the lock with template reopening, including scores in other sets.
        submission = session.scalars(select(Submission).where(
            Submission.id == submission_id
        ).with_for_update()).one()
        current = effective_records(
            session, eval_set_id, rater_id
        ).get(submission_id)
        scoring_config = session.get(EvalSetScoringConfig, eval_set_id)
        rubric_version = score_version(current, scoring_config, rubric_context(current).record_config_id)
        checklist = None
        if rubric_version == "v1.5":
            agreement = session.get(TemplateAgreement, (eval_set_id, submission_id), populate_existing=True)
            if scoring_config and scoring_config.require_template_agreement and (agreement is None or not agreement.confirmed_by):
                raise ScoringRejected("Cần thống nhất template trước khi chấm.")
            try:
                form, checklist = prepare_v15(form, submission.code, agreement.mask if agreement and agreement.confirmed_by else {"confirmed": [], "kept": []}, submission.originalLanguage)
            except ValueError as exc:
                raise ScoringRejected(str(exc)) from exc
        conditions_mode = rubric_version == "v1.4" or rubric_version == "v1.3" and uses_conditions(current)
        compact_mode = rubric_version == "v1.3" and not conditions_mode and uses_compact(current)
        if conditions_mode:
            try:
                prepared = prepare_conditions(form, submission.code, parse_evidence, version=rubric_version)
                form, checklist = prepared.form, prepared.checklist
            except ValueError as exc:
                raise ScoringRejected(str(exc)) from exc
        if compact_mode:
            try:
                prepared = prepare_score(form, submission.code, parse_evidence)
                form, checklist = prepared.form, prepared.checklist
            except ValueError as exc:
                raise ScoringRejected(str(exc)) from exc
        scores, reasons, evidence, rationales, notes = _validate_form(form, len(code_lines(submission.code)))
        if rubric_version == "v1.3" and not compact_mode and not conditions_mode:
            try:
                checklist = build_checklist(form, len(code_lines(submission.code)))
                answers = checklist["answers"]
                for value in (answers["B1"]["repeat_lines"], answers["B2"]["expression_lines"], *[item["lines"] for item in answers["B3"]["items"].values()]):
                    parse_evidence(value, len(code_lines(submission.code)))
            except ValueError as exc:
                raise ScoringRejected(str(exc)) from exc
        config, weights = ScoringRepository(session).rubric(rubric_version)
        if (
            config is None
            or config.levelCount != 4
            or set(weights) != set(CRITERIA)
        ):
            raise ScoringRejected(
                f"Chưa có đầy đủ barem {rubric_version}; cần chạy seed load."
            )
        total = weighted_total(scores, weights, config.levelCount)
        now = datetime.now(UTC)

        if current is not None and current[0].submittedAt is None:
            record, quality = current
            ScoringRepository(session).clear_scores(quality.id)
        else:
            quality = QualityScore(
                id=format_identifier(
                    "QSC",
                    ScoringRepository(session).next_identifier(quality_score_id_seq),
                    now,
                ),
                submissionId=submission_id,
                scorerType=ScorerType.HUMAN,
                scorerId=rater_id,
                rubricConfigId=rubric_version,
                comparable=False,
                scoredAt=now,
            )
            session.add(quality)
            session.flush()
            phase, measurement = ROLE_PHASE[eval_set.role]
            record = CalibrationRecord(
                id=format_identifier(
                    "CAL",
                    ScoringRepository(session).next_identifier(calibration_record_id_seq),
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
        record.checklist = checklist
        quality.comparable = False
        quality.scoredAt = now
        for name, value in notes.items():
            setattr(record, name, value)

        session.add_all([
            CriterionScore(
                qualityScoreId=quality.id,
                criterionId=criterion,
                rubricConfigId=rubric_version,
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


def submit_set(session: Session, eval_set_id: str, rater_id: str) -> int:
    validate_rater(rater_id)

    with UnitOfWork(session, mode="nested"):
        if is_archived(eval_set_id):
            raise ScoringRejected("Tập đã lưu trữ — chỉ đọc.")
        _lock(session, eval_set_id, rater_id)
        if ScoringRepository(session).eval_set(eval_set_id) is None:
            raise ScoringRejected("Không tìm thấy tập chấm.")

        members = set(ScoringRepository(session).member_ids(eval_set_id))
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

def saved_form(session: Session, current: tuple[CalibrationRecord, QualityScore] | None) -> dict[str, str]:
    if current is None:
        return {}
    record, quality = current
    result = {
        "freeNotes": record.freeNotes or "",
        "questionsAsked": record.questionsAsked or "",
        "uncoveredNotes": record.uncoveredNotes or "",
        "raterExperience": record.raterExperience or "",
    }
    if record.checklist is not None:
        result["checklist"] = json.dumps(record.checklist, ensure_ascii=False)
        result.update({f"{key}_override_reason": item.get("override_reason", "") for key, item in record.checklist["criteria"].items()})
    for criterion in ScoringRepository(session).criteria(quality.id):
        if criterion.criterionId == "B4":
            continue
        name = criterion.criterionId
        result[f"{name}_level"] = (
            str(criterion.score)
            if criterion.score is not None
            else criterion.naReason.value
        )
        result[f"{name}_rationale"] = criterion.rationale or ""
        lines = ScoringRepository(session).evidence_lines(quality.id, name)
        result[f"{name}_evidence"] = ",".join(str(line) for line in lines)
    return result



def set_summaries(session: Session, rater_id: str) -> list[SetSummary]:
    repository = ScoringRepository(session)
    rows = []
    for eval_set in repository.sets():
        count = repository.member_count(eval_set.id)
        own = effective_records(session, eval_set.id, rater_id)
        submitted = (count > 0 and len(own) == count
                     and all(record.submittedAt is not None for record, _ in own.values()))
        rows.append(SetSummary(eval_set, count, len(own), submitted, is_archived(eval_set.id)))
    return rows


def submission_summaries(session: Session, eval_set_id: str, rater_id: str, round_number=None) -> list[SubmissionSummary]:
    identifiers = ordered_submission_ids(session, eval_set_id, rater_id, round_number)
    rounds = member_rounds(session, eval_set_id)
    own = effective_records(session, eval_set_id, rater_id)
    submissions = {item.id: item for item in ScoringRepository(session).submissions(identifiers)}
    rows = []
    for number, identifier in enumerate(identifiers, 1):
        current = own.get(identifier)
        rows.append(SubmissionSummary(number, submissions[identifier], current is not None,
                                      current is not None and current[0].submittedAt is not None, rounds.get(identifier)))
    return rows


def commit_score(session: Session, eval_set_id: str, submission_id: str, rater_id: str, form: Mapping[str, object]) -> CalibrationRecord:
    with UnitOfWork(session, mode="request"):
        return save_score(session, eval_set_id, submission_id, rater_id, form)


def commit_submission(session: Session, eval_set_id: str, rater_id: str) -> int:
    with UnitOfWork(session, mode="request"):
        return submit_set(session, eval_set_id, rater_id)


def indentation_hints(code: str, language: object) -> IndentationHints:
    """Advisory view data only; never used when validating or saving scores."""
    grouped = {}
    for finding in analyze_indentation(code, language):
        grouped.setdefault(finding.line, []).append(finding.message)
    return IndentationHints({line: "; ".join(messages) for line, messages in grouped.items()})


def scoring_navigation(session: Session, eval_set_id: str, submission_id: str, rater_id: str, round_number=None) -> ScoringNavigation:
    if round_number is None:
        round_number = member_rounds(session, eval_set_id).get(submission_id)
    identifiers = ordered_submission_ids(session, eval_set_id, rater_id, round_number)
    if submission_id not in identifiers:
        raise ScoringNotFound(submission_id)
    index = identifiers.index(submission_id)
    own = effective_records(session, eval_set_id, rater_id)
    following = identifiers[index + 1:] + identifiers[:index + 1]
    return ScoringNavigation(
        index + 1, len(identifiers), sum(identifier in own for identifier in identifiers),
        identifiers[index - 1] if index else None,
        identifiers[index + 1] if index + 1 < len(identifiers) else None,
        next((identifier for identifier in following if identifier not in own), None),
    )


def rubric_context(current: tuple[CalibrationRecord, QualityScore] | None) -> RubricContext:
    """Existing records keep their config; only first scores use current JSON."""
    version = RUBRIC["rubricConfigId"]
    return RubricContext(version, current[1].rubricConfigId if current else version)


def rubric_for_record(current):
    return rubric_view(rubric_context(current).record_config_id)


def reference_rubric(version):
    try:
        result = rubric_view(version)
        if version in ("v1.3", "v1.4"):
            result["structured"] = load_rubric(version)
        return result
    except ValueError as error:
        raise ScoringNotFound(version) from error
