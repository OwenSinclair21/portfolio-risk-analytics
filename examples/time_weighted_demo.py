"""Compare the fictional account's returns with and without its flow-day valuation."""

from decimal import Decimal

from money_weighted_demo import FIXTURES, demo_report


def main() -> None:
    day = "2024-01-09"
    folder = FIXTURES / "period"
    missing = demo_report("--time-weighted-return")["time_weighted_return"]
    report = demo_report(
        "--money-weighted-return", "--time-weighted-return",
        "--interim-positions", day, str(folder / f"positions-{day}.csv"),
        "--interim-cash-statement", day, str(folder / f"cash-{day}.csv"),
    )
    twr = report["time_weighted_return"]
    print(f"FICTIONAL DEMO ACCOUNT  |  {twr['start']} to {twr['end']}")
    print(f"With endpoint valuations only, the missing flow-day valuation is {', '.join(missing['missing_valuation_dates'])}.")
    estimate = missing["modified_dietz_estimate"]
    print(f"Modified Dietz estimate using endpoints and dated cash flows: {Decimal(estimate['period_return_pct']):.4f}%")
    if twr["status"] != "calculated":
        raise SystemExit(f"Return unavailable: {', '.join(twr['issues'])}")
    print("With the January 9 valuation supplied:")
    for part in twr["subperiods"]:
        print(f"  {part['start']} to {part['end']}  |  portfolio return {Decimal(part['return_pct']):.2f}%")
    print(f"Linked four-day time-weighted return: {Decimal(twr['period_return_pct']):.4f}%")
    print(f"Four-day money-weighted return: {Decimal(report['money_weighted_return']['period_return_pct']):.2f}%")
    print(f"Time-weighted annualized equivalent (365 days): {Decimal(twr['annualized_equivalent_pct']):,.2f}%")
    print("Only four days of performance were observed.")


if __name__ == "__main__":
    main()
