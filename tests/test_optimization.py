import numpy as np
import pandas as pd
import pytest

from portfolio_analytics.optimization import minimum_variance_weights


@pytest.fixture
def covariance():
    return pd.DataFrame(
        [[0.01, 0.0], [0.0, 0.04]],
        index=["A", "B"],
        columns=["A", "B"],
    )


def test_matches_hand_calculated_solution(covariance):
    weights = minimum_variance_weights(covariance)
    assert weights.index.tolist() == ["A", "B"]
    np.testing.assert_allclose(weights, [0.8, 0.2], atol=1e-6)


def test_cap_changes_optimal_allocation(covariance):
    weights = minimum_variance_weights(covariance, max_weight=0.60)
    np.testing.assert_allclose(weights, [0.6, 0.4], atol=1e-6)


def test_impossible_cap_is_rejected(covariance):
    with pytest.raises(ValueError, match="Infeasible cap"):
        minimum_variance_weights(covariance, max_weight=0.40)


def test_annualizing_covariance_preserves_optimal_weights(covariance):
    daily = covariance / 252
    np.testing.assert_allclose(
        minimum_variance_weights(daily),
        minimum_variance_weights(covariance),
        atol=1e-7,
    )


def test_correlation_changes_optimal_weights(covariance):
    # The individual variances stay the same. Only joint movement changes.
    covariance.loc["A", "B"] = 0.005
    covariance.loc["B", "A"] = 0.005
    weights = minimum_variance_weights(covariance)
    np.testing.assert_allclose(weights, [0.875, 0.125], atol=1e-6)


def test_invalid_covariance_is_rejected(covariance):
    covariance.loc["A", "B"] = 0.10
    covariance.loc["B", "A"] = 0.10
    with pytest.raises(ValueError, match="positive semidefinite"):
        minimum_variance_weights(covariance)