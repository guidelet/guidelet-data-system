"""Sample the GOLD evaluation set and its disjoint CAL-* subsets (session G-S6).

Rules come from Decision-log D1 section 4, D1.4, Chon-de-nhanh-2 section 4.1
and Dac-ta-migration-dot-1 section 3.3:

* Population: CodeNet submissions of the selected problems, languages
  C/CPP/JAVA/PYTHON, verdict in one of the four status groups (IE and other
  verdicts are excluded).
* GOLD: fixed per-cell targets (language group x status group). A cell with
  fewer candidates than its target keeps every candidate and is marked
  ``sparseCell``; no oversampling and no reallocation.
* CAL-0: 20 members, proportional to GOLD composition by language x status.
* CAL-A, CAL-B: 40 members each, purposive coverage of language x status x
  code-size tercile; cells that cannot be covered are listed in the manifest.
* Member attributes are snapshots computed once from the Warehouse state.

All randomness flows from one ``random.Random(seed)`` over candidates sorted
by submission id, so the same seed on the same Warehouse yields the same sets.
"""

from __future__ import annotations

import json
import math
import os
import random
from collections import Counter, defaultdict
from dataclasses import dataclass

import click
from flask.cli import with_appcontext
from sqlalchemy import func, select

from app.extensions import db
from app.models.eval import EvalSet, EvalSetMember
from app.models.types import EvalSetRole, Language, SourcePlatform, Verdict
from app.models.warehouse import Submission
from app.warehouse_inputs import WarehouseInputError, validate_git_sha

LANG_GROUPS = ("C_CPP", "JAVA", "PYTHON")
STATUS_GROUPS = ("AC", "ERR", "TLE_MLE", "CE")
TERCILES = (1, 2, 3)

LANG_GROUP_OF = {
    Language.C: "C_CPP",
    Language.CPP: "C_CPP",
    Language.JAVA: "JAVA",
    Language.PYTHON: "PYTHON",
}
STATUS_GROUP_OF = {
    Verdict.AC: "AC",
    Verdict.WA: "ERR",
    Verdict.RTE: "ERR",
    Verdict.OLE: "ERR",
    Verdict.TLE: "TLE_MLE",
    Verdict.MLE: "TLE_MLE",
    Verdict.CE: "CE",
}

# Chon-de-nhanh-2 section 4.1 (CHỐT 10/10/2026). Python x CE has no source rows.
GOLD_TARGETS = {
    ("C_CPP", "AC"): 17, ("C_CPP", "ERR"): 17, ("C_CPP", "TLE_MLE"): 17, ("C_CPP", "CE"): 16,
    ("JAVA", "AC"): 17, ("JAVA", "ERR"): 17, ("JAVA", "TLE_MLE"): 17, ("JAVA", "CE"): 16,
    ("PYTHON", "AC"): 22, ("PYTHON", "ERR"): 22, ("PYTHON", "TLE_MLE"): 22, ("PYTHON", "CE"): 0,
}
CAL0_SIZE = 20
CAL_PURPOSIVE_SIZE = 40
N_MIN = 10


class SamplingError(ValueError):
    """The sample cannot be produced or written without breaking a rule."""


@dataclass(frozen=True)
class Candidate:
    submission_id: str
    problem_id: str
    lang_group: str
    status_group: str
    code_size_tercile: int
    error_position: str

    @property
    def cell(self) -> tuple[str, str]:
        return (self.lang_group, self.status_group)

    @property
    def cell3(self) -> tuple[str, str, int]:
        return (self.lang_group, self.status_group, self.code_size_tercile)


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------


def tercile_thresholds(values: list[int]) -> tuple[int, int]:
    """Nearest-rank 1/3 and 2/3 quantiles of a non-empty list."""
    ordered = sorted(values)
    n = len(ordered)
    first = ordered[max(math.ceil(n / 3) - 1, 0)]
    second = ordered[max(math.ceil(2 * n / 3) - 1, 0)]
    return first, second


def tercile_of(value: int, thresholds: tuple[int, int]) -> int:
    if value <= thresholds[0]:
        return 1
    if value <= thresholds[1]:
        return 2
    return 3


def error_position(attempt: int, chain_length: int) -> str:
    """Tercile of the attempt inside its (learner, problem) chain.

    Chains of one or two attempts are UNSTABLE (D1 section 4 rule 5).
    """
    if chain_length <= 2:
        return "UNSTABLE"
    if attempt <= math.ceil(chain_length / 3):
        return "T1"
    if attempt <= math.ceil(2 * chain_length / 3):
        return "T2"
    return "T3"


def largest_remainder(total: int, weights: dict, order: list) -> dict:
    """Integer allocation proportional to weights; ties broken by ``order``."""
    weight_sum = sum(weights.values())
    if weight_sum == 0:
        return dict.fromkeys(order, 0)
    exact = {key: total * weights.get(key, 0) / weight_sum for key in order}
    floors = {key: math.floor(value) for key, value in exact.items()}
    remaining = total - sum(floors.values())
    ranked = sorted(order, key=lambda key: (-(exact[key] - floors[key]), order.index(key)))
    for key in ranked[:remaining]:
        floors[key] += 1
    return floors


def sample_gold(candidates: list[Candidate], rng: random.Random, targets: dict):
    by_cell = defaultdict(list)
    for candidate in candidates:
        by_cell[candidate.cell].append(candidate)

    members, cells = [], {}
    sparse_cells = set()
    for cell in sorted(targets):
        pool = by_cell.get(cell, [])
        target = targets[cell]
        if len(pool) <= target:
            chosen = list(pool)
            if len(pool) < target:
                sparse_cells.add(cell)
        else:
            chosen = rng.sample(pool, target)
        chosen.sort(key=lambda item: item.submission_id)
        members.extend(chosen)
        cells["|".join(cell)] = {
            "target": target,
            "available": len(pool),
            "actual": len(chosen),
            "sparse": cell in sparse_cells,
            "below_n_min": len(chosen) < N_MIN and target > 0,
        }
    return members, sparse_cells, cells


def sample_stratified(pool: list[Candidate], size: int, rng: random.Random):
    by_cell = defaultdict(list)
    for candidate in pool:
        by_cell[candidate.cell].append(candidate)
    order = [(lang, status) for lang in LANG_GROUPS for status in STATUS_GROUPS]
    quotas = largest_remainder(
        size, {cell: len(items) for cell, items in by_cell.items()}, order
    )
    chosen = []
    for cell in order:
        items = by_cell.get(cell, [])
        take = min(quotas[cell], len(items))
        chosen.extend(rng.sample(items, take) if take else [])
    return sorted(chosen, key=lambda item: item.submission_id)


def sample_purposive(pool: list[Candidate], size: int, rng: random.Random):
    """Cover each language x status x tercile cell once, then fill round-robin."""
    by_cell3 = defaultdict(list)
    for candidate in pool:
        by_cell3[candidate.cell3].append(candidate)
    cell3_order = [
        (lang, status, tercile)
        for lang in LANG_GROUPS
        for status in STATUS_GROUPS
        for tercile in TERCILES
    ]
    chosen, chosen_ids = [], set()
    uncovered = []
    for cell in cell3_order:
        items = by_cell3.get(cell, [])
        if not items:
            uncovered.append("|".join(map(str, cell)))
            continue
        if len(chosen) < size:
            pick = rng.choice(items)
            chosen.append(pick)
            chosen_ids.add(pick.submission_id)

    cell_order = [(lang, status) for lang in LANG_GROUPS for status in STATUS_GROUPS]
    remaining = defaultdict(list)
    for candidate in pool:
        if candidate.submission_id not in chosen_ids:
            remaining[candidate.cell].append(candidate)
    for cell in cell_order:
        rng.shuffle(remaining[cell])
    while len(chosen) < size and any(remaining[cell] for cell in cell_order):
        for cell in cell_order:
            if len(chosen) >= size:
                break
            if remaining[cell]:
                pick = remaining[cell].pop()
                chosen.append(pick)
                chosen_ids.add(pick.submission_id)
    return sorted(chosen, key=lambda item: item.submission_id), uncovered


def distribution(members: list[Candidate]) -> dict:
    return {
        "langGroup": dict(sorted(Counter(m.lang_group for m in members).items())),
        "statusGroup": dict(sorted(Counter(m.status_group for m in members).items())),
        "codeSizeTercile": {
            str(k): v for k, v in sorted(Counter(m.code_size_tercile for m in members).items())
        },
        "errorPosition": dict(sorted(Counter(m.error_position for m in members).items())),
    }


def check_relations(gold: list[Candidate], subsets: dict[str, list[Candidate]]):
    gold_ids = {m.submission_id for m in gold}
    if len(gold_ids) != len(gold):
        raise SamplingError("GOLD contains a duplicate submission")
    seen = {}
    for name, members in subsets.items():
        ids = {m.submission_id for m in members}
        if len(ids) != len(members):
            raise SamplingError(f"{name} contains a duplicate submission")
        outside = ids - gold_ids
        if outside:
            raise SamplingError(f"{name} is not a subset of GOLD: {sorted(outside)[:5]}")
        for other, other_ids in seen.items():
            overlap = ids & other_ids
            if overlap:
                raise SamplingError(
                    f"{name} and {other} overlap: {sorted(overlap)[:5]}"
                )
        seen[name] = ids


@dataclass(frozen=True)
class SampleResult:
    gold: list
    cal0: list
    cala: list
    calb: list
    gold_cells: dict
    sparse_cells: list
    uncovered: dict


def draw_sets(candidates: list[Candidate], seed: int) -> SampleResult:
    candidates = sorted(candidates, key=lambda item: item.submission_id)
    rng = random.Random(seed)
    gold, sparse_cells, gold_cells = sample_gold(candidates, rng, GOLD_TARGETS)
    cal0 = sample_stratified(gold, CAL0_SIZE, rng)
    used = {m.submission_id for m in cal0}
    cala, uncovered_a = sample_purposive(
        [m for m in gold if m.submission_id not in used], CAL_PURPOSIVE_SIZE, rng
    )
    used |= {m.submission_id for m in cala}
    calb, uncovered_b = sample_purposive(
        [m for m in gold if m.submission_id not in used], CAL_PURPOSIVE_SIZE, rng
    )
    result = SampleResult(
        gold=gold,
        cal0=cal0,
        cala=cala,
        calb=calb,
        gold_cells=gold_cells,
        sparse_cells=sorted("|".join(cell) for cell in sparse_cells),
        uncovered={"CALA": uncovered_a, "CALB": uncovered_b},
    )
    check_relations(gold, {"CAL0": cal0, "CALA": cala, "CALB": calb})
    return result


# --------------------------------------------------------------------------
# Warehouse access
# --------------------------------------------------------------------------


def load_candidates(session, problem_ids: list[str] | None):
    """Build candidates and the context needed to recompute them."""
    chain = (
        select(
            Submission.learnerId,
            Submission.problemId,
            func.max(Submission.attemptNumber).label("chain_length"),
        )
        .where(Submission.source == SourcePlatform.CODENET)
        .group_by(Submission.learnerId, Submission.problemId)
        .subquery()
    )
    query = (
        select(
            Submission.id,
            Submission.problemId,
            Submission.originalLanguage,
            Submission.sourceStatusNorm,
            Submission.codeSizeBytes,
            Submission.attemptNumber,
            chain.c.chain_length,
        )
        .join(
            chain,
            (chain.c.learnerId == Submission.learnerId)
            & (chain.c.problemId == Submission.problemId),
        )
        .where(Submission.source == SourcePlatform.CODENET)
    )
    if problem_ids is not None:
        query = query.where(Submission.problemId.in_(problem_ids))

    rows = session.execute(query).all()
    excluded = Counter()
    eligible = []
    for row in rows:
        lang = LANG_GROUP_OF.get(row.originalLanguage)
        status = STATUS_GROUP_OF.get(row.sourceStatusNorm)
        if lang is None:
            excluded["language"] += 1
        elif status is None:
            excluded[f"status:{row.sourceStatusNorm.value if row.sourceStatusNorm else None}"] += 1
        elif row.codeSizeBytes is None:
            excluded["code_size_null"] += 1
        elif row.attemptNumber is None or row.chain_length is None:
            excluded["attempt_null"] += 1
        else:
            eligible.append((row, lang, status))

    sizes = defaultdict(list)
    for row, lang, _ in eligible:
        sizes[(row.problemId, lang)].append(row.codeSizeBytes)
    thresholds = {key: tercile_thresholds(values) for key, values in sizes.items()}

    candidates = [
        Candidate(
            submission_id=row.id,
            problem_id=row.problemId,
            lang_group=lang,
            status_group=status,
            code_size_tercile=tercile_of(row.codeSizeBytes, thresholds[(row.problemId, lang)]),
            error_position=error_position(row.attemptNumber, row.chain_length),
        )
        for row, lang, status in eligible
    ]
    rows_per_problem = Counter(row.problemId for row in rows)
    context = {
        "warehouse_rows": len(rows),
        "eligible_rows": len(candidates),
        "excluded": dict(sorted(excluded.items())),
        "warehouse_rows_per_problem": dict(sorted(rows_per_problem.items())),
        "tercile_thresholds": {
            f"{problem}|{lang}": list(values)
            for (problem, lang), values in sorted(thresholds.items())
        },
    }
    return candidates, context


SET_IDS = {
    "GOLD": "GOLD-v{v}",
    "CAL0": "CAL-0-v{v}",
    "CALA": "CAL-A-v{v}",
    "CALB": "CAL-B-v{v}",
}


def build_manifest(result, context, seed, git_sha, problem_ids, role):
    base = {
        "rules": {
            "source": "D1 muc 4; D1.4; Chon-de-nhanh-2 muc 4.1; Dac-ta-migration-dot-1 muc 3.3",
            "lang_groups": {"C_CPP": ["C", "CPP"], "JAVA": ["JAVA"], "PYTHON": ["PYTHON"]},
            "status_groups": {
                "AC": ["AC"], "ERR": ["WA", "RTE", "OLE"], "TLE_MLE": ["TLE", "MLE"], "CE": ["CE"]
            },
            "code_size_tercile": "nearest-rank 1/3, 2/3 of codeSizeBytes within (problemId, langGroup)",
            "error_position": "attemptNumber vs max attemptNumber in (learner, problem); chain <= 2 -> UNSTABLE",
            "n_min": N_MIN,
        },
        "randomSeed": seed,
        "scriptGitSha": git_sha,
        "problems": problem_ids,
        "population": context,
    }
    if role == "GOLD":
        base.update({
            "targets_and_actuals": result.gold_cells,
            "sparse_cells": result.sparse_cells,
            "python_ce_note": "Python thong dich, CodeNet khong co verdict CE cho Python",
            "size": len(result.gold),
        })
    else:
        members = {"CAL0": result.cal0, "CALA": result.cala, "CALB": result.calb}[role]
        base.update({"size": len(members)})
        if role in result.uncovered:
            base["uncovered_cells"] = result.uncovered[role]
    members = {
        "GOLD": result.gold, "CAL0": result.cal0, "CALA": result.cala, "CALB": result.calb
    }[role]
    base["distribution"] = distribution(members)
    return base


def write_sets(session, result, context, seed, git_sha, problem_ids, version):
    ids = {role: template.format(v=version) for role, template in SET_IDS.items()}
    existing = session.scalars(select(EvalSet.id).where(EvalSet.id.in_(ids.values()))).all()
    if existing:
        raise SamplingError(
            f"EvalSet already exists: {sorted(existing)}. Sets are immutable; use a new --version"
        )
    gold_set = {m.submission_id for m in result.gold}
    for role, members in (("CAL0", result.cal0), ("CALA", result.cala), ("CALB", result.calb)):
        if not {m.submission_id for m in members} <= gold_set:
            raise SamplingError(f"{role} is not a subset of GOLD")

    sparse = set(result.sparse_cells)
    for role in ("GOLD", "CAL0", "CALA", "CALB"):
        members = {
            "GOLD": result.gold, "CAL0": result.cal0, "CALA": result.cala, "CALB": result.calb
        }[role]
        session.add(
            EvalSet(
                id=ids[role],
                role=EvalSetRole[role],
                parentSetId=None if role == "GOLD" else ids["GOLD"],
                randomSeed=seed,
                scriptGitSha=git_sha,
                manifest=build_manifest(result, context, seed, git_sha, problem_ids, role),
            )
        )
        session.flush()
        session.add_all(
            EvalSetMember(
                evalSetId=ids[role],
                submissionId=m.submission_id,
                langGroup=m.lang_group,
                statusGroup=m.status_group,
                codeSizeTercile=m.code_size_tercile,
                errorPosition=m.error_position,
                sparseCell="|".join(m.cell) in sparse,
            )
            for m in members
        )
        session.flush()
    return ids


def report_lines(result, context) -> list[str]:
    lines = [
        f"POPULATION: warehouse={context['warehouse_rows']} eligible={context['eligible_rows']} "
        f"excluded={json.dumps(context['excluded'])}",
        "GOLD CELLS: cell | target | available | actual | sparse",
    ]
    for cell, info in result.gold_cells.items():
        lines.append(
            f"  {cell} | {info['target']} | {info['available']} | {info['actual']} | {info['sparse']}"
        )
    for name, members in (
        ("GOLD", result.gold), ("CAL0", result.cal0), ("CALA", result.cala), ("CALB", result.calb)
    ):
        lines.append(f"{name} size={len(members)} {json.dumps(distribution(members))}")
    for name, cells in result.uncovered.items():
        lines.append(f"{name} uncovered lang|status|tercile ({len(cells)}): {', '.join(cells)}")
    return lines


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


@click.group("evalset")
def evalset_cli():
    """Evaluation sets (GOLD, CAL-*)."""


@evalset_cli.command("sample-gold")
@click.option("--seed", type=int, required=True, help="Fixed random seed, stored on every set.")
@click.option("--version", "version", type=click.IntRange(min=1), default=1, show_default=True)
@click.option(
    "--problem",
    "problems",
    multiple=True,
    help="Restrict to these problem ids (codenet-pXXXXX). Default: every CodeNet problem.",
)
@click.option("--dry-run", is_flag=True, help="Print the report without writing.")
@with_appcontext
def sample_gold_command(seed, version, problems, dry_run):
    try:
        git_sha = validate_git_sha(os.environ.get("INGEST_GIT_SHA"))
    except WarehouseInputError as error:
        raise click.ClickException(str(error)) from error

    session = db.session
    problem_ids = sorted(problems) if problems else None
    candidates, context = load_candidates(session, problem_ids)
    if not candidates:
        raise click.ClickException("No eligible submission in the Warehouse")
    listed = problem_ids or sorted(context["warehouse_rows_per_problem"])

    try:
        result = draw_sets(candidates, seed)
    except SamplingError as error:
        raise click.ClickException(str(error)) from error

    for line in report_lines(result, context):
        click.echo(line)

    if dry_run:
        click.echo("EVALSET DRY-RUN PASS: nothing written")
        return
    try:
        ids = write_sets(session, result, context, seed, git_sha, listed, version)
        session.commit()
    except SamplingError as error:
        session.rollback()
        raise click.ClickException(str(error)) from error
    click.echo(f"EVALSET WRITE PASS: {json.dumps(ids)}")


__all__ = [
    "Candidate",
    "SampleResult",
    "SamplingError",
    "draw_sets",
    "evalset_cli",
    "load_candidates",
    "write_sets",
]
