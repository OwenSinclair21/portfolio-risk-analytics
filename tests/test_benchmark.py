from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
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
    result = run("--coverage-only")
    assert result["valuation_dates"] == 89 and "benchmark_comparison" not in result
    assert "DEMO-TR" not in json.dumps(result) and "2024-04" not in json.dumps(result)
