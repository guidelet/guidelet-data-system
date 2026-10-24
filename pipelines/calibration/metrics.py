from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np

from pipelines.calibration.schemas import (
    BOOTSTRAP_ITERATIONS,
    LEVELS,
    THRESHOLD,
)


def confusion_matrix(pairs: np.ndarray) -> np.ndarray:
    matrix = np.zeros((4, 4), dtype=np.int64)
    if len(pairs):
        np.add.at(matrix, (pairs[:, 0] - 1, pairs[:, 1] - 1), 1)
    return matrix


def weighted_kappa(matrix: np.ndarray, quadratic: bool = False) -> float | None:
    n = int(matrix.sum())
    if not n:
        return None
    distances = np.abs(np.arange(4)[:, None] - np.arange(4)[None, :]) / 3
    weights = distances**2 if quadratic else distances
    expected = np.outer(matrix.sum(axis=1), matrix.sum(axis=0)) / n
    expected_disagreement = float((weights * expected).sum())
    if expected_disagreement == 0:
        return None
    observed_disagreement = float((weights * matrix).sum())
    return 1.0 - observed_disagreement / expected_disagreement


class AgreementMetric(Protocol):
    """A metric consumes paired levels; future ICC need not reconstruct pairs."""

    def compute(self, pairs: np.ndarray) -> float | None: ...


@dataclass(frozen=True)
class WeightedKappa:
    quadratic: bool = False

    def compute(self, pairs: np.ndarray) -> float | None:
        return weighted_kappa(confusion_matrix(pairs), quadratic=self.quadratic)


LINEAR_KAPPA = WeightedKappa()
QUADRATIC_KAPPA = WeightedKappa(quadratic=True)


def bootstrap_ci(
    pairs: np.ndarray,
    seed: int,
    metric: AgreementMetric = LINEAR_KAPPA,
) -> dict:
    rng = np.random.default_rng(seed)
    estimates = []
    n = len(pairs)
    if n:
        for _ in range(BOOTSTRAP_ITERATIONS):
            sample = pairs[rng.integers(0, n, size=n)]
            estimate = metric.compute(sample)
            if estimate is not None:
                estimates.append(estimate)
    interval = np.percentile(estimates, [2.5, 97.5]).tolist() if estimates else None
    return {
        "iterations": BOOTSTRAP_ITERATIONS,
        "valid": len(estimates),
        "discarded": BOOTSTRAP_ITERATIONS - len(estimates),
        "interval": interval,
    }


def paired_levels(a: dict, b: dict, ids: list[str], criterion: str) -> np.ndarray:
    key = f"{criterion}_level"
    pairs = [
        (int(a[sid][key]), int(b[sid][key]))
        for sid in ids
        if a[sid][key] in LEVELS and b[sid][key] in LEVELS
    ]
    return np.asarray(pairs, dtype=np.int64).reshape(-1, 2)


def describe(pairs: np.ndarray) -> dict:
    matrix = confusion_matrix(pairs)
    n = len(pairs)
    differences = np.abs(pairs[:, 0] - pairs[:, 1])
    return {
        "n": n,
        "exact_pct": float(100 * np.mean(differences == 0)) if n else None,
        "within_one_pct": float(100 * np.mean(differences <= 1)) if n else None,
        "matrix": matrix.tolist(),
    }


def criterion_result(pairs: np.ndarray, criterion: str, seed: int) -> dict:
    result = describe(pairs)
    reason = None
    if criterion == "B1" and len(pairs) < 20:
        reason = "B1 có dưới 20 bài cả hai cùng cho điểm"
    elif not len(pairs):
        reason = "Không có bài hợp lệ"
    elif LINEAR_KAPPA.compute(pairs) is None:
        reason = "Kỳ vọng bất đồng bằng 0"

    linear = None if reason else LINEAR_KAPPA.compute(pairs)
    quadratic = None if reason else QUADRATIC_KAPPA.compute(pairs)
    result.update(
        {
            "linear_kappa": linear,
            "quadratic_kappa": quadratic,
            "undefined_reason": reason,
            "bootstrap": bootstrap_ci(pairs, seed),
            "decision": (
                "KHÔNG XÁC ĐỊNH"
                if linear is None
                else "ĐẠT"
                if linear >= THRESHOLD
                else "CHƯA ĐẠT"
            ),
        }
    )
    # B1 dưới 20 bài không được báo CI của kappa lần đo này.
    if criterion == "B1" and len(pairs) < 20:
        result["bootstrap"]["interval"] = None
    return result
