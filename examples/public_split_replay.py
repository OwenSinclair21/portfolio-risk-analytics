"""Value a fictional account on each side of Apple's split using public prices and FX."""

import argparse
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys

from portfolio_analytics import eodhd, fx


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--download-public", action="store_true", help="Fetch public Apple closes and Bank of Canada FX.")
    group.add_argument("--snapshot", type=Path, help="Replay with this verified snapshot and locally cached dated FX.")
    parser.add_argument("--fx-db", type=Path, default=fx.DEFAULT_DB)
    args = parser.parse_args()
    first, last = date(2020, 8, 28), date(2020, 8, 31)
    folder = args.snapshot
    if args.download_public:
        folder = eodhd.sync(eodhd.ROOT, "AAPL.US", date(2020, 8, 27), date(2020, 9, 1))
        fx.sync_rates(args.fx_db, first, last)
    fixture = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "public-split"
    args_cli = [
        sys.executable, "-m", "portfolio_analytics.scotia_import", str(fixture / "activity.csv"),
        "--owner", "demo", "--account", "fictional", "--assume-zero-opening", "--settled-positions",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0", "--period-start", str(first), "--as-of", str(last),
        "--security-map", str(fixture / "listings.csv"), "--price-snapshot", str(folder), "--fx-db", str(args.fx_db),
        "--confirmed-splits", str(fixture / "splits.csv"), "--time-weighted-return", "--performance-history",
    ]
    completed = subprocess.run(args_cli, stdout=subprocess.PIPE, text=True)
    if completed.returncode:
        raise SystemExit(completed.returncode)
    report = json.loads(completed.stdout)
    twr = report["time_weighted_return"]
    if twr["status"] != "calculated":
        parser.exit(2, f"Return unavailable: {', '.join(twr['issues'])}\n")
    print("FICTIONAL ACCOUNT | Public Apple closes and dated Bank of Canada FX")
    for mark in report["historical_valuations"]:
        value = mark["reconstruction"]
        holding = value["holdings"]["DEMO-US"]
        cad = Decimal(value["account_snapshot"]["value_cad"])
        unit_label = "unit" if Decimal(holding["quantity"]) == 1 else "units"
        print(f"{mark['as_of']}   {holding['quantity']} {unit_label} x USD {holding['close']['price']}   "
              f"at {value['fx_observation']['cad_per_usd']} CAD/USD = CAD {cad:.2f}")
    print(f"Period time-weighted return in CAD   {Decimal(twr['period_return_pct']):.4f}%")
    print(f"Annualized equivalent (365 days)   {Decimal(twr['annualized_equivalent_pct']):,.2f}%")
    history = report["daily_history"]
    print("Daily CAD history")
    for day in history["days"]:
        label = (f"CAD {Decimal(day['value_cad']):.2f}" if day["status"] == "available"
                 else "gap (" + ", ".join(day["issues"]) + ")")
        print(f"  {day['date']}   {label}")
    print(f"Last supported value date   {history['last_supported_date']}")
    for part in history["performance_intervals"]:
        percent = f"{Decimal(part['return_pct']):.4f}%" if part["return_pct"] is not None else part["status"]
        print(f"Actual interval   {part['start']} to {part['end']} ({part['calendar_days']} calendar days)   {percent}")
    print(f"Verified price snapshot   {folder}")


if __name__ == "__main__":
    main()
