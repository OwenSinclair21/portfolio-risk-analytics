from datetime import date, timedelta
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics.drawdown import observed_drawdown
from portfolio_analytics.scotia_import import main


FIX = Path(__file__).parent / "fixtures"
DRAWDOWN = FIX / "drawdown"


def history(rates):
    first = date(2024, 1, 1)
    dates = [first + timedelta(days=i) for i in range(len(rates) + 1)]
    return {
        "start": first, "end": dates[-1], "scope": {"owner": "demo"}, "currency": "CAD",
        "days": [{"date": day, "status": "available"} for day in dates],
        "performance_intervals": [
            {"start": day, "end": end, "status": "calculated", "return_pct": Decimal(rate)}
            for day, end, rate in zip(dates[:-1], dates[1:], rates, strict=True)
        ],
    }


@pytest.mark.parametrize(("rates", "loss", "peak", "trough"), [
    ([10, -10, -10, 30], -19, 2, 4),  # Compound both down days from the new high.
    ([-20, 25, -20], -20, 1, 2),      # Earliest occurrence wins an exact tie.
    ([0, 10, 0], 0, None, None),
    ([-100], -100, 1, 2),
])
def test_connected_stretch_at_supported_closes(rates, loss, peak, trough):
    report = observed_drawdown(history(rates))
    assert report["status"] == "complete" and report["breaks"] == []
    assert report["full_period_max_drawdown_pct"] == loss
    worst, = report["stretches"]
    assert worst == report["worst_observed"]
    assert worst["max_drawdown_pct"] == loss and worst["interval_count"] == len(rates)
    assert worst["peak_date"] == (date(2024, 1, peak) if peak else None)
    assert worst["trough_date"] == (date(2024, 1, trough) if trough else None)


def test_mismatched_interval_dates_fail_closed():
    series = history([5, -8])
    series["performance_intervals"][1]["start"] = series["start"]
    with pytest.raises(ValueError, match="consecutive observed dates"):
        observed_drawdown(series)


@pytest.fixture
def run_report(monkeypatch, capsys):
    def run(*extra, start="2024-01-08", end="2024-01-16"):
        monkeypatch.setattr(sys, "argv", [
            "import", str(DRAWDOWN / "activity.csv"), "--owner", "demo", "--account", "tfsa",
            "--settled-positions", "--assume-zero-opening", "--opening-cash", "CAD=0", "--opening-cash", "USD=0",
            "--period-start", start, "--as-of", end, "--security-map", str(FIX / "period" / "security-map.csv"),
            "--historical-closes", str(DRAWDOWN / "closes.csv"), "--drawdown", *extra,
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return run


def test_unpriced_deposit_separates_stretches_while_withdrawal_causes_no_loss(run_report):
    report = run_report()
    risk = report["drawdown"]
    assert risk["scope"] == report["daily_history"]["scope"]
    assert risk["status"] == "partial" and risk["full_period_max_drawdown_pct"] is None
    first, worst = risk["stretches"]
    assert [Decimal(s["max_drawdown_pct"]) for s in (first, worst)] == [-10, -20]
    assert (first["peak_date"], first["trough_date"], first["end"]) == ("2024-01-09", "2024-01-10", "2024-01-11")
    assert (worst["peak_date"], worst["trough_date"]) == ("2024-01-15", "2024-01-16")
    assert risk["worst_observed"] == worst
    gap, = risk["breaks"]
    assert gap["status"] == "incomplete" and gap["missing_flow_valuation_dates"] == ["2024-01-12"]
    intervals = report["daily_history"]["performance_intervals"]
    assert Decimal(intervals[2]["net_external_flow_cad"]) == -100 and Decimal(intervals[2]["return_pct"]) == 0
    assert intervals[3]["modified_dietz_estimate"]["status"] == "estimated"


def test_restoring_deposit_day_value_links_weekend_and_recovers_earlier_peak(run_report):
    risk = run_report("--interim-positions", "2024-01-12", str(DRAWDOWN / "positions-2024-01-12.csv"))["drawdown"]
    assert risk["status"] == "complete" and risk["breaks"] == [] and risk["unvalued_calendar_days"] == 2
    assert (risk["worst_observed"]["peak_date"], risk["worst_observed"]["trough_date"]) == ("2024-01-09", "2024-01-16")
    assert round(Decimal(risk["full_period_max_drawdown_pct"]), 4) == Decimal("-27.2727")


@pytest.mark.parametrize(("start", "end"), [("2024-01-07", "2024-01-10"), ("2024-01-15", "2024-01-17")])
def test_missing_selected_boundary_only_supports_partial_history(run_report, start, end):
    risk = run_report(start=start, end=end)["drawdown"]
    assert risk["status"] == "partial" and risk["breaks"] == [] and risk["unvalued_calendar_days"] == 1
    assert risk["worst_observed"] and risk["full_period_max_drawdown_pct"] is None


@pytest.mark.parametrize(("start", "end"), [
    ("2024-01-13", "2024-01-14"),  # No supported values.
    ("2024-01-13", "2024-01-15"),  # Just one supported value.
    ("2024-01-11", "2024-01-15"),  # An estimate only.
    ("2023-12-29", "2024-01-01"),  # Known zero cash before funding.
])
def test_no_supported_returns_yields_no_drawdown(run_report, start, end):
    risk = run_report(start=start, end=end)["drawdown"]
    assert risk["status"] == "unavailable" and risk["stretches"] == []
    assert risk["worst_observed"] is risk["full_period_max_drawdown_pct"] is None


def test_coverage_only_suppresses_drawdown_and_dates(run_report):
    aggregate = run_report("--coverage-only")
    assert aggregate["daily_history_status_counts"] == {"available": 6, "gap": 3}
    assert "drawdown" not in aggregate and "2024-01" not in json.dumps(aggregate)
