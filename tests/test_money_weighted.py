from datetime import date, timedelta
from decimal import Decimal

import pytest

from portfolio_analytics.money_weighted import money_weighted_report


D = Decimal
START = date(2023, 3, 1)


def period(opening, closing, *, days=365, flows=()):
    events = [
        {"settlement_date": START + timedelta(days=day), "amount_cad": D(amount)}
        for day, amount in flows
    ]
    gain = D(closing) - D(opening) - sum(row["amount_cad"] for row in events)
    return {
        "scope": {"owner": "demo", "broker": "synthetic", "account": "test"},
        "opening": {"as_of": START, "value_cad": D(opening)},
        "closing": {"as_of": START + timedelta(days=days), "value_cad": D(closing)},
        "external_flows": events, "investment_gain_loss_cad": gain, "issues": [], "status": "calculated",
    }


@pytest.mark.parametrize(("ending", "expected"), [("1100", "10"), ("750", "-25"), ("1000", "0")])
def test_one_year_without_external_flows(ending, expected):
    result = money_weighted_report(period("1000", ending))
    assert result["status"] == "calculated"
    assert abs(result["period_return_pct"] - D(expected)) < D("1e-22")
    assert result["period_return_pct"] == result["annualized_equivalent_pct"]


def test_leap_year_uses_actual_period_length_and_a_365_day_equivalent():
    result = money_weighted_report(period("1000", "1100", days=366))
    assert result["period_days"] == 366 and result["annualization_days"] == 365
    assert abs(result["period_return_pct"] - 10) < D("1e-22")
    expected = (D("1.1") ** (D(365) / 366) - 1) * 100
    assert abs(result["annualized_equivalent_pct"] - expected) < D("1e-22")


def test_later_contribution_changes_percentage_with_identical_dollar_gain():
    early = money_weighted_report(period(1000, 2100, flows=[(1, 1000)]))
    late = money_weighted_report(period(1000, 2100, flows=[(365, 1000)]))
    assert early["investment_gain_loss_cad"] == late["investment_gain_loss_cad"] == 100
    assert 5 < early["period_return_pct"] < D("5.02")
    assert abs(late["period_return_pct"] - 10) < D("1e-22")


def test_alternating_withdrawal_and_deposit_recover_known_daily_growth():
    # Earn 1% each day. Withdraw CAD 50 after day one, add CAD 100 after day two.
    daily = D("1.01")
    ending = ((1000 * daily - 50) * daily + 100) * daily
    report = money_weighted_report(period(1000, ending, days=3, flows=[(1, -50), (2, 100)]))
    assert report["status"] == "calculated"
    assert abs(report["period_return_pct"] - (daily ** 3 - 1) * 100) < D("1e-22")
    assert abs(report["annualized_equivalent_pct"] - (daily ** 365 - 1) * 100) < D("1e-20")


def test_same_day_flows_are_combined_from_investor_perspective():
    result = money_weighted_report(period(0, 110, days=2, flows=[(1, 150), (1, -50), (2, 9)]))
    assert [f["net_cad"] for f in result["investor_cash_flows"]] == [0, -100, 101]
    assert result["cash_flow_span_days"] == 1 and result["period_days"] == 2
    # 1% daily from the sole day capital was invested, expressed over the requested two days.
    assert abs(result["period_return_pct"] - D("2.01")) < D("1e-22")


def test_full_payout_and_reinvestment_at_par_has_unique_zero_rate():
    result = money_weighted_report(period(1000, 1000, days=3, flows=[(1, -1000), (2, 1000)]))
    assert result["status"] == "calculated"
    assert result["period_return_pct"] == result["annualized_equivalent_pct"] == 0


@pytest.mark.parametrize(("opening", "closing", "days", "flows", "issue"), [
    (0, 0, 10, [], "no_dated_outlay_and_proceeds"),
    (0, 20, 10, [(10, 20)], "no_dated_outlay_and_proceeds"),
    (100, 0, 10, [], "no_dated_outlay_and_proceeds"),
    # The equal-spaced investor flows -100, +230, -132 admit two positive growth factors.
    (100, 0, 2, [(1, -230), (2, 132)], "unique_investment_rate_unconfirmed"),
    # Opposite signs at the endpoints still admit multiple roots for -1,+6,-11,+6.
    (1, 6, 3, [(1, -6), (2, 11)], "unique_investment_rate_unconfirmed"),
])
def test_undefined_and_uncertified_rates_are_withheld(opening, closing, days, flows, issue):
    result = money_weighted_report(period(opening, closing, days=days, flows=flows))
    assert result["status"] == "unavailable" and result["issues"] == [issue]
    assert result["period_return_pct"] is None and result["annualized_equivalent_pct"] is None


@pytest.mark.parametrize("status", ["incomplete", "review_required"])
def test_period_evidence_gates_percentage_calculation(status):
    source = period(100, 120)
    source.update(status=status, issues=["closing:missing_cash_balance:USD"], investment_gain_loss_cad=None)
    result = money_weighted_report(source)
    assert result["status"] == status and result["issues"] == source["issues"]
    assert result["period_return_pct"] is None and result["annualized_equivalent_pct"] is None
