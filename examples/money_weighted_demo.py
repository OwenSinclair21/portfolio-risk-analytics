"""Run the real importer on the repository's fictional four-day account."""

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys


def main() -> None:
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    first, last = fixtures / "statement", fixtures / "period"
    command = [
        sys.executable, "-m", "portfolio_analytics.scotia_import",
        str(first / "transactions.csv"), str(last / "activity.csv"),
        "--owner", "demo", "--account", "tfsa", "--assume-zero-opening",
        "--settled-positions", "--opening-cash", "CAD=0",
        "--period-start", "2024-01-08", "--start-positions", str(first / "positions.csv"),
        "--start-cash-statement", str(first / "cash.csv"),
        "--as-of", "2024-01-12", "--positions-reference", str(last / "positions.csv"),
        "--cash-statement", str(last / "cash.csv"), "--money-weighted-return",
    ]
    output = subprocess.run(command, stdout=subprocess.PIPE, text=True, check=True)
    report = json.loads(output.stdout)["money_weighted_return"]
    print(f"FICTIONAL DEMO ACCOUNT  |  {report['start']} to {report['end']}")
    if report["status"] != "calculated":
        raise SystemExit(f"Return unavailable: {', '.join(report['issues'])}")
    print(f"Investment gain after deposits and withdrawals: CAD {Decimal(report['investment_gain_loss_cad']):,.2f}")
    print(f"Money-weighted return over {report['period_days']} days: {Decimal(report['period_return_pct']):,.2f}%")
    print(f"Annualized equivalent (365 days): {Decimal(report['annualized_equivalent_pct']):,.2f}%")
    print("The annualized figure shows what repeating that pace for a full year would imply.")


if __name__ == "__main__":
    main()
