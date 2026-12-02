"""Compare monthly walk-forward strategies on a saved development snapshot."""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from portfolio_analytics.backtest import run_backtest
from portfolio_analytics.market_data import expected_sessions


def compare(snapshot: Path, cost_bps: float) -> None:
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    prices = pd.read_csv(
        snapshot / "adjusted_close.csv", index_col="date", parse_dates=["date"]
    )
    if prices.columns.tolist() != manifest["symbols"]:
        raise ValueError("Snapshot columns do not match the manifest.")
    if pd.Timestamp(manifest["start"]).day != 1:
        raise ValueError("Use a snapshot requested from the start of a calendar month.")

    sessions = expected_sessions(manifest["start"], manifest["end_exclusive"])
    initial_cash = 100_000.0
    output = Path("reports") / snapshot.name / f"walk_forward_{cost_bps:g}bps"
    output.mkdir(parents=True, exist_ok=True)
    summary_rows = []
    wealth_curves = {}

    for name in ("equal_weight", "minimum_variance"):
        result = run_backtest(
            prices, sessions, name, initial_cash=initial_cash, cost_bps=cost_bps
        )
        daily = result.daily
        result.rebalances.to_csv(output / f"{name}_rebalances.csv")
        daily.to_csv(output / f"{name}_daily.csv")

        # Include starting cash as the initial peak so the first fee counts.
        running_peak = daily["value_cad"].cummax().clip(lower=initial_cash)
        drawdown = daily["value_cad"] / running_peak - 1
        wealth_curves[name] = daily["value_cad"]
        summary_rows.append({
            "strategy": name,
            "rebalances": len(result.rebalances),
            "ending_cad": daily["value_cad"].iloc[-1],
            "total_return": daily["value_cad"].iloc[-1] / initial_cash - 1,
            "annualized_volatility": daily["net_return"].std() * 252**0.5,
            "max_drawdown": drawdown.min(),
            "fees_cad": daily["fee_cad"].sum(),
        })

    summary = pd.DataFrame(summary_rows).set_index("strategy")
    summary.to_csv(output / "summary.csv")

    chart = pd.DataFrame(wealth_curves).plot(figsize=(10, 5), linewidth=1.5)
    chart.set(
        title=f"Monthly walk-forward performance | {cost_bps:g} bps per dollar traded",
        xlabel="",
        ylabel="Portfolio value (CAD)",
    )
    chart.grid(axis="y", alpha=0.25)
    chart.figure.tight_layout()
    chart.figure.savefig(output / "portfolio_values.png", dpi=160)
    plt.close(chart.figure)

    print(f"Evaluation: {daily.index[0].date()} through {daily.index[-1].date()}")
    print(summary.to_string(formatters={
        "ending_cad": "${:,.2f}".format,
        "total_return": "{:.2%}".format,
        "annualized_volatility": "{:.2%}".format,
        "max_drawdown": "{:.2%}".format,
        "fees_cad": "${:,.2f}".format,
    }))
    print(f"Saved to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--cost-bps", type=float, default=5.0)
    args = parser.parse_args()
    compare(args.snapshot, args.cost_bps)