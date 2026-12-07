from datetime import date, timedelta
from decimal import Decimal

import pytest

from portfolio_analytics.time_weighted import time_weighted_report


SCOPE = {"owner": "example", "broker": "synthetic", "account": "demo"}


def mark(day, value):
    return {"as_of": date(2024, 1, 1) + timedelta(days=day), "value_cad": Decimal(value),
            "issues": [], "cash": {}, "positions_source": "synthetic.csv", "cash_basis": "calculated",
            "cash_statement": None, "fx_observation": None}


def flow(day, amount):
    return {"settlement_date": date(2024, 1, 1) + timedelta(days=day),
            "amount_cad": Decimal(amount), "source": {"filename": "synthetic.csv", "line": 2}}


def period(first, last, flows):
    gain = last["value_cad"] - first["value_cad"] - sum(f["amount_cad"] for f in flows)
    return {"scope": SCOPE, "opening": first, "closing": last, "external_flows": flows,
            "investment_gain_loss_cad": gain, "status": "calculated", "issues": [], "cash_reconciliation": {}}


@pytest.mark.parametrize("contribution", [0, 250, 1200])
def test_linked_gain_then_loss_is_independent_of_funding(contribution):
    start = mark(0, 100)
    mid = mark(1, 110 + contribution)
    end = mark(2, mid["value_cad"] * Decimal("0.9"))
    flows = [flow(1, contribution)] if contribution else []
    parts = [period(start, mid, flows), period(mid, end, [])]
    result = time_weighted_report(period(start, end, flows), parts)
    assert result["period_return_pct"] == -1 and result["status"] == "calculated"
    assert result["modified_dietz_estimate"] is None


def test_opening_funding_zero_capital_and_total_loss():
    start, funded, lost = mark(0, 0), mark(1, 100), mark(2, 0)
    deposit = [flow(1, 100)]
    first = period(start, funded, deposit)
    idle = time_weighted_report(first)
    assert idle["period_return_pct"] is None and idle["status"] == "unavailable"
    result = time_weighted_report(period(start, lost, deposit), [first, period(funded, lost, [])])
    assert result["subperiods"][0]["status"] == "no_invested_capital"
    assert result["period_return_pct"] == result["annualized_equivalent_pct"] == -100


def test_multiple_flows_on_closing_day_are_netted_once():
    first, last = mark(0, 100), mark(365, 150)
    result = time_weighted_report(period(first, last, [flow(365, 100), flow(365, -60)]))
    assert result["missing_valuation_dates"] == []
    assert result["subperiods"][0]["closing_before_flow_cad"] == 110
    assert result["period_return_pct"] == result["annualized_equivalent_pct"] == 10


def test_missing_day_with_nonpositive_dietz_capital_withholds_estimate():
    result = time_weighted_report(period(mark(0, 10), mark(4, 20), [flow(1, -20)]))
    estimate = result["modified_dietz_estimate"]
    assert estimate["weighted_capital_cad"] == -5
    assert estimate["period_return_pct"] is None and estimate["issues"] == ["nonpositive_weighted_capital"]


def test_incomplete_optional_nonflow_date_does_not_trigger_dietz():
    first, mid, last = mark(0, 100), mark(1, 100), mark(4, 120)
    parts = [period(first, mid, []), period(mid, last, [])]
    mid.update(value_cad=None, issues=["missing_market_value:FUND"])
    for item in parts:
        item.update(status="incomplete", issues=["missing_market_value:FUND"], investment_gain_loss_cad=None)
    report = time_weighted_report(period(first, last, []), parts)
    assert report["modified_dietz_estimate"] is None


@pytest.mark.parametrize("error", ["scope", "boundary", "flow"])
def test_inconsistent_segments_are_rejected(error):
    first, mid, last = mark(0, 100), mark(1, 125), mark(2, 126)
    cash = [flow(1, 25)]
    parts = [period(first, mid, cash), period(mid, last, [])]
    if error == "scope":
        parts[1]["scope"] = {**SCOPE, "owner": "other"}
    elif error == "boundary":
        parts[1]["opening"] = mark(1, 999)
    else:
        parts[0]["external_flows"] = []
    with pytest.raises(ValueError):
        time_weighted_report(period(first, last, cash), parts)
