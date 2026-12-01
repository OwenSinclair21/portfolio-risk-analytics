"""Generate an offline asset report from a validated price snapshot."""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from portfolio_analytics.market_data import expected_sessions
from portfolio_analytics.prices import daily_returns


TRADING_DAYS = 252


def asset_statistics(
    prices: pd.DataFrame, returns: pd.DataFrame
) -> pd.DataFrame:
    elapsed_years = (prices.index[-1] - prices.index[0]).days / 365.2425
    growth = prices.iloc[-1] / prices.iloc[0]

    return pd.DataFrame({
        "total_return": growth - 1,
        "cagr": growth ** (1 / elapsed_years) - 1,
        "annualized_arithmetic_mean": returns.mean() * TRADING_DAYS,
        "annualized_volatility": returns.std(ddof=1) * TRADING_DAYS**0.5,
    })


def generate_report(snapshot: Path) -> Path:
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    prices = pd.read_csv(
        snapshot / "adjusted_close.csv", index_col="date", parse_dates=["date"]
    )
    if prices.columns.tolist() != manifest["symbols"]:
        raise ValueError("Snapshot columns do not match the manifest.")

    sessions = expected_sessions(manifest["start"], manifest["end_exclusive"])
    returns = daily_returns(prices, sessions)
    summary = asset_statistics(prices, returns)
    covariance = returns.cov() * TRADING_DAYS
    correlation = returns.corr()

    output = Path("reports") / snapshot.name
    output.mkdir(parents=True, exist_ok=True)
    summary.to_csv(output / "asset_summary.csv", index_label="symbol")
    covariance.to_csv(output / "annualized_covariance.csv")
    correlation.to_csv(output / "daily_return_correlation.csv")

    growth = 100 * prices / prices.iloc[0]
    ax = growth.plot(figsize=(10, 5), linewidth=1.3)
    ax.set(title="Growth of CAD $100 by ETF", xlabel="", ylabel="Value (CAD)")
    ax.grid(axis="y", alpha=0.25)
    ax.figure.tight_layout()
    ax.figure.savefig(output / "growth_of_100.png", dpi=160)
    plt.close(ax.figure)

    fig, ax = plt.subplots(figsize=(7, 6))
    image = ax.imshow(correlation, cmap="RdBu_r", vmin=-1, vmax=1)
    labels = correlation.columns
    ax.set_xticks(range(len(labels)), labels, rotation=45, ha="right")
    ax.set_yticks(range(len(labels)), labels)
    for row in range(len(labels)):
        for col in range(len(labels)):
            value = correlation.iloc[row, col]
            color = "white" if abs(value) > 0.55 else "black"
            ax.text(col, row, f"{value:.2f}", ha="center", va="center", color=color)
    ax.set_title("Correlation of daily ETF returns")
    fig.colorbar(image, ax=ax, shrink=0.8)
    fig.tight_layout()
    fig.savefig(output / "correlation_heatmap.png", dpi=160)
    plt.close(fig)

    print(f"{len(prices):,} validated sessions | {len(returns):,} daily returns per ETF")
    print(summary.to_string(float_format=lambda value: f"{value:.2%}"))
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path, help="Folder containing manifest.json")
    args = parser.parse_args()
    print(f"Report saved to {generate_report(args.snapshot)}")