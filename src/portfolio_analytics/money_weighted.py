"""Dated money-weighted returns for a reconciled account period in CAD."""

from collections import defaultdict
from datetime import date
from decimal import Decimal, DecimalException, localcontext

from portfolio_analytics.ledger import ZERO


ONE = Decimal(1)


def _daily_growth(schedule: list[tuple[date, Decimal]]) -> tuple[Decimal | None, str | None]:
    """Solve the dated IRR equation in a bounded interval and certify uniqueness."""
    amounts = [amount for _, amount in schedule]
    if len(schedule) < 2 or not (min(amounts) < ZERO < max(amounts)):
        return None, "no_dated_outlay_and_proceeds"
    if amounts[0] > ZERO or amounts[-1] < ZERO:
        return None, "unique_investment_rate_unconfirmed"

    # For a gain solve in daily discount factors. For a loss solve in daily
    # growth factors. Both lie in (0, 1], avoiding large powers during search.
    total = sum(amounts, ZERO)
    gain = total > ZERO
    first, last = schedule[0][0], schedule[-1][0]
    powers = [(day - first).days if gain else (last - day).days for day, _ in schedule]
    low, high = ZERO, ONE
    factor = ONE
    if total != ZERO:
        for _ in range(512):
            factor = (low + high) / 2
            value = sum((amount * factor ** days for amount, days in zip(amounts, powers)), ZERO)
            if value == ZERO:
                low = high = factor
                break
            if (value < ZERO) == gain:
                low = factor
            else:
                high = factor
            if high - low <= low * Decimal("1e-32"):
                break
        else:
            return None, "rate_outside_numerical_precision"
    else:
        low = high = ONE

    sign_changes = sum((a < ZERO) != (b < ZERO) for a, b in zip(amounts, amounts[1:]))
    if sign_changes > 1:
        # At a root, if every earlier discounted prefix is negative, moving
        # the rate in either direction changes the sign of NPV (summation by
        # parts). Bound each prefix across the root bracket before accepting.
        prefix_bound = ZERO
        margin = sum(map(abs, amounts)) * Decimal("1e-40")
        for amount, days in zip(amounts[:-1], powers[:-1]):
            bound = high if amount > ZERO else low
            prefix_bound += amount * (bound ** days if days else ONE)
            # At a known zero rate these are the original cash amounts. An
            # interim balance of exactly zero is possible after a full payout.
            if prefix_bound > ZERO or (total != ZERO and prefix_bound >= -margin):
                return None, "unique_investment_rate_unconfirmed"
    return (ONE / factor if gain else factor), None


def money_weighted_report(period: dict) -> dict:
    """Use the in-memory period report's exact CAD amounts and settlement dates."""
    start, end = period["opening"]["as_of"], period["closing"]["as_of"]
    days = (end - start).days
    if days <= 0:
        raise ValueError("Money-weighted return requires an increasing date range.")
    result = {
        "scope": period["scope"], "start": start, "end": end, "period_days": days,
        "method": "dated_internal_rate_of_return", "currency": "CAD",
        "annualization_days": 365, "investment_gain_loss_cad": period["investment_gain_loss_cad"],
        "period_return_pct": None, "annualized_equivalent_pct": None,
        "cash_flow_span_days": None,
        "investor_cash_flows": [], "status": period["status"], "issues": list(period["issues"]),
    }
    if period["status"] != "calculated":
        return result

    with localcontext() as context:
        context.prec = 50
        net = defaultdict(Decimal)
        net[start] -= period["opening"]["value_cad"]
        for flow in period["external_flows"]:
            net[flow["settlement_date"]] -= flow["amount_cad"]
        net[end] += period["closing"]["value_cad"]
        dated = sorted(net.items())
        result["investor_cash_flows"] = [{"date": day, "net_cad": amount} for day, amount in dated]
        schedule = [(day, amount) for day, amount in dated if amount]
        if schedule:
            result["cash_flow_span_days"] = (schedule[-1][0] - schedule[0][0]).days
        try:
            growth, issue = _daily_growth(schedule)
            if growth is not None:
                period_pct = (growth ** days - ONE) * 100
                annual_pct = (growth ** 365 - ONE) * 100
                result.update(period_return_pct=period_pct, annualized_equivalent_pct=annual_pct)
        except DecimalException:
            issue = "rate_outside_numerical_precision"
    if issue is not None:
        result.update(status="unavailable", issues=[issue])
    return result
