"""Replay the 60-session risk report with fictional closes, then remove one close."""

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
PRICES = FIXTURES / "volatility" / "closes.csv"


def account_report(prices: Path, *options: str) -> dict:
    command = [
        sys.executable, "-m", "portfolio_analytics.scotia_import", str(FIXTURES / "volatility" / "activity.csv"),
        "--owner", "demo", "--account", "tfsa", "--settled-positions", "--assume-zero-opening",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0",
        "--security-map", str(FIXTURES / "period" / "security-map.csv"), "--historical-closes", str(prices),
        "--period-start", "2024-04-05", "--as-of", "2024-07-02", *options,
    ]
    return json.loads(subprocess.check_output(command, text=True))


def report(prices: Path) -> dict:
    return account_report(prices, "--volatility")["volatility"]


def main() -> None:
    risk = report(PRICES)
    print(f"FICTIONAL CAD ACCOUNT  |  {risk['window_start']} to {risk['window_end']}")
    print(f"Supported Toronto session returns    {risk['supported_returns']} of {risk['required_returns']}")
    print(f"Typical spread of session returns (sample standard deviation)    "
          f"{Decimal(risk['session_volatility_pct']):.4f}%")
    print(f"Historical annualized volatility    {Decimal(risk['annualized_volatility_pct']):.2f}%")
    last = risk["session_returns"][-1]
    print(f"{last['start']} to {last['end']}    investment return {Decimal(last['return_pct']):.4f}% "
          "after accounting for the CAD 500 closing deposit")

    with TemporaryDirectory() as directory:
        partial = Path(directory) / "closes.csv"
        lines = PRICES.read_text().splitlines()
        partial.write_text("\n".join(line for line in lines if not line.startswith("2024-06-12,")) + "\n")
        gap = report(partial)
    print(f"Without the June 12 close    {gap['supported_returns']} of {gap['required_returns']} returns supported")
    for interval in gap["session_returns"]:
        if interval["status"] != "calculated":
            print(f"  {interval['start']} to {interval['end']}    missing endpoint valuation")
    print(f"Annualized volatility    {gap['status']}")


if __name__ == "__main__":
    main()
