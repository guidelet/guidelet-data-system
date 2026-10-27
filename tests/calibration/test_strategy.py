"""Metric selection changes the metric, preserving paired bootstrap sampling."""

import numpy as np

from pipelines.calibration.metrics import (
    LINEAR_KAPPA,
    QUADRATIC_KAPPA,
    bootstrap_ci,
    confusion_matrix,
    weighted_kappa,
)


def test_weight_strategies_use_existing_formula():
    pairs = np.array([[1, 1], [1, 4], [2, 3], [4, 4]])
    matrix = confusion_matrix(pairs)
    assert LINEAR_KAPPA.compute(pairs) == weighted_kappa(matrix)
    assert QUADRATIC_KAPPA.compute(pairs) == weighted_kappa(matrix, quadratic=True)
    assert LINEAR_KAPPA.compute(pairs) != QUADRATIC_KAPPA.compute(pairs)


def test_bootstrap_accepts_strategy_and_preserves_pair_sampling():
    seen = []

    class FirstLevelMean:
        def compute(self, pairs):
            seen.append(pairs.copy())
            return float(pairs[:, 0].mean())

    pairs = np.array([[1, 4], [2, 3], [4, 1]])
    result = bootstrap_ci(pairs, seed=17, metric=FirstLevelMean())
    assert (result["valid"], result["discarded"]) == (1000, 0)
    rng = np.random.default_rng(17)
    for actual in seen:
        expected = pairs[rng.integers(0, len(pairs), size=len(pairs))]
        np.testing.assert_array_equal(actual, expected)
    assert result["interval"] is not None
