"""Calendar-day settled account values and the most recent supported observation."""

from collections import Counter
from collections.abc import Callable, Iterator
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from portfolio_analytics.fx import FxObservation
from portfolio_analytics.ledger import AccountLedger
from portfolio_analytics.period_change import period_change_report, valuation_endpoint
from portfolio_analytics.time_weighted import time_weighted_report
from portfolio_analytics.valuation_coverage import endpoint_coverage


def validated_performance_intervals(history: dict) -> list[dict]:
    """Check that the return series follows the same observed closes as the daily history."""
    intervals = history["performance_intervals"]
    observed = (row["date"] for row in history["days"] if row["status"] == "available")
    for link, (first, last) in zip(intervals, pairwise(observed), strict=True):
        if (link["start"], link["end"]) != (first, last) or not history["start"] <= first < last <= history["end"]:
            raise ValueError("Performance intervals must join consecutive observed dates in the requested period.")
        if link["status"] == "calculated":
            rate = link["return_pct"]
            if not isinstance(rate, Decimal) or not rate.is_finite() or rate < -100:
                raise ValueError("A calculated interval needs a finite return of at least -100%.")
    return intervals


def calendar_dates(start: date, end: date) -> Iterator[date]:
    if end < start:
        raise ValueError("History end must be on or after its start.")
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def performance_interval(ledger: AccountLedger, opening: dict, closing: dict, gaps: list[dict], *,
                         lookup_usd_cad: Callable[[date], FxObservation | None]) -> dict:
    """Explain the return from one supported close to the next on the settled ledger."""
    period = period_change_report(ledger, opening, closing, lookup_usd_cad=lookup_usd_cad)
    linked = time_weighted_report(period)
    issues = list(linked["issues"])
    conflicts = [f"{row['date']}:{issue}" for row in gaps for issue in row["issues"] if not issue.startswith("missing_")]
    status = "review_required" if conflicts else linked["status"]
    return {
        "start": linked["start"], "end": linked["end"], "calendar_days": linked["period_days"],
        "opening_value_cad": period["opening"]["value_cad"], "closing_value_cad": period["closing"]["value_cad"],
        "opening_basis": opening["valuation_basis"], "closing_basis": closing["valuation_basis"],
        "cash_flow_timing": linked["cash_flow_timing"], "external_flows": period["external_flows"],
        "net_external_flow_cad": period["net_external_flow_cad"],
        "investment_gain_loss_cad": None if conflicts else period["investment_gain_loss_cad"],
        "gap_dates": [row["date"] for row in gaps], "missing_flow_valuation_dates": linked["missing_valuation_dates"],
        "return_pct": None if conflicts else linked["period_return_pct"],
        "annualized_equivalent_pct": None if conflicts else linked["annualized_equivalent_pct"],
        "modified_dietz_estimate": None if conflicts else linked["modified_dietz_estimate"],
        "status": status, "issues": issues + conflicts,
    }


def daily_history(start: date, end: date, value_on: Callable[[date], dict], *, scope: dict,
                  latest_settlement: date | None, interval_on: Callable[[dict, dict, list[dict]], dict] | None = None) -> dict:
    rows = []
    latest = None
    previous = None
    gaps = []
    intervals = []
    for day in calendar_dates(start, end):
        valuation = value_on(day)
        if valuation["as_of"] != day or valuation["scope"] != scope:
            raise ValueError("Each daily valuation must match the requested account and date.")
        row = endpoint_coverage(valuation_endpoint(valuation))
        if row["status"] == "available":
            latest = day
            if interval_on:
                if previous is not None:
                    intervals.append(interval_on(previous, valuation, gaps))
                previous = valuation
                gaps = []
        else:
            row["value_cad"] = None
            row["status"] = "gap"
            if interval_on and previous is not None:
                gaps.append(row)
        row["price_snapshot_ids"] = sorted({
            identifier for holding in valuation["holdings"].values() for identifier in holding.get("snapshot_rows", {})
        })
        row["price_file"] = valuation.get("price_file")
        row["cash_evidence"] = {
            currency: {"source": cash["source"], "reconciliation_status": cash["reconciliation_status"],
                       "anchor_date": cash.get("calculation_anchor", {}).get("as_of")}
            for currency, cash in valuation["account_snapshot"]["cash"].items()
        }
        rows.append(row)
    return {
        "scope": scope, "start": start, "end": end, "currency": "CAD", "calendar": "all_calendar_dates",
        "basis": "settled_end_of_day", "activity_coverage": "supplied_exports",
        "latest_supplied_settlement_through_end": latest_settlement, "last_supported_date": latest,
        "status_counts": dict(Counter(row["status"] for row in rows)), "days": rows,
        **({"performance_intervals": intervals} if interval_on else {}),
    }
