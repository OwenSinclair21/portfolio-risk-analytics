"""Link settled account returns using end-of-day external cash flows."""

from collections import defaultdict
from decimal import Decimal, DecimalException, localcontext


def _coverage(endpoint: dict) -> dict:
    issues = list(endpoint["issues"])
    for currency, cash in endpoint["cash"].items():
        if cash["reconciliation_status"] == "statement_mismatch":
            issues.append(f"statement_mismatch:{currency}")
    return {
        "date": endpoint["as_of"], "value_cad": endpoint["value_cad"],
        "status": "unusable" if issues or endpoint["value_cad"] is None else "available",
        "positions_source": endpoint["positions_source"], "cash_basis": endpoint["cash_basis"],
        "valuation_basis": endpoint.get("valuation_basis", "broker_reference"),
        "cash_statement": endpoint["cash_statement"], "fx_observation": endpoint["fx_observation"],
        "issues": issues,
    }


def _annualized(growth: Decimal, days: int, issues: list[str]) -> Decimal | None:
    if growth < 0:
        issues.append("annualized_equivalent_undefined_for_negative_growth")
        return None
    try:
        return (growth ** (Decimal(365) / days) - 1) * 100
    except DecimalException:
        issues.append("annualized_equivalent_outside_numerical_range")
        return None


def _modified_dietz(whole: dict, interim_conflict: bool) -> dict:
    start, end = whole["opening"]["as_of"], whole["closing"]["as_of"]
    days = (end - start).days
    estimate = {
        "method": "modified_dietz_estimate", "status": "unavailable", "issues": list(whole["issues"]),
        "opening_value_cad": whole["opening"]["value_cad"], "gain_loss_cad": whole["investment_gain_loss_cad"],
        "flow_weights": [], "weighted_capital_cad": None, "period_return_pct": None,
        "annualized_equivalent_pct": None,
    }
    if interim_conflict:
        estimate["issues"].append("interim_reconciliation_discrepancy")
    if whole["status"] != "calculated" or estimate["issues"]:
        return estimate
    capital = whole["opening"]["value_cad"]
    for flow in whole["external_flows"]:
        remaining_days = (end - flow["settlement_date"]).days
        weighted = flow["amount_cad"] * remaining_days / days
        capital += weighted
        estimate["flow_weights"].append({
            "settlement_date": flow["settlement_date"], "source": flow["source"],
            "amount_cad": flow["amount_cad"], "days_remaining": remaining_days, "weighted_amount_cad": weighted,
        })
    estimate["weighted_capital_cad"] = capital
    if capital <= 0:
        estimate["issues"].append("nonpositive_weighted_capital")
        return estimate
    rate = whole["investment_gain_loss_cad"] / capital
    estimate.update(status="estimated", period_return_pct=rate * 100,
                    annualized_equivalent_pct=_annualized(1 + rate, days, estimate["issues"]))
    return estimate


def time_weighted_report(whole: dict, periods: list[dict] | None = None) -> dict:
    """Consume one complete period and its optional adjacent valuation intervals."""
    if periods is None:
        periods = [whole]
    if not periods or periods[0]["opening"] != whole["opening"] or periods[-1]["closing"] != whole["closing"]:
        raise ValueError("Valuation intervals must span the requested period.")
    if [f for p in periods for f in p["external_flows"]] != whole["external_flows"]:
        raise ValueError("Valuation intervals must use the same reviewed external flows.")
    scope = whole["scope"]
    start = whole["opening"]["as_of"]
    end = whole["closing"]["as_of"]
    previous = whole["opening"]
    coverage = {start: _coverage(previous)}
    intervals = []
    missing_dates = []
    issues = []
    factors = []
    estimate = None
    with localcontext() as context:
        context.prec = 50
        for period in periods:
            opening, closing = period["opening"], period["closing"]
            first, last = opening["as_of"], closing["as_of"]
            if period["scope"] != scope or opening != previous or first >= last:
                raise ValueError("Expected consecutive valuations of the same account.")
            previous = closing
            coverage[last] = _coverage(closing)
            flows = defaultdict(list)
            for flow in period["external_flows"]:
                day = flow["settlement_date"]
                if not first < day <= last:
                    raise ValueError("External settlement falls outside its valuation interval.")
                flows[day].append(flow)
            gaps = sorted(day for day in flows if day < last)
            missing_dates.extend(gaps)
            for day in gaps:
                coverage[day] = {"date": day, "value_cad": None, "status": "missing", "issues": ["missing_valuation"]}
            problems = [*period["issues"], *(f"missing_valuation:{day}" for day in gaps)]
            closing_flows = [flow["amount_cad"] for flow in flows[last]]
            net_flow = sum(closing_flows, Decimal(0)) if None not in closing_flows else None
            before_flow = None
            if closing["value_cad"] is not None and net_flow is not None:
                before_flow = closing["value_cad"] - net_flow

            factor = None
            status = period["status"]
            if gaps:
                status = "incomplete"
            if not problems and status == "calculated":
                capital = opening["value_cad"]
                if capital == 0 and before_flow == 0:
                    status = "no_invested_capital"
                elif capital <= 0 or before_flow < 0:
                    problems.append("undefined_capital_base")
                    status = "unavailable"
                else:
                    factor = before_flow / capital
                    factors.append(factor)
            issues.extend(f"{first}/{last}:{reason}" for reason in problems)
            intervals.append({
                "start": first, "end": last,
                "opening_value_cad": opening["value_cad"], "closing_value_cad": closing["value_cad"],
                "closing_external_flow_cad": net_flow, "closing_before_flow_cad": before_flow,
                "opening_positions_source": opening["positions_source"],
                "closing_positions_source": closing["positions_source"],
                "opening_valuation_basis": coverage[first]["valuation_basis"],
                "closing_valuation_basis": coverage[last]["valuation_basis"],
                "opening_cash_basis": opening["cash_basis"], "closing_cash_basis": closing["cash_basis"],
                "cash_reconciliation": period["cash_reconciliation"],
                "external_flows": period["external_flows"], "missing_valuation_dates": gaps,
                "return_pct": (factor - 1) * 100 if factor is not None else None,
                "status": status, "issues": problems,
            })

        statuses = {part["status"] for part in intervals}
        status = next((s for s in ("incomplete", "review_required", "unavailable") if s in statuses), "calculated")
        period_pct = annual_pct = None
        if status == "calculated" and not factors:
            issues.append("no_invested_capital_during_period")
            status = "unavailable"
        if status == "calculated":
            growth = Decimal(1)
            for factor in factors:
                growth *= factor
            period_pct = (growth - 1) * 100
            annual_pct = _annualized(growth, (end - start).days, issues)
        flow_days = {flow["settlement_date"] for flow in whole["external_flows"]}
        if any(day < end and coverage[day]["status"] != "available" for day in flow_days):
            conflict = any(
                not issue.startswith("missing_")
                for day, c in coverage.items() if start < day < end for issue in c["issues"]
            ) or any(
                check["expected_minus_closing"] not in (None, 0)
                for p in periods for check in p["cash_reconciliation"].values()
            )
            estimate = _modified_dietz(whole, conflict)
    return {
        "scope": scope, "start": start, "end": end, "period_days": (end - start).days,
        "method": "geometrically_linked_end_of_day_returns", "cash_flow_timing": "end_of_settlement_day",
        "currency": "CAD", "missing_valuation_dates": missing_dates, "subperiods": intervals,
        "valuation_coverage": [coverage[day] for day in sorted(coverage)],
        "period_return_pct": period_pct, "annualized_equivalent_pct": annual_pct,
        "modified_dietz_estimate": estimate,
        "status": status, "issues": issues,
    }
