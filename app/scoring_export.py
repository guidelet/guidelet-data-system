import csv
import io

from sqlalchemy import select

from app.models.eval import EvalSetMember
from app.models.label import CriterionScore, EvidenceLine
from app.models.warehouse import Submission
from app.scoring_service import (
    LOCAL_TIMEZONE,
    effective_records,
    own_records,
    validate_rater,
)

CSV_COLUMNS = (
    "recordId",
    "sourceSubmissionId",
    "problemId",
    "language",
    "evalSet",
    "phase",
    "measurementNumber",
    "raterId",
    "raterExperience",
    "rubricVersion",
    "B1_level",
    "B1_naReason",
    "B2_level",
    "B3_level",
    "B4_naReason",
    "B1_evidence",
    "B2_evidence",
    "B3_evidence",
    "rationale",
    "freeNotes",
    "questionsAsked",
    "uncoveredNotes",
    "correctionOf",
    "scoredAt",
)


class ExportForbidden(ValueError):
    """The other rater's CSV is not yet available."""


def set_is_submitted(session, eval_set_id, rater_id):
    identifiers = set(session.scalars(
        select(EvalSetMember.submissionId).where(
            EvalSetMember.evalSetId == eval_set_id
        )
    ).all())
    current = effective_records(session, eval_set_id, rater_id)
    return bool(identifiers) and identifiers <= set(current) and all(
        current[identifier][0].submittedAt is not None
        for identifier in identifiers
    )


def compact_evidence(lines):
    values = sorted(set(lines))
    if not values:
        return ""
    parts = []
    first = previous = values[0]
    for value in values[1:]:
        if value == previous + 1:
            previous = value
        else:
            parts.append(
                str(first) if first == previous else f"{first}..{previous}"
            )
            first = previous = value
    parts.append(
        str(first) if first == previous else f"{first}..{previous}"
    )
    return ",".join(parts)


def export_scores_csv(session, eval_set_id, rater_id, viewer_id):
    validate_rater(rater_id)
    validate_rater(viewer_id)
    if rater_id != viewer_id and not all(
        set_is_submitted(session, eval_set_id, name)
        for name in ("hau", "khoi")
    ):
        raise ExportForbidden(
            "Chỉ xuất CSV của người kia khi cả hai đã nộp tập."
        )

    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS)
    writer.writeheader()

    for record, quality in own_records(session, eval_set_id, rater_id):
        submission = session.get(Submission, quality.submissionId)
        member = session.get(
            EvalSetMember, (eval_set_id, quality.submissionId)
        )
        criteria = {
            criterion.criterionId: criterion
            for criterion in session.scalars(
                select(CriterionScore).where(
                    CriterionScore.qualityScoreId == quality.id
                )
            )
        }
        evidence = {name: [] for name in ("B1", "B2", "B3")}
        for criterion, line in session.execute(
            select(EvidenceLine.criterionId, EvidenceLine.lineNumber)
            .where(EvidenceLine.qualityScoreId == quality.id)
        ):
            if criterion in evidence:
                evidence[criterion].append(line)

        row = {
            "recordId": record.id,
            "sourceSubmissionId": submission.sourceSubmissionId,
            "problemId": submission.problemId,
            "language": member.langGroup,
            "evalSet": record.evalSetId,
            "phase": record.phase,
            "measurementNumber": record.measurementNumber,
            "raterId": quality.scorerId,
            "raterExperience": record.raterExperience,
            "rubricVersion": quality.rubricConfigId,
            "B1_level": criteria["B1"].score,
            "B1_naReason": (
                criteria["B1"].naReason.value
                if criteria["B1"].naReason is not None
                else ""
            ),
            "B2_level": criteria["B2"].score,
            "B3_level": criteria["B3"].score,
            "B4_naReason": criteria["B4"].naReason.value,
            "rationale": "; ".join(
                f"{name}: " + " ".join(criteria[name].rationale.splitlines())
                for name in ("B1", "B2", "B3")
                if criteria[name].rationale
            ),
            "freeNotes": record.freeNotes,
            "questionsAsked": record.questionsAsked,
            "uncoveredNotes": record.uncoveredNotes,
            "correctionOf": record.correctionOfId,
            "scoredAt": quality.scoredAt.astimezone(
                LOCAL_TIMEZONE
            ).strftime("%Y-%m-%d %H:%M +07"),
        }
        row.update({
            f"{name}_evidence": compact_evidence(lines)
            for name, lines in evidence.items()
        })
        writer.writerow(row)

    return output.getvalue().encode("utf-8-sig")