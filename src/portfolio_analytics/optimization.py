"""Long-only, fully invested minimum-variance portfolio construction."""

import numpy as np
import pandas as pd
from scipy.optimize import minimize


def minimum_variance_weights(
    covariance: pd.DataFrame,
    max_weight: float = 1.0,
) -> pd.Series:
    """Minimize estimated variance subject to a common per-asset cap."""
    if covariance.empty or not covariance.index.equals(covariance.columns):
        raise ValueError("Covariance rows and columns must have matching asset labels.")
    if not covariance.index.is_unique:
        raise ValueError("Asset labels must be unique.")

    matrix = covariance.to_numpy(dtype=float)
    if not np.isfinite(matrix).all():
        raise ValueError("Covariance contains missing or infinite values.")
    if not np.allclose(matrix, matrix.T, rtol=1e-10, atol=1e-12):
        raise ValueError("Covariance must be symmetric.")
    if np.linalg.eigvalsh(matrix).min() < -1e-10:
        raise ValueError("Covariance must be positive semidefinite.")

    n_assets = len(matrix)
    if not 0 < max_weight <= 1:
        raise ValueError("max_weight must be greater than zero and at most one.")
    if n_assets * max_weight < 1 - 1e-12:
        raise ValueError("Infeasible cap: the portfolio cannot reach 100% invested.")

    initial = np.full(n_assets, 1.0 / n_assets)

    # Scale the objective so solver tolerances work similarly for daily
    # and annualized covariance. Positive scaling preserves the optimum.
    scale = np.max(np.abs(matrix))
    if scale == 0 or np.isclose(n_assets * max_weight, 1.0, rtol=0, atol=1e-12):
        return pd.Series(initial, index=covariance.index, name="weight")
    scaled = matrix / scale

    result = minimize(
        fun=lambda w: w @ scaled @ w,
        x0=initial,
        jac=lambda w: 2 * scaled @ w,
        method="SLSQP",
        bounds=[(0.0, max_weight)] * n_assets,
        constraints=[{
            "type": "eq",
            "fun": lambda w: w.sum() - 1.0,
            "jac": lambda w: np.ones_like(w),
        }],
        options={"ftol": 1e-12, "maxiter": 500},
    )
    if not result.success:
        raise RuntimeError(f"Minimum-variance optimization failed: {result.message}")

    weights = result.x
    tolerance = 1e-8
    if (
        not np.isfinite(weights).all()
        or abs(weights.sum() - 1) > tolerance
        or weights.min() < -tolerance
        or weights.max() > max_weight + tolerance
    ):
        raise RuntimeError("Solver returned weights that violate the constraints.")

    return pd.Series(weights, index=covariance.index, name="weight")