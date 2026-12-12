"""Explain tracking error on the same fictional CAD account and total-return index."""

from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark_demo import BENCHMARK
from volatility_demo import PRICES, account_report


def main() -> None:
    result = account_report(PRICES, "--benchmark", str(BENCHMARK), "--volatility")
    risk = result["benchmark_risk"]
    print(f"FICTIONAL CAD COMPARISON  |  {risk['window_start']} to {risk['window_end']}")
    print(f"Paired Toronto session returns    {risk['paired_return_count']} of {risk['required_returns']}")
    print(f"Account annualized volatility      {Decimal(risk['account_annualized_volatility_pct']):.2f}%")
    print(f"Benchmark annualized volatility    {Decimal(risk['benchmark_annualized_volatility_pct']):.2f}%")
    print(f"Annualized tracking error          {Decimal(risk['annualized_tracking_error_pp']):.2f} percentage points")
    first = risk["session_pairs"][0]
    print(f"{first['start']} to {first['end']}    "
          f"account {Decimal(first['account_return_pct']):+.2f}%, "
          f"benchmark {Decimal(first['benchmark_return_pct']):+.2f}%, "
          f"difference {Decimal(first['active_return_pp']):+.2f} percentage points")

    with TemporaryDirectory() as directory:
        sparse = Path(directory) / "index.csv"
        lines = BENCHMARK.read_text().splitlines()
        sparse.write_text("\n".join(row for row in lines if not row.startswith("2024-06-12,")) + "\n")
        partial = account_report(PRICES, "--benchmark", str(sparse), "--volatility")
    difference = Decimal(partial["benchmark_comparison"]["difference_pp"])
    missing = partial["benchmark_risk"]
    print(f"Without the June 12 benchmark level    period difference {difference:+.2f} percentage points, "
          f"{missing['paired_return_count']} of {risk['required_returns']} paired returns, tracking error {missing['status']}")


if __name__ == "__main__":
    main()
