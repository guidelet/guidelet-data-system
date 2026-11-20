
from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterable

from sqlalchemy.orm import Session

from app.models.template_agreement import EvalSetScoringConfig
from app.models.types import EvalSetRole
from app.scoring.repository import ScoringRepository
from app.scoring.service import (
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
    "source",
    "B1_suggested",
    "B2_suggested",
    "B3_suggested",
    "override_reason",
    "checklist",
    "round",
    "conditions_B1",
    "conditions_B2",
    "conditions_B3",
)
V15_COLUMNS = tuple(f"condition_lines_{key}" for key in ("B1", "B2", "B3"))


class ExportForbidden(ValueError):
    """The other rater's CSV is not yet available."""


def set_is_submitted(session: Session, eval_set_id: str, rater_id: str) -> bool:
    identifiers = set(ScoringRepository(session).member_ids(eval_set_id))
    current = effective_records(session, eval_set_id, rater_id)
    return bool(identifiers) and identifiers <= set(current) and all(
        current[identifier][0].submittedAt is not None
        for identifier in identifiers
    )


def compact_evidence(lines: Iterable[int]) -> str:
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


def export_scores_csv(session: Session, eval_set_id: str, rater_id: str, viewer_id: str) -> bytes:
    validate_rater(rater_id)
    validate_rater(viewer_id)
    eval_set = ScoringRepository(session).eval_set(eval_set_id)
    if eval_set is not None and eval_set.role == EvalSetRole.CALIBRATION:
        raise ExportForbidden("Bộ hiệu chỉnh không xuất vào CSV đo đồng thuận.")
    if rater_id != viewer_id and not all(
        set_is_submitted(session, eval_set_id, name)
        for name in ("hau", "khoi")
    ):
        raise ExportForbidden(
            "Chỉ xuất CSV của người kia khi cả hai đã nộp tập."
        )

    output = io.StringIO(newline="")
    records = list(own_records(session, eval_set_id, rater_id))
    config = session.get(EvalSetScoringConfig, eval_set_id)
    has_v15 = (config is not None and config.rubric_id == "v1.5") or any(
        (record.checklist or {}).get("schema_version") == 5 for record, _ in records
    )
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS + (V15_COLUMNS if has_v15 else ()))
    writer.writeheader()
    for record, quality in records:
        submission = ScoringRepository(session).submission(quality.submissionId)
        member = ScoringRepository(session).member(eval_set_id, quality.submissionId)
        criteria = {
            criterion.criterionId: criterion
            for criterion in ScoringRepository(session).criteria(quality.id)
        }
        evidence = {name: [] for name in ("B1", "B2", "B3")}
        for criterion, line in ScoringRepository(session).evidence(quality.id):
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
        checklist = record.checklist
        round_number = member.round if eval_set.role in (EvalSetRole.CALC, EvalSetRole.CALD) else eval_set.manifest.get("practiceRound", {}).get(submission.id) if eval_set.role == EvalSetRole.CAL0 else None
        row.update({"source": submission.source.value, "round": round_number or "",
                    "checklist": json.dumps(checklist, ensure_ascii=False, sort_keys=True) if checklist else "",
                    "override_reason": json.dumps({key: val["override_reason"] for key, val in checklist["criteria"].items() if "override_reason" in val}, ensure_ascii=False) if checklist else ""})
        row.update({f"{key}_suggested": checklist["criteria"][key].get("suggested", "") if checklist else "" for key in ("B1", "B2", "B3")})
        row.update({f"conditions_{key}": json.dumps(checklist["criteria"][key]["conditions"], ensure_ascii=False) if checklist and checklist.get("schema_version") in (3, 4) else "" for key in ("B1", "B2", "B3")})
        if checklist and checklist.get("schema_version") == 5:
            for key in ("B1", "B2", "B3"):
                selected = checklist["criteria"][key]["selected"]
                row[f"conditions_{key}"] = json.dumps(list(selected), ensure_ascii=False)
                row[f"condition_lines_{key}"] = json.dumps(selected, ensure_ascii=False)
        writer.writerow(row)

    return output.getvalue().encode("utf-8-sig")
