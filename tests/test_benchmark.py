from datetime import date
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
import json
from math import sqrt
from pathlib import Path
import sys

import pytest

from portfolio_analytics.benchmark import BenchmarkSeries
from portfolio_analytics.scotia_import import main


FIX = Path(__file__).parent / "fixtures"
FOLDER = FIX / "volatility"
BENCHMARK = FOLDER / "benchmark.csv"
HEADER = "date,benchmark,currency,return_basis,level,source\n"
ROW = "2024-04-05,DEMO-TR,CAD,total_return,1000,fictional index series\n"


@pytest.fixture
def run(monkeypatch, capsys):
    def report(*options, benchmark=BENCHMARK, activity=FOLDER / "activity.csv", prices=FOLDER / "closes.csv",
               start="2024-04-05", end="2024-07-02"):
        monkeypatch.setattr(sys, "argv", [
            "import", str(activity), "--owner", "fictional", "--account", "test", "--settled-positions",
            "--assume-zero-opening", "--opening-cash", "CAD=0", "--opening-cash", "USD=0",
            "--security-map", str(FIX / "period" / "security-map.csv"), "--historical-closes", str(prices),
            "--period-start", start, "--as-of", end, "--benchmark", str(benchmark), *options,
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return report


def test_period_comparison_removes_closing_deposit_and_traces_index(run):
    data = run()
    comp = data["benchmark_comparison"]
    assert comp["scope"] == data["time_weighted_return"]["scope"] and comp["status"] == "calculated"
    assert Decimal(comp["account_return_pct"]) == 0 and Decimal(comp["benchmark_return_pct"]) == 6
    assert Decimal(comp["difference_pp"]) == -6 and Decimal(data["period_change"]["net_external_flow_cad"]) == 500
    assert comp["benchmark"]["file_sha256"] == sha256(BENCHMARK.read_bytes()).hexdigest()
    endpoint = comp["benchmark_interval"]
    assert endpoint["opening"] == {"date": "2024-04-05", "level": "1000", "source_line": 2}
    assert endpoint["closing"] == {"date": "2024-07-02", "level": "1060", "source_line": 62}


@pytest.mark.parametrize("missing", ["2024-04-05", "2024-07-02"])
def test_missing_benchmark_endpoint_preserves_account_result(run, tmp_path, missing):
    file = tmp_path / "index.csv"
    file.write_text("\n".join(row for row in BENCHMARK.read_text().splitlines() if not row.startswith(missing)))
    comp = run(benchmark=file)["benchmark_comparison"]
    assert Decimal(comp["account_return_pct"]) == 0 and comp["status"] == "unavailable"
    assert comp["benchmark_return_pct"] is comp["difference_pp"] is None
    assert comp["benchmark_interval"]["missing_dates"] == [missing]


def test_missing_interior_account_flow_value_excludes_estimate_from_comparison(run, tmp_path):
    activity = tmp_path / "activity.csv"
    activity.write_text((FOLDER / "activity.csv").read_text() +
                        "Synthetic addition,,2024-05-18,2024-05-18,CAD,Deposit,0,CAD,0,200\n")
    data = run(activity=activity)
    assert data["time_weighted_return"]["modified_dietz_estimate"]["status"] == "estimated"
    comp = data["benchmark_comparison"]
    assert comp["account_return_pct"] is comp["difference_pp"] is None and Decimal(comp["benchmark_return_pct"]) == 6
    assert comp["issues"] == ["unsupported_account_time_weighted_return"]


def test_uninvested_initial_interval_preserves_twr_and_withholds_difference(run, tmp_path):
    file = tmp_path / "index.csv"
    file.write_text(BENCHMARK.read_text() + ROW.replace("2024-04-05", "2024-03-28"))
    data = run(start="2024-03-28", benchmark=file)
    comp = data["benchmark_comparison"]
    assert comp["account_status"] == "calculated" and Decimal(comp["benchmark_return_pct"]) == 6
    assert comp["uninvested_intervals"] == [{"start": "2024-03-28", "end": "2024-04-01"}]
    assert comp["difference_pp"] is None and "account_return_excludes_uninvested_intervals" in comp["issues"]


@pytest.mark.parametrize("body", [
    HEADER, HEADER + ROW + ROW, HEADER + ROW.replace("CAD", "USD"), HEADER + ROW.replace("total_return", "price"),
    HEADER + ROW.replace("1000", "NaN"), HEADER + ROW.replace("1000", "0"), HEADER + ROW.replace("1000", "-1"),
    HEADER + ROW.replace("2024-04-05", "20240405"), HEADER + ROW + ROW.replace("DEMO-TR", "SECOND"),
    HEADER + ROW + ROW.replace("fictional index series", "rebased series"), HEADER + ROW.replace("fictional index series", ""),
])
def test_import_rejects_ambiguous_or_invalid_index_data(tmp_path, body):
    file = tmp_path / "series.csv"
    file.write_text(body)
    with pytest.raises(ValueError):
        BenchmarkSeries.read(file)


def test_exact_unordered_endpoints_suffice_for_benchmark_period(tmp_path):
    file = tmp_path / "series.csv"
    file.write_text(HEADER + ROW.replace("2024-04-05", "2024-07-02").replace("1000", "985") + ROW)
    interval = BenchmarkSeries.read(file).period_return(date(2024, 4, 5), date(2024, 7, 2))
    assert interval["return_pct"] == Decimal("-1.5") and interval["missing_dates"] == []


def test_aggregate_mode_keeps_series_identifiers_private(run):
    result = run("--coverage-only", "--volatility")
    assert result["valuation_dates"] == 89 and "benchmark_comparison" not in result and "benchmark_risk" not in result
    assert "DEMO-TR" not in json.dumps(result) and "2024-04" not in json.dumps(result)


def test_paired_risk_matches_independent_exact_variance_calculation(run):
    data = run("--volatility")
    risk = data["benchmark_risk"]
    assert risk["status"] == "calculated" and risk["paired_return_count"] == risk["required_returns"] == 60
    assert risk["scope"] == data["volatility"]["scope"] and risk["benchmark"] == data["benchmark_comparison"]["benchmark"]
    assert risk["window_start"] == "2024-04-05" and risk["window_end"] == "2024-07-02"
    assert risk["account_annualized_volatility_pct"] == data["volatility"]["annualized_volatility_pct"]
    assert risk["session_pairs"][0]["benchmark_opening"]["source_line"] == 2
    # Independently reproduce levels, then use the sum-of-squares identity with exact rational arithmetic.
    account = [100 + i % 2 for i in range(61)]
    index = [1000 + i + 5 * (i % 2) for i in range(61)]
    def percentages(levels):
        return [100 * (Fraction(b, a) - 1) for a, b in zip(levels, levels[1:])]
    def annualized(rates):
        variance = (sum(r * r for r in rates) - sum(rates) ** 2 / len(rates)) / (len(rates) - 1)
        return sqrt(252 * variance)
    benchmark = percentages(index)
    active = [a - b for a, b in zip(percentages(account), benchmark)]
    assert float(risk["benchmark_annualized_volatility_pct"]) == pytest.approx(annualized(benchmark), abs=1e-12)
    assert float(risk["annualized_tracking_error_pp"]) == pytest.approx(annualized(active), abs=1e-12)
    assert Decimal(risk["session_pairs"][0]["active_return_pp"]) == Decimal("0.4")


@pytest.mark.parametrize("mirror", [True, False])
def test_identical_and_oppositely_moving_series(run, tmp_path, mirror):
    marks = BENCHMARK.read_text().splitlines()[1:]
    file = tmp_path / "index.csv"
    with file.open("w") as out:
        out.write(HEADER)
        for i, row in enumerate(marks):
            level = 100 + (1 if mirror else -1) * (i % 2)
            out.write(f"{row.split(',')[0]},DEMO-TR,CAD,total_return,{level},fictional series\n")
    risk = run("--volatility", benchmark=file)["benchmark_risk"]
    assert risk["status"] == "calculated" and Decimal(risk["account_annualized_volatility_pct"]) > 15
    if mirror:
        assert Decimal(risk["annualized_tracking_error_pp"]) == 0
    else:
        assert Decimal(risk["annualized_tracking_error_pp"]) > 30


@pytest.mark.parametrize("side", ["benchmark", "account"])
def test_paired_gaps_withhold_comparative_volatilities_and_keep_period_result(run, tmp_path, side):
    original = BENCHMARK if side == "benchmark" else FOLDER / "closes.csv"
    file = tmp_path / original.name
    file.write_text("\n".join(row for row in original.read_text().splitlines() if not row.startswith("2024-06-12,")))
    options = {"benchmark": file} if side == "benchmark" else {"prices": file}
    data = run("--volatility", **options)
    risk = data["benchmark_risk"]
    assert Decimal(data["benchmark_comparison"]["difference_pp"]) == -6
    assert risk["status"] == "unavailable" and risk["paired_return_count"] == 58
    assert risk["annualized_tracking_error_pp"] is risk["benchmark_annualized_volatility_pct"] is None
    assert risk["account_annualized_volatility_pct"] is None
    broken = [r["end"] for r in risk["session_pairs"] if r["active_return_pp"] is None]
    assert broken == ["2024-06-12", "2024-06-13"]
    if side == "benchmark":
        assert risk["missing_benchmark_dates"] == ["2024-06-12"] and data["volatility"]["status"] == "calculated"
    else:
        assert risk["missing_account_valuations"][0]["date"] == "2024-06-12"


def test_weekend_period_endpoint_and_trailing_window_have_independent_coverage(run, tmp_path):
    def extend(source, example):
        dest = tmp_path / source.name
        dest.write_text(source.read_text().rstrip() + "\n" + "".join(
            f"2024-07-{day:02d},{example}\n" for day in (3, 4, 5)))
        return dest
    prices = extend(FOLDER / "closes.csv", "XTSE,DEMO-A,CAD,100,as_traded_close,fictional daily closes")
    index = extend(BENCHMARK, "DEMO-TR,CAD,total_return,1060,fictional index series")
    data = run("--volatility", prices=prices, benchmark=index, end="2024-07-06")
    risk = data["benchmark_risk"]
    assert data["benchmark_comparison"]["difference_pp"] is None
    assert risk["status"] == "calculated" and risk["as_of"] == "2024-07-06" and risk["window_end"] == "2024-07-05"


def test_pair_retains_the_actual_missing_off_session_flow_date(run, tmp_path):
    activity = tmp_path / "activity.csv"
    activity.write_text((FOLDER / "activity.csv").read_text() +
                        "Synthetic addition,,2024-05-18,2024-05-18,CAD,Deposit,0,CAD,0,200\n")
    risk = run("--volatility", activity=activity)["benchmark_risk"]
    assert risk["paired_return_count"] == 59 and risk["annualized_tracking_error_pp"] is None
    failed, = [p for p in risk["session_pairs"] if p["active_return_pp"] is None]
    assert (failed["start"], failed["end"]) == ("2024-05-17", "2024-05-21")
    assert failed["failed_account_intervals"][0]["missing_flow_valuation_dates"] == ["2024-05-18"]
