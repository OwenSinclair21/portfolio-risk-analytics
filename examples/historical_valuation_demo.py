"""Run the importer on fictional closes, with and without an interim broker checkpoint."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from money_weighted_demo import FIXTURES, demo_report


def main() -> None:
    folder = FIXTURES / "period"
    prices = folder / "closes.csv"
    options = ("--time-weighted-return", "--security-map", str(folder / "security-map.csv"))
    report = demo_report(*options, "--historical-closes", str(prices))
    middle = report["historical_valuations"][1]["reconstruction"]
    print("FICTIONAL DEMO ACCOUNT  |  January 8 to 12, 2024")
    print("January 9 settled holdings at the close")
    for symbol, row in middle["holdings"].items():
        print(f"  {symbol}   {row['quantity']} units x CAD {row['close']['price']} = CAD {row['value_cad']}")
    cash = middle["account_snapshot"]["cash"]
    print(f"  Settled cash   CAD {cash['CAD']['amount']} and USD {cash['USD']['amount']}")
    print(f"Reconstructed January 9 account value   CAD {Decimal(middle['account_snapshot']['value_cad']):,.2f}")
    twr = report["time_weighted_return"]
    print(f"Four-day time-weighted return   {Decimal(twr['period_return_pct']):.4f}%")
    print(f"365-day annualized equivalent   {Decimal(twr['annualized_equivalent_pct']):,.2f}%")

    checked = demo_report(*options, "--historical-closes", str(prices),
                          "--interim-positions", "2024-01-09", str(folder / "positions-2024-01-09.csv"))
    mark = checked["historical_valuations"][1]
    difference = mark["reconstruction"]["broker_comparison"]["reconstructed_minus_broker_cad"]
    print(f"With a January 9 holdings export   {mark['selected_basis']}, holdings difference CAD {Decimal(difference):,.2f}")

    with TemporaryDirectory() as directory:
        partial = Path(directory) / "closes.csv"
        lines = prices.read_text().splitlines()
        partial.write_text("\n".join(line for line in lines if not line.startswith("2024-01-09,XTSE,DEMO-B,")))
        gap = demo_report(*options, "--historical-closes", str(partial))["time_weighted_return"]
    print(f"With FUND-B's January 9 close missing   linked return unavailable ({', '.join(gap['valuation_coverage'][1]['issues'])})")
    print(f"Separately calculated Modified Dietz estimate   {Decimal(gap['modified_dietz_estimate']['period_return_pct']):.4f}%")


if __name__ == "__main__":
    main()
