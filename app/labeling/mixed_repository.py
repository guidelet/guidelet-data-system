"""Queries and insert-only persistence for the v2 mixed-source sampler."""

from sqlalchemy import select

from app.models.eval import EvalSet, EvalSetMember
from app.models.types import EvalSetRole, SourcePlatform
from app.models.warehouse import Problem, Submission


def codenet_remaining(session):
    excluded = select(EvalSetMember.submissionId).where(
        EvalSetMember.evalSetId.in_(["CAL-0-v1", "CAL-A-v1", "CAL-B-v1"])
    )
    return session.execute(
        select(
            EvalSetMember,
            Submission.source,
            Submission.originalLanguage,
            Submission.problemId,
        )
        .join(Submission, Submission.id == EvalSetMember.submissionId)
        .where(
            EvalSetMember.evalSetId == "GOLD-v1",
            EvalSetMember.submissionId.not_in(excluded),
        )
        .order_by(EvalSetMember.submissionId)
    ).all()


def openr1_rows(session):
    return session.execute(
        select(
            Submission.id,
            Submission.problemId,
            Submission.originalLanguage,
            Submission.sourceStatusNorm,
            Submission.codeSizeBytes,
            Problem.externalDifficulty,
        )
        .join(Problem, Problem.id == Submission.problemId)
        .where(
            Submission.source == SourcePlatform.CODEFORCES,
            Problem.sourcePlatform == SourcePlatform.CODEFORCES,
        )
        .order_by(Submission.id)
    ).all()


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
            )
            for m in members
        )
        session.flush()
