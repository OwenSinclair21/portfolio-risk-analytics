from copy import deepcopy
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics.daily_history import daily_history
from portfolio_analytics.scotia_import import main


FIX = Path(__file__).parent / "fixtures"
FIRST, LAST = FIX / "statement", FIX / "period"


@pytest.fixture
def history(monkeypatch, tmp_path, capsys):
    def report(*options, start="2024-01-08", end="2024-01-14", opening=True):
        args = ["--opening-cash", "USD=0"] if opening else []
        monkeypatch.setattr(sys, "argv", [
            "import", str(FIRST / "transactions.csv"), str(LAST / "activity.csv"), "--owner", "demo", "--account", "tfsa",
            "--period-start", start, "--as-of", end, "--daily-history", "--settled-positions", "--assume-zero-opening",
            "--opening-cash", "CAD=0", *args, "--fx-db", str(tmp_path / "rates.db"), *map(str, options),
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return report


PRICES = ("--security-map", LAST / "security-map.csv", "--historical-closes", LAST / "closes.csv")


def test_weekend_gaps_and_last_supported_date_are_separate(history):
    data = history(*PRICES)["daily_history"]
    assert len(data["days"]) == 7 and [r["date"] for r in data["days"]] == [f"2024-01-{d:02d}" for d in range(8, 15)]
    assert data["status_counts"] == {"available": 3, "gap": 4}
    assert data["last_supported_date"] == data["latest_supplied_settlement_through_end"] == "2024-01-12"
    for day in data["days"][-2:]:
        assert day["value_cad"] is None and day["status"] == "gap"
        assert set(day["issues"]) == {"missing_close:FUND-A", "missing_close:FUND-B"}
    assert data["days"][0]["value_cad"] == "10000" and data["days"][4]["value_cad"] == "10490"


def test_nonflow_broker_reference_is_used_by_daily_series(history):
    report = history(*PRICES, "--time-weighted-return", "--interim-positions", "2024-01-10", FIRST / "positions.csv")
    row = report["daily_history"]["days"][2]
    assert row["status"] == "available" and row["valuation_basis"] == "broker_reference"
    assert row["positions_source"] == "positions.csv" and row["value_cad"] == "10510"
    assert report["time_weighted_return"]["unused_nonflow_dates"] == ["2024-01-10"]


def test_no_supported_values_and_missing_mapping_kept_visible(history):
    data = history()["daily_history"]
    assert data["last_supported_date"] is None and data["status_counts"] == {"gap": 7}
    assert data["days"][0]["issues"] == ["missing_listing_mapping:FUND-A", "missing_listing_mapping:FUND-B"]


def test_statement_mismatch_and_aggregate_mode_hide_unusable_value(history, tmp_path):
    statement = tmp_path / "cash.csv"
    statement.write_text((LAST / "cash.csv").read_text().replace("CAD,1500", "CAD,1510"))
    args = (*PRICES, "--cash-statement", statement, "--positions-reference", LAST / "positions.csv")
    row = history(*args, end="2024-01-12")["daily_history"]["days"][-1]
    assert row["status"] == "gap" and row["value_cad"] is None
    assert "statement_mismatch:CAD" in row["issues"]
    aggregate = history(*args, "--coverage-only", end="2024-01-12")
    assert aggregate["daily_history_status_counts"] == {"available": 2, "gap": 3}
    assert aggregate["valuation_dates"] == 5 and aggregate["held_symbol_dates"] == 10
    assert "2024-01" not in json.dumps(aggregate) and "cash.csv" not in json.dumps(aggregate)


def test_daily_cash_evidence_names_the_independently_unsupported_currency(history):
    data = history(*PRICES, opening=False)["daily_history"]
    first = data["days"][0]
    assert first["issues"] == ["missing_cash_balance:USD"]
    assert first["cash_evidence"]["CAD"]["source"] == "calculated"
    assert first["cash_evidence"]["USD"]["source"] == "unknown"
    assert data["last_supported_date"] is None


def test_actual_intervals_remove_closing_flows_and_chain_to_period_return(history):
    report = history(*PRICES, "--time-weighted-return", "--performance-history", end="2024-01-12")
    first, last = report["daily_history"]["performance_intervals"]
    assert first["return_pct"] == "1.00" and first["net_external_flow_cad"] == "500"
    assert last["start"] == "2024-01-09" and last["end"] == "2024-01-12" and last["calendar_days"] == 3
    assert last["gap_dates"] == ["2024-01-10", "2024-01-11"] and not last["missing_flow_valuation_dates"]
    assert last["external_flows"][0]["type"] == "withdrawal" and last["net_external_flow_cad"] == "-200"
    linked = (1 + Decimal(first["return_pct"]) / 100) * (1 + Decimal(last["return_pct"]) / 100)
    assert abs((linked - 1) * 100 - Decimal(report["time_weighted_return"]["period_return_pct"])) < Decimal("1e-24")


def test_unvalued_interior_deposit_keeps_interval_dates_and_only_the_estimate(history, tmp_path):
    import csv
    prices = tmp_path / "without-deposit-day.csv"
    with (LAST / "closes.csv").open() as source, prices.open("w", newline="") as out:
        writer = csv.writer(out)
        writer.writerows(row for row in csv.reader(source) if row[0] != "2024-01-09")
    series = history("--security-map", LAST / "security-map.csv", "--historical-closes", prices,
                     "--performance-history")["daily_history"]
    interval, = series["performance_intervals"]
    assert (interval["start"], interval["end"]) == ("2024-01-08", "2024-01-12")
    assert interval["status"] == "incomplete" and interval["return_pct"] is None
    assert interval["missing_flow_valuation_dates"] == ["2024-01-09"] and interval["annualized_equivalent_pct"] is None
    estimate = interval["modified_dietz_estimate"]
    assert estimate["status"] == "estimated" and round(Decimal(estimate["period_return_pct"]), 4) == Decimal("1.8313")
    assert series["days"][-1]["status"] == "gap"


def test_contradictory_intervening_evidence_blocks_linking_across_that_date(history, tmp_path):
    statement = tmp_path / "interim.csv"
    statement.write_text((LAST / "cash-2024-01-09.csv").read_text().replace("2024-01-09", "2024-01-10"))
    report = history(*PRICES, "--drawdown", "--time-weighted-return", "--money-weighted-return",
                     "--interim-positions", "2024-01-10", FIRST / "positions.csv",
                     "--interim-cash-statement", "2024-01-10", statement, end="2024-01-12")
    series = report["daily_history"]
    assert report["period_change"]["investment_gain_loss_cad"] is None
    assert report["time_weighted_return"]["period_return_pct"] is report["money_weighted_return"]["period_return_pct"] is None
    first, last = series["performance_intervals"]
    assert first["status"] == "calculated" and last["status"] == "review_required"
    assert last["return_pct"] is last["modified_dietz_estimate"] is last["investment_gain_loss_cad"] is None
    assert "2024-01-10:statement_mismatch:CAD" in last["issues"]
    risk = report["drawdown"]
    assert risk["status"] == "partial" and risk["full_period_max_drawdown_pct"] is None
    assert risk["breaks"][0]["status"] == "review_required" and risk["breaks"][0]["issues"] == last["issues"]
    assert risk["worst_observed"]["end"] == "2024-01-09"


def test_performance_series_with_zero_or_one_supported_date_has_no_interval(history):
    assert history("--performance-history")["daily_history"]["performance_intervals"] == []
    assert history(*PRICES, "--performance-history", start="2024-01-12")["daily_history"]["performance_intervals"] == []


def test_cash_only_period_can_be_supported_without_a_close(history):
    data = history(start="2023-12-30", end="2024-01-01")["daily_history"]
    assert data["status_counts"] == {"available": 3} and data["last_supported_date"] == "2024-01-01"
    assert all(day["value_cad"] == "0" for day in data["days"])
    assert data["latest_supplied_settlement_through_end"] is None


@pytest.mark.parametrize("field", ["scope", "as_of"])
def test_daily_report_rejects_foreign_or_wrong_date_valuation(history, field):
    valuation = deepcopy(history(*PRICES)["valuation"])
    scope = valuation["scope"].copy()
    day = date(2024, 1, 14)
    valuation["as_of"] = day
    valuation[field] = {} if field == "scope" else date(2024, 1, 15)
    with pytest.raises(ValueError, match="account and date"):
        daily_history(day, day, lambda d: valuation, scope=scope, latest_settlement=None)
