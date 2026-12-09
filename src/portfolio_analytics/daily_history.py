"""Calendar-day settled account values and the most recent supported observation."""

from collections import Counter
from collections.abc import Callable, Iterator
from datetime import date, timedelta

from portfolio_analytics.period_change import valuation_endpoint
from portfolio_analytics.valuation_coverage import endpoint_coverage


def calendar_dates(start: date, end: date) -> Iterator[date]:
    if end < start:
        raise ValueError("History end must be on or after its start.")
    for offset in range((end - start).days + 1):
        yield start + timedelta(days=offset)


def daily_history(start: date, end: date, value_on: Callable[[date], dict], *, scope: dict,
                  latest_settlement: date | None) -> dict:
    rows = []
    latest = None
    for day in calendar_dates(start, end):
        valuation = value_on(day)
        if valuation["as_of"] != day or valuation["scope"] != scope:
            raise ValueError("Each daily valuation must match the requested account and date.")
        row = endpoint_coverage(valuation_endpoint(valuation))
        if row["status"] == "available":
            latest = day
        else:
            row["value_cad"] = None
            row["status"] = "gap"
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
    }
