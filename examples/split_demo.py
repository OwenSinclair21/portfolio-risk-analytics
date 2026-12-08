"""Explain a confirmed share split through the actual importer and return calculation."""

from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys


def main() -> None:
    fixtures = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
    split = fixtures / "splits"
    result = subprocess.check_output([
        sys.executable, "-m", "portfolio_analytics.scotia_import", str(fixtures / "statement" / "transactions.csv"),
        "--owner", "demo", "--account", "tfsa", "--assume-zero-opening", "--settled-positions",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0", "--period-start", "2024-01-08",
        "--as-of", "2024-01-09", "--confirmed-splits", str(split / "confirmed.csv"),
        "--security-map", str(fixtures / "period" / "security-map.csv"),
        "--historical-closes", str(split / "closes.csv"), "--time-weighted-return",
    ], text=True)
    report = json.loads(result)
    print("FICTIONAL DEMO ACCOUNT  |  Four-for-one split")
    for day in report["historical_valuations"]:
        holding = day["reconstruction"]["holdings"]["FUND-A"]
        print(f"{day['as_of']}   {holding['quantity']} units x CAD {holding['close']['price']} = CAD {holding['value_cad']}")
    print(f"External cash flows   {len(report['period_change']['external_flows'])}")
    print(f"Account time-weighted return   {Decimal(report['time_weighted_return']['period_return_pct']):.2f}%")


if __name__ == "__main__":
    main()
