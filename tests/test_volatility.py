from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics.scotia_import import main
from portfolio_analytics.volatility import trailing_volatility


FIX = Path(__file__).parent / "fixtures"
PRICES = FIX / "volatility" / "closes.csv"
ACTIVITY = FIX / "volatility" / "activity.csv"


@pytest.fixture
def run(monkeypatch, capsys):
    def report(*options, prices=PRICES, activity=ACTIVITY, start="2024-04-05", end="2024-07-02"):
        monkeypatch.setattr(sys, "argv", [
            "import", str(activity), "--owner", "fictional", "--account", "test",
            "--settled-positions", "--assume-zero-opening", "--opening-cash", "USD=0", "--opening-cash", "CAD=0",
            "--security-map", str(FIX / "period" / "security-map.csv"), "--historical-closes", str(prices),
            "--period-start", start, "--as-of", end, "--volatility", *options,
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return report


def test_known_sixty_return_sample_and_deposit_over_canada_day(run):
    data = run("--drawdown", start="2024-04-02")  # Missing pre-window closes have no bearing on this sample.
    risk = data["volatility"]
    assert risk["scope"] == data["drawdown"]["scope"] == data["daily_history"]["scope"]
    assert (risk["calendar"], risk["currency"], risk["annualization_sessions"]) == ("XTSE", "CAD", 252)
    assert (risk["window_start"], risk["window_end"], risk["status"]) == ("2024-04-05", "2024-07-02", "calculated")
    assert risk["supported_returns"] == risk["required_returns"] == len(risk["session_returns"]) == 60
    assert risk["missing_valuations"] == []
    # Thirty +1% returns and thirty -100/101% returns. Deviations are half their spread.
    half_spread = (1 + Decimal(100) / 101) / 2
    expected = half_spread * (Decimal(60) / 59).sqrt()
    assert abs(Decimal(risk["session_volatility_pct"]) - expected) < Decimal("1e-25")
    assert abs(Decimal(risk["annualized_volatility_pct"]) - expected * Decimal(252).sqrt()) < Decimal("1e-25")
    last = risk["session_returns"][-1]
    assert (last["start"], last["end"], last["source_interval_count"]) == ("2024-06-28", "2024-07-02", 1)
    assert abs(Decimal(last["return_pct"]) + Decimal(100) / 101) < Decimal("1e-25")
    assert Decimal(data["daily_history"]["performance_intervals"][-1]["net_external_flow_cad"]) == 500


def test_one_missing_close_invalidates_two_session_returns_even_when_a_multisession_return_exists(run, tmp_path):
    prices = tmp_path / "closes.csv"
    prices.write_text("\n".join(line for line in PRICES.read_text().splitlines() if not line.startswith("2024-06-12,")))
    data = run(prices=prices)
    risk = data["volatility"]
    boundary = [r for r in risk["session_returns"] if r["return_pct"] is None]
    assert [(r["start"], r["end"]) for r in boundary] == [
        ("2024-06-11", "2024-06-12"), ("2024-06-12", "2024-06-13")]
    assert risk["missing_valuations"] == [{"date": "2024-06-12", "issues": ["missing_close:FUND-A"]}]
    assert risk["supported_returns"] == 58 and risk["status"] == "unavailable"
    assert risk["annualized_volatility_pct"] is risk["session_volatility_pct"] is None
    bridge = next(r for r in data["daily_history"]["performance_intervals"] if r["start"] == "2024-06-11")
    assert bridge["status"] == "calculated" and bridge["end"] == "2024-06-13"


def test_short_selected_period_names_required_opening_session(run):
    risk = run(start="2024-04-08")["volatility"]
    assert risk["window_start"] == "2024-04-05" and risk["supported_returns"] == 59
    assert risk["missing_valuations"] == [{"date": "2024-04-05", "issues": ["outside_selected_period"]}]
    assert risk["annualized_volatility_pct"] is None


def test_available_older_window_never_replaces_missing_latest_close(run):
    risk = run(end="2024-07-03")["volatility"]
    assert risk["window_end"] == "2024-07-03" and risk["supported_returns"] == 59
    assert risk["missing_valuations"][0]["date"] == "2024-07-03" and risk["annualized_volatility_pct"] is None


def test_cash_only_on_a_weekend_cutoff_has_zero_volatility_and_one_sample_per_session(run, tmp_path):
    activity = tmp_path / "cash.csv"
    activity.write_text("\n".join(ACTIVITY.read_text().splitlines()[:2]))
    risk = run(activity=activity, start="2024-04-01", end="2024-06-30")["volatility"]
    assert (risk["as_of"], risk["window_end"]) == ("2024-06-30", "2024-06-28")
    assert risk["supported_returns"] == 60 and Decimal(risk["annualized_volatility_pct"]) == 0
    monday = next(r for r in risk["session_returns"] if r["end"] == "2024-06-24")
    assert monday["source_interval_count"] == 3


def test_flow_on_non_session_needs_evidence_and_then_links_both_actual_returns(run, tmp_path):
    activity = tmp_path / "activity.csv"
    activity.write_text(ACTIVITY.read_text().rstrip() +
                        "\nSynthetic weekend funding,,2024-04-13,2024-04-13,CAD,Deposit,0,CAD,0,500\n")
    data = run(activity=activity)
    risk = data["volatility"]
    monday = next(r for r in risk["session_returns"] if r["end"] == "2024-04-15")
    assert risk["supported_returns"] == 59 and risk["annualized_volatility_pct"] is None
    assert monday["failed_intervals"][0]["missing_flow_valuation_dates"] == ["2024-04-13"]
    estimate = next(r for r in data["daily_history"]["performance_intervals"] if r["end"] == "2024-04-15")
    assert estimate["modified_dietz_estimate"]["status"] == "estimated"

    marks = tmp_path / "closes.csv"
    marks.write_text(PRICES.read_text().rstrip() + "\n2024-04-13,XTSE,DEMO-A,CAD,102,as_traded_close,fictional mark\n")
    checked = run(activity=activity, prices=marks)["volatility"]
    monday = next(r for r in checked["session_returns"] if r["end"] == "2024-04-15")
    expected = (Decimal(102) / 101 * 1500 / 1520 - 1) * 100
    assert checked["status"] == "calculated" and monday["source_interval_count"] == 2
    assert abs(Decimal(monday["return_pct"]) - expected) < Decimal("1e-24")


def test_coverage_only_hides_risk_details(run):
    result = run("--coverage-only")
    assert result["daily_history_status_counts"]["available"] == 61
    assert "volatility" not in result and "DEMO-A" not in json.dumps(result) and "2024-07" not in json.dumps(result)


def test_uncovered_calendar_is_explicit():
    risk = trailing_volatility({"scope": {}, "currency": "CAD", "start": date(1700, 1, 1),
                                "end": date(1700, 1, 2), "days": [], "performance_intervals": []})
    assert risk["status"] == "unavailable" and risk["issues"] == ["outside_supported_calendar_window"]
    assert risk["window_end"] is risk["annualized_volatility_pct"] is None
