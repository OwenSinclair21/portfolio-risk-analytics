"""Compare a fictional deposit-adjusted account with a fictional CAD total-return index."""

from decimal import Decimal

from volatility_demo import FIXTURES, PRICES, account_report


BENCHMARK = FIXTURES / "volatility" / "benchmark.csv"


def main() -> None:
    comparison = account_report(PRICES, "--benchmark", str(BENCHMARK))["benchmark_comparison"]
    print(f"FICTIONAL CAD COMPARISON  |  {comparison['start']} to {comparison['end']}")
    print(f"Account time-weighted return    {Decimal(comparison['account_return_pct']):.2f}%")
    print(f"{comparison['benchmark']['name']} total return    {Decimal(comparison['benchmark_return_pct']):.2f}%")
    print(f"Account minus benchmark    {Decimal(comparison['difference_pp']):+.2f} percentage points")
    interval = comparison["benchmark_interval"]
    print(f"Index levels    {interval['opening']['level']} to {interval['closing']['level']}")


if __name__ == "__main__":
    main()
