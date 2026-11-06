"""Sampling orchestration; a shortfall always produces a manifest, never sets."""

import json
import os
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from app.common.uow import UnitOfWork
from app.labeling import mixed_repository as repository
from app.labeling.mixed_sampling import (
    QUOTAS,
    REDISTRIBUTED_QUOTAS,
    STATUSES,
    build_population,
    draw_subsets,
    match_openr1,
    old_members,
    redistribution_policy,
    validate_sets,
)
from app.warehouse.inputs import validate_git_sha


@dataclass(frozen=True)
class MixedSampleOptions:
    seed: int
    git_sha: str
    manifests_dir: Path
    rating_max: int = 1600
    dry_run: bool = False
    redistribute_same_verdict: bool = False


def distribution(members):
    counts = Counter(
        (m.source, m.language, m.status_group, m.code_size_tercile) for m in members
    )
    return [
        {
            "source": key[0],
            "language": key[1],
            "statusGroup": key[2],
            "codeSizeTercile": key[3],
            "count": count,
        }
        for key, count in sorted(counts.items())
    ]


def uncovered(members):
    covered = {(m.source, *m.cell3) for m in members}
    return [
        "|".join(map(str, cell))
        for cell in [
            (source, lang, status, tercile)
            for source in ("CODENET", "CODEFORCES")
            for lang in ("C_CPP", "JAVA", "PYTHON")
            for status in STATUSES
            for tercile in (1, 2, 3)
        ]
        if cell not in covered
    ]


def save(path, value):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, path)


def run_mixed_sample(session, options):
    validate_git_sha(options.git_sha)
    if options.rating_max < 0:
        raise ValueError("rating_max must be non-negative")
    options.manifests_dir.mkdir(parents=True, exist_ok=True)
    path = (
        options.manifests_dir
        / f"gold_mixed_{datetime.now(UTC).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    )
    report = {
        "sampler": "mixed-v2",
        "randomSeed": options.seed,
        "scriptGitSha": options.git_sha,
        "rating_max": options.rating_max,
        "dry_run": options.dry_run,
        "status": "planning",
        "manifest_path": str(path),
        "rounding": "AC gets the extra member for odd language quotas (17/16); no reallocation",
        "C_note": "open-r1 has no C submissions in the approved Warehouse; all C members of GOLD-v2 come from CodeNet",
        "sets": {},
    }
    try:
        with UnitOfWork(session, mode="request"):
            candidates, stages, population = build_population(
                repository.openr1_rows(session), options.rating_max
            )
            chosen, original_cells = match_openr1(candidates, options.seed)
            effective_quotas = QUOTAS
            report["original_cells"] = [
                {
                    "language_group": cell[0],
                    "outcome": cell[1],
                    **stages[cell],
                    **original_cells[cell],
                }
                for cell in QUOTAS
            ]
            incoming, outgoing = Counter(), Counter()
            if options.redistribute_same_verdict:
                report["quota_policy"] = redistribution_policy()
                report["rounding"] = (
                    "Original AC/NOT_AC totals (51/49) preserved; only the explicit redistribute_same_verdict plan applied"
                )
                for transfer in report["quota_policy"]["transfers"]:
                    outgoing[transfer["from_cell"]] += transfer["count"]
                    incoming[transfer["to_cell"]] += transfer["count"]
                effective_quotas = REDISTRIBUTED_QUOTAS
                chosen, quotas = match_openr1(
                    candidates, options.seed, effective_quotas
                )
            else:
                quotas = original_cells
                report["quota_policy"] = {"reason": "original_quotas", "transfers": []}
            report["population"] = population
            report["cells"] = [
                {
                    "language_group": cell[0],
                    "outcome": cell[1],
                    **stages[cell],
                    **quotas[cell],
                    "original_target": QUOTAS[cell],
                    "original_shortfall": original_cells[cell]["shortfall"],
                    "redistributed_in": incoming["|".join(cell)],
                    "redistributed_out": outgoing["|".join(cell)],
                }
                for cell in QUOTAS
            ]
            report["sparse_cells"] = [
                "|".join(cell) for cell in QUOTAS if quotas[cell]["shortfall"]
            ]
            report["openr1_provisional_members"] = [asdict(m) for m in chosen]
            baseline = repository.codenet_remaining(session)
            report["codenet_remaining_count"] = len(baseline)
            if len(baseline) != 100:
                report["status"] = "blocked_baseline"
                report["error"] = (
                    "GOLD-v1 minus CAL-0/A/B-v1 must contain exactly 100 CodeNet members"
                )
            elif report["sparse_cells"]:
                report["status"] = "blocked_shortfall"
                report["error"] = (
                    "A language x AC/NOT_AC quota is short; no GOLD-v2/CAL sets were written"
                )
            else:
                codenet = old_members(baseline)
                sets, rounds, remaining = draw_subsets(codenet + chosen, options.seed)
                validate_sets(sets, rounds, remaining, effective_quotas)
                manifests = {}
                for name, members in sets.items():
                    manifests[name] = {
                        "sampler": "mixed-v2",
                        "randomSeed": options.seed,
                        "scriptGitSha": options.git_sha,
                        "rating_max": options.rating_max,
                        "distribution": distribution(members),
                        "uncovered_cells": uncovered(members),
                        "members": [asdict(m) for m in members],
                        "size": len(members),
                        "C_note": report["C_note"],
                        "quota_policy": report["quota_policy"],
                        "sampling_cells": report["cells"],
                        "round_assignment": {
                            "seed": options.seed,
                            "strata": ["source", "language", "AC/NOT_AC"],
                            "odd_remainders": "alternate rounds using a separate seeded RNG",
                            "fixed_for_all_raters": True,
                        }
                        if name in ("CAL-C-v1", "CAL-D-v1")
                        else None,
                    }
                    if name == "CAL-0-v2":
                        manifests[name]["practiceRound"] = rounds
                    if name in {"CAL-C-v1", "CAL-D-v1"}:
                        manifests[name]["measurementNumber"] = (
                            3 if name == "CAL-C-v1" else 4
                        )
                report["sets"] = manifests
                report["remaining"] = {
                    "size": len(remaining),
                    "distribution": distribution(remaining),
                    "members": [m.submission_id for m in remaining],
                }
                report["gold_C_by_source"] = dict(
                    Counter(m.source for m in sets["GOLD-v2"] if m.language == "C")
                )
                if options.dry_run:
                    report["status"] = "dry_run"
                    report["round_column_manifest_mismatches"] = None
                else:
                    for name in manifests:
                        manifests[name]["sampling_cells"] = report["cells"]
                        manifests[name]["population"] = population
                    report["round_column_manifest_mismatches"] = (
                        repository.write_new_sets(
                            session,
                            sets,
                            manifests,
                            options.seed,
                            options.git_sha,
                            set(),
                        )
                    )
                    report["status"] = "written"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        save(path, report)
    return report
