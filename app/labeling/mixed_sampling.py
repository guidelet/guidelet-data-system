"""Deterministic mixed-source sampling with hard binary-cell quotas."""

import random
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from app.labeling.gold_sampler import (
    LANG_GROUP_OF,
    STATUS_GROUP_OF,
    tercile_of,
    tercile_thresholds,
)
from app.models.types import SourcePlatform, Verdict

QUOTAS = {
    ("C_CPP", "AC"): 17,
    ("C_CPP", "NOT_AC"): 17,
    ("JAVA", "AC"): 17,
    ("JAVA", "NOT_AC"): 16,
    ("PYTHON", "AC"): 17,
    ("PYTHON", "NOT_AC"): 16,
}
REDISTRIBUTED_QUOTAS = {
    ("C_CPP", "AC"): 21,
    ("C_CPP", "NOT_AC"): 14,
    ("JAVA", "AC"): 10,
    ("JAVA", "NOT_AC"): 5,
    ("PYTHON", "AC"): 20,
    ("PYTHON", "NOT_AC"): 30,
}
# Explicit user-approved plan, not an automatic response to future deficits.
REDISTRIBUTION_TRANSFERS = (
    (("JAVA", "AC"), ("C_CPP", "AC"), 4),
    (("JAVA", "AC"), ("PYTHON", "AC"), 3),
    (("C_CPP", "NOT_AC"), ("PYTHON", "NOT_AC"), 3),
    (("JAVA", "NOT_AC"), ("PYTHON", "NOT_AC"), 11),
)
STATUSES = ("AC", "ERR", "TLE_MLE", "CE")


def redistribution_policy():
    """Audit and serialize only the exact approved same-verdict transfers."""
    adjusted = dict(QUOTAS)
    transfers = []
    for donor, recipient, count in REDISTRIBUTION_TRANSFERS:
        if donor[1] != recipient[1] or count <= 0:
            raise ValueError("Redistribution must stay within the same verdict group")
        adjusted[donor] -= count
        adjusted[recipient] += count
        transfers.append(
            {
                "from_cell": "|".join(donor),
                "to_cell": "|".join(recipient),
                "count": count,
                "reason": "redistribute_same_verdict",
            }
        )
    if adjusted != REDISTRIBUTED_QUOTAS or any(
        value < 0 for value in adjusted.values()
    ):
        raise ValueError("Redistribution differs from the approved quotas")
    original_totals = Counter()
    adjusted_totals = Counter()
    for cell, target in QUOTAS.items():
        original_totals[cell[1]] += target
        adjusted_totals[cell[1]] += adjusted[cell]
    if sum(adjusted.values()) != 100 or adjusted_totals != original_totals:
        raise ValueError(
            "Redistribution must preserve 100 members and AC/NOT_AC totals"
        )
    return {
        "reason": "redistribute_same_verdict",
        "approval": "User-approved fixed plan, 2026-11-06; no further redistribution",
        "baseline_manifest_sha256": "f97005bc41403d364e1cc86e2e4fd9bae76ff0077c90db53533986544068676c",
        "approved_original_shortfalls": {
            "C_CPP|NOT_AC": 3,
            "JAVA|AC": 7,
            "JAVA|NOT_AC": 11,
        },
        "transfers": transfers,
        "original_quotas": [
            {"cell": "|".join(cell), "target": target}
            for cell, target in QUOTAS.items()
        ],
        "effective_quotas": [
            {"cell": "|".join(cell), "target": target}
            for cell, target in adjusted.items()
        ],
    }


@dataclass(frozen=True)
class MixedCandidate:
    submission_id: str
    problem_id: str
    source: str
    language: str
    lang_group: str
    status_group: str
    code_size_tercile: int
    error_position: str = "UNSTABLE"
    round: int | None = None

    @property
    def binary_cell(self):
        return self.lang_group, "AC" if self.status_group == "AC" else "NOT_AC"

    @property
    def cell3(self):
        return self.lang_group, self.status_group, self.code_size_tercile


def old_members(rows):
    if len(rows) != 100 or any(row.source != SourcePlatform.CODENET for row in rows):
        raise ValueError(
            f"GOLD-v1 minus CAL-0/A/B-v1 must be exactly 100 CODENET members; actual={len(rows)}"
        )
    return [
        MixedCandidate(
            m.submissionId,
            problem_id,
            "CODENET",
            language.value,
            m.langGroup,
            m.statusGroup,
            m.codeSizeTercile,
            m.errorPosition,
        )
        for m, _, language, problem_id in rows
    ]


def build_population(rows, rating_max):
    stages = (
        "warehouse_rows",
        "after_language",
        "after_skipped",
        "after_supported_verdict",
        "after_rating",
        "after_code_size",
    )
    cells = {cell: dict.fromkeys(stages, 0) for cell in QUOTAS}
    excluded = Counter()
    eligible = []
    c_rows = 0
    for row in rows:
        c_rows += row.originalLanguage.value == "C"
        lang = LANG_GROUP_OF.get(row.originalLanguage)
        outcome = "AC" if row.sourceStatusNorm == Verdict.AC else "NOT_AC"
        cell = (lang, outcome)
        if cell not in cells:
            excluded["language"] += 1
            continue
        info = cells[cell]
        info["warehouse_rows"] += 1
        info["after_language"] += 1
        if row.sourceStatusNorm == Verdict.SKIPPED:
            excluded["SKIPPED"] += 1
            continue
        info["after_skipped"] += 1
        status = STATUS_GROUP_OF.get(row.sourceStatusNorm)
        if status is None:
            excluded["unsupported_verdict:" + str(row.sourceStatusNorm)] += 1
            continue
        info["after_supported_verdict"] += 1
        rating = row.externalDifficulty
        if rating is None or not str(rating).isdigit() or int(rating) > rating_max:
            excluded["rating_missing_invalid_or_above_max"] += 1
            continue
        info["after_rating"] += 1
        if row.codeSizeBytes is None or row.codeSizeBytes < 0:
            excluded["code_size"] += 1
            continue
        info["after_code_size"] += 1
        eligible.append((row, lang, status))
    sizes = defaultdict(list)
    for row, lang, _ in eligible:
        sizes[lang].append(row.codeSizeBytes)
    thresholds = {lang: tercile_thresholds(values) for lang, values in sizes.items()}
    candidates = [
        MixedCandidate(
            row.id,
            row.problemId,
            "CODEFORCES",
            row.originalLanguage.value,
            lang,
            status,
            tercile_of(row.codeSizeBytes, thresholds[lang]),
        )
        for row, lang, status in eligible
    ]
    for cell in cells:
        cells[cell]["after_unique_problem"] = len(
            {m.problem_id for m in candidates if m.binary_cell == cell}
        )
    return (
        candidates,
        cells,
        {
            "warehouse_rows": len(rows),
            "excluded": dict(excluded),
            "excluded_SKIPPED": excluded["SKIPPED"],
            "openr1_C_rows": c_rows,
            "tercile_thresholds": thresholds,
            "interactive_exclusion": "Enforced by the approved open-r1 ingestion; no interactive problems were ingested",
        },
    )


def candidate_preferences(pool, rng):
    buckets = defaultdict(list)
    for member in sorted(pool, key=lambda m: m.submission_id):
        buckets[(member.status_group, member.code_size_tercile)].append(member)
    keys = sorted(buckets)
    rng.shuffle(keys)
    for values in buckets.values():
        rng.shuffle(values)
    result, seen = [], set()
    while any(buckets.values()):
        for key in keys:
            if buckets[key]:
                candidate = buckets[key].pop()
                if candidate.problem_id not in seen:
                    result.append(candidate)
                    seen.add(candidate.problem_id)
    return result


def match_openr1(candidates, seed, quotas=None):
    """Maximum bipartite matching: each quota slot consumes one distinct problem.

    An augmenting path can move an earlier assignment, never move quota between
    cells. This avoids false deficits caused by greedy cross-language overlap.
    """
    quotas = QUOTAS if quotas is None else quotas
    rng = random.Random(seed)
    preferences = {
        cell: candidate_preferences(
            [m for m in candidates if m.binary_cell == cell], rng
        )
        for cell in sorted(quotas)
    }
    order = sorted(
        quotas, key=lambda cell: (len(preferences[cell]) / max(quotas[cell], 1), cell)
    )
    slots = [cell for cell in order for _ in range(quotas[cell])]
    owner, assigned = {}, {}

    def augment(slot, seen):
        for candidate in preferences[slots[slot]]:
            problem = candidate.problem_id
            if problem in seen:
                continue
            seen.add(problem)
            previous = owner.get(problem)
            if previous is None or augment(previous, seen):
                owner[problem] = slot
                assigned[slot] = candidate
                return True
        return False

    for slot in range(len(slots)):
        augment(slot, set())
    chosen = sorted(assigned.values(), key=lambda m: m.submission_id)
    actual = Counter(m.binary_cell for m in chosen)
    assert len({m.problem_id for m in chosen}) == len(chosen)
    return chosen, {
        cell: {
            "target": target,
            "selected_after_global_problem_uniqueness": actual[cell],
            "shortfall": target - actual[cell],
            "sparseCell": actual[cell] < target,
        }
        for cell, target in quotas.items()
    }


def pick_covering(pool, size, rng):
    cells = sorted({m.binary_cell for m in pool})
    rng.shuffle(cells)
    remaining = sorted(pool, key=lambda m: m.submission_id)
    chosen = []
    covered = Counter()
    while len(chosen) < size and remaining:
        progress = False
        for cell in cells:
            items = [m for m in remaining if m.binary_cell == cell]
            if not items or len(chosen) == size:
                continue
            best = min(covered[m.cell3] for m in items)
            pick = rng.choice([m for m in items if covered[m.cell3] == best])
            chosen.append(pick)
            remaining.remove(pick)
            covered[pick.cell3] += 1
            progress = True
        if not progress:
            break
    if len(chosen) != size:
        raise ValueError(f"Insufficient subset pool: need {size}, actual={len(chosen)}")
    return chosen


def draw_subsets(gold, seed):
    rng = random.Random(seed)
    pools = {
        source: [m for m in gold if m.source == source]
        for source in ("CODENET", "CODEFORCES")
    }
    sets = {"GOLD-v2": gold, "CAL-0-v2": [], "CAL-C-v1": [], "CAL-D-v1": []}
    rounds = {}
    for round_number in (1, 2):
        for source in pools:
            chosen = pick_covering(pools[source], 5, rng)
            sets["CAL-0-v2"].extend(chosen)
            rounds.update({m.submission_id: round_number for m in chosen})
            pools[source] = [m for m in pools[source] if m not in chosen]
    for name in ("CAL-C-v1", "CAL-D-v1"):
        for source in pools:
            chosen = pick_covering(pools[source], 20, rng)
            sets[name].extend(chosen)
            pools[source] = [m for m in pools[source] if m not in chosen]
    round_rng = random.Random(seed)
    for name in ("CAL-C-v1", "CAL-D-v1"):
        sets[name] = assign_fixed_rounds(sets[name], round_rng)
    return sets, rounds, [m for pool in pools.values() for m in pool]


def assign_fixed_rounds(members, rng):
    """Split each source x actual language x binary-outcome cell maximally evenly.

    Odd remainders alternate across rounds; a separate RNG preserves the
    already selected membership and makes the rounds shared by all raters.
    """
    buckets = defaultdict(list)
    for member in sorted(members, key=lambda m: m.submission_id):
        buckets[(member.source, member.language, member.binary_cell[1])].append(member)
    assignments = {}
    extra_round = rng.choice((1, 2))
    for cell in sorted(buckets):
        pool = buckets[cell]
        rng.shuffle(pool)
        half = len(pool) // 2
        for index, member in enumerate(pool[: 2 * half]):
            assignments[member.submission_id] = 1 if index < half else 2
        if len(pool) % 2:
            assignments[pool[-1].submission_id] = extra_round
            extra_round = 3 - extra_round
    return [
        replace(member, round=assignments[member.submission_id]) for member in members
    ]


def validate_sets(sets, rounds, remaining, quotas=None):
    quotas = QUOTAS if quotas is None else quotas

    def require(condition, message):
        if not condition:
            raise ValueError(message)

    gold = sets["GOLD-v2"]
    for name, members in sets.items():
        if name in ("CAL-C-v1", "CAL-D-v1"):
            require(
                all(m.round in (1, 2) for m in members),
                f"{name} requires a fixed round for every member",
            )
            require(
                Counter(m.round for m in members) == {1: 20, 2: 20},
                f"{name} must have exactly 20 members per round",
            )
            split = defaultdict(Counter)
            for m in members:
                split[(m.source, m.language, m.binary_cell[1])][m.round] += 1
            require(
                all(abs(counts[1] - counts[2]) <= 1 for counts in split.values()),
                f"{name} rounds must balance source/language/outcome cells",
            )
        else:
            require(
                all(m.round is None for m in members), f"{name} must leave round NULL"
            )
    gold_ids = {m.submission_id for m in gold}
    require(
        len(gold) == len(gold_ids) == 200,
        "GOLD-v2 must contain exactly 200 unique members",
    )
    require(
        Counter(m.source for m in gold) == {"CODENET": 100, "CODEFORCES": 100},
        "GOLD-v2 source counts must be 100+100",
    )
    require(
        len({m.problem_id for m in gold if m.source == "CODEFORCES"}) == 100,
        "Open-r1 must have at most one member per problem",
    )
    require(
        Counter(m.binary_cell for m in gold if m.source == "CODEFORCES") == quotas,
        "Open-r1 binary-cell quotas must match exactly",
    )
    seen = set()
    for name, size in (("CAL-0-v2", 20), ("CAL-C-v1", 40), ("CAL-D-v1", 40)):
        members = sets[name]
        ids = {m.submission_id for m in members}
        require(
            len(members) == len(ids) == size,
            f"Wrong size or duplicate members in {name}",
        )
        require(not seen.intersection(ids), f"Calibration subsets overlap: {name}")
        require(ids <= gold_ids, f"{name} is not a subset of GOLD-v2")
        require(
            Counter(m.source for m in members)
            == {"CODENET": size // 2, "CODEFORCES": size // 2},
            f"Wrong source counts in {name}",
        )
        seen.update(ids)
    require(
        Counter((m.source, rounds[m.submission_id]) for m in sets["CAL-0-v2"])
        == {
            (source, number): 5
            for source in ("CODENET", "CODEFORCES")
            for number in (1, 2)
        },
        "Practice rounds must each contain 5+5",
    )
    require(
        len(remaining) == 100
        and Counter(m.source for m in remaining) == {"CODENET": 50, "CODEFORCES": 50},
        "Remaining members must be 50+50",
    )
    require(
        {m.submission_id for m in remaining} == gold_ids - seen,
        "Remaining members are not the exact complement",
    )
