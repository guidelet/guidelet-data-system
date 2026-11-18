"""Queries and insert-only persistence for the v2 mixed-source sampler."""

from dataclasses import dataclass
from typing import NamedTuple

from sqlalchemy import select

from app.models.eval import EvalSet, EvalSetMember
from app.models.types import EvalSetRole, Language, SourcePlatform
from app.models.warehouse import Problem, Submission
from app.warehouse.doubled_newlines import inspect_doubled_lf


@dataclass(frozen=True)
class LegacyMemberSnapshot:
    submissionId: str
    langGroup: str
    statusGroup: str
    codeSizeTercile: int
    errorPosition: str


class BaselineRow(NamedTuple):
    member: LegacyMemberSnapshot
    source: SourcePlatform
    language: Language
    problem_id: str


def codenet_remaining(session):
    excluded = select(EvalSetMember.submissionId).where(
        EvalSetMember.evalSetId.in_(["CAL-0-v1", "CAL-A-v1", "CAL-B-v1"])
    )
    rows = session.execute(
        select(
            # Explicit legacy columns let review dry-runs read production
            # before the nullable round migration has been deployed.
            EvalSetMember.submissionId,
            EvalSetMember.langGroup,
            EvalSetMember.statusGroup,
            EvalSetMember.codeSizeTercile,
            EvalSetMember.errorPosition,
            Submission.source,
            Submission.originalLanguage,
            Submission.problemId,
            Submission.code,
        )
        .join(Submission, Submission.id == EvalSetMember.submissionId)
        .where(
            EvalSetMember.evalSetId == "GOLD-v1",
            EvalSetMember.submissionId.not_in(excluded),
        )
        .order_by(EvalSetMember.submissionId)
    ).all()
    return [
        BaselineRow(
            LegacyMemberSnapshot(
                row.submissionId,
                row.langGroup,
                row.statusGroup,
                row.codeSizeTercile,
                row.errorPosition,
            ),
            row.source,
            row.originalLanguage,
            row.problemId,
        )
        for row in rows if not inspect_doubled_lf(row.code).selection_excluded
    ]


def members_for_round(session, eval_set_id, round_number):
    """Fixed round membership shared by all raters; UI consumption is PR 4."""
    if round_number not in (1, 2):
        raise ValueError("round must be 1 or 2")
    return list(
        session.scalars(
            select(EvalSetMember)
            .where(
                EvalSetMember.evalSetId == eval_set_id,
                EvalSetMember.round == round_number,
            )
            .order_by(EvalSetMember.submissionId)
        )
    )


def member_round_mismatches(session, eval_set_id):
    manifest = session.scalar(select(EvalSet.manifest).where(EvalSet.id == eval_set_id))
    if manifest is None:
        raise ValueError("Unknown evaluation set")
    expected = {row["submission_id"]: row.get("round") for row in manifest["members"]}
    actual = dict(
        session.execute(
            select(EvalSetMember.submissionId, EvalSetMember.round).where(
                EvalSetMember.evalSetId == eval_set_id
            )
        ).all()
    )
    absent = object()
    return sorted(
        identifier
        for identifier in set(expected) | set(actual)
        if expected.get(identifier, absent) != actual.get(identifier, absent)
    )


def openr1_rows(session):
    rows = session.execute(
        select(
            Submission.id,
            Submission.problemId,
            Submission.originalLanguage,
            Submission.sourceStatusNorm,
            Submission.codeSizeBytes,
            Problem.externalDifficulty,
            Submission.code,
        )
        .join(Problem, Problem.id == Submission.problemId)
        .where(
            Submission.source == SourcePlatform.CODEFORCES,
            Problem.sourcePlatform == SourcePlatform.CODEFORCES,
        )
        .order_by(Submission.id)
    ).all()
    return [row for row in rows if not inspect_doubled_lf(row.code).selection_excluded]


def write_new_sets(session, sets, manifests, seed, git_sha, sparse_cells):
    existing = list(session.scalars(select(EvalSet.id).where(EvalSet.id.in_(sets))))
    if existing:
        raise ValueError(f"Sets are immutable; already exist: {sorted(existing)}")
    roles = {
        "GOLD-v2": EvalSetRole.GOLD,
        "CAL-0-v2": EvalSetRole.CAL0,
        "CAL-C-v1": EvalSetRole.CALC,
        "CAL-D-v1": EvalSetRole.CALD,
    }
    round_checks = {}
    for name, members in sets.items():
        session.add(
            EvalSet(
                id=name,
                role=roles[name],
                parentSetId=None if name == "GOLD-v2" else "GOLD-v2",
                randomSeed=seed,
                scriptGitSha=git_sha,
                manifest=manifests[name],
            )
        )
        session.flush()
        session.add_all(
            EvalSetMember(
                evalSetId=name,
                submissionId=m.submission_id,
                langGroup=m.lang_group,
                statusGroup=m.status_group,
                codeSizeTercile=m.code_size_tercile,
                errorPosition=m.error_position,
                sparseCell=m.binary_cell in sparse_cells,
                round=m.round,
            )
            for m in members
        )
        session.flush()
        mismatches = member_round_mismatches(session, name)
        if mismatches:
            raise ValueError(
                f"Member rounds differ from manifest for {name}: {mismatches}"
            )
        round_checks[name] = len(mismatches)
    return round_checks
