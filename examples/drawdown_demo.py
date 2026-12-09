"""Show observed drawdowns and the cause of a broken return chain in a fictional account."""

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys


def main() -> None:
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    folder = fixtures / "drawdown"
    command = [
        sys.executable, "-m", "portfolio_analytics.scotia_import", str(folder / "activity.csv"),
        "--owner", "demo", "--account", "tfsa", "--assume-zero-opening", "--settled-positions",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0",
        "--security-map", str(fixtures / "period" / "security-map.csv"),
        "--historical-closes", str(folder / "closes.csv"),
        "--period-start", "2024-01-08", "--as-of", "2024-01-16", "--drawdown",
    ]
    result = json.loads(subprocess.check_output(command, text=True))
    report = result["drawdown"]
    print(f"FICTIONAL CAD ACCOUNT  |  {report['start']} to {report['end']}")
    for stretch in report["stretches"]:
        print(f"  {stretch['start']} to {stretch['end']}    "
              f"{Decimal(stretch['max_drawdown_pct']):.2f}%    "
              f"peak {stretch['peak_date']}, trough {stretch['trough_date']}")
    for link in result["daily_history"]["performance_intervals"]:
        for flow in link["external_flows"]:
            if flow["type"] == "withdrawal":
                print(f"Withdrawal on {flow['settlement_date']}    "
                      f"CAD {abs(Decimal(flow['amount_cad'])):.2f}    "
                      f"investment return {Decimal(link['return_pct']):.2f}%")
    for gap in report["breaks"]:
        print(f"Evidence break {gap['start']} to {gap['end']}    "
              f"missing flow-day valuation on {', '.join(gap['missing_flow_valuation_dates'])}")
    worst = report["worst_observed"]
    print(f"Worst observed across covered periods    {Decimal(worst['max_drawdown_pct']):.2f}% "
          f"({worst['peak_date']} to {worst['trough_date']})")
    full = report["full_period_max_drawdown_pct"]
    print("Full-period maximum drawdown    " + ("unknown" if full is None else f"{Decimal(full):.2f}%"))

    checkpoint = ["--interim-positions", "2024-01-12", str(folder / "positions-2024-01-12.csv")]
    completed = json.loads(subprocess.check_output(command + checkpoint, text=True))["drawdown"]
    worst = completed["worst_observed"]
    print(f"With the fictional January 12 holdings supplied    "
          f"full-period observed drawdown {Decimal(completed['full_period_max_drawdown_pct']):.2f}% "
          f"({worst['peak_date']} to {worst['trough_date']})")


if __name__ == "__main__":
    main()
