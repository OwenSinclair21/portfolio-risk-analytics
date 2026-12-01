"""Compare development-period minimum-variance and equal-weight allocations."""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

from portfolio_analytics.optimization import minimum_variance_weights


def compare_allocations(report_folder: Path, max_weight: float) -> None:
    covariance = pd.read_csv(
        report_folder / "annualized_covariance.csv",
        index_col=0,
    )

    optimized = minimum_variance_weights(covariance, max_weight=max_weight)
    equal = pd.Series(1 / len(optimized), index=optimized.index)
    allocations = pd.DataFrame({
        "equal_weight": equal,
        "minimum_variance": optimized,
    })

    variances = {
        name: float(weights @ covariance @ weights)
        for name, weights in allocations.items()
    }
    volatility = pd.Series(variances).clip(lower=0).pow(0.5)
    volatility.name = "estimated_annualized_volatility"

    print(f"\nDevelopment-period allocations | per-ETF cap: {max_weight:.0%}")
    print(allocations.to_string(float_format=lambda x: f"{x:.2%}"))
    print("\nEstimated annualized volatility on the same development data")
    print(volatility.to_string(float_format=lambda x: f"{x:.2%}"))

    if variances["minimum_variance"] > variances["equal_weight"] + 1e-10:
        raise RuntimeError("Optimizer returned higher variance than feasible equal weights.")

    allocations.to_csv(report_folder / "development_allocations.csv")
    volatility.to_csv(report_folder / "development_portfolio_volatility.csv")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report_folder", type=Path)
    parser.add_argument("--max-weight", type=float, default=0.35)
    args = parser.parse_args()
    compare_allocations(args.report_folder, args.max_weight)