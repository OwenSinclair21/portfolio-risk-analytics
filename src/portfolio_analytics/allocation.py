"""Allocation percentages from a single dated CAD valuation."""

from decimal import Decimal


def _denominator(value: Decimal | None, issues: list[str]) -> dict:
    reasons = list(issues)
    if value is not None and value <= 0:
        reasons.append("nonpositive_denominator")
    return {"value_cad": value, "available": value is not None and not reasons, "issues": reasons}


def _percentage(amount: Decimal | None, denominator: dict) -> Decimal | None:
    if amount is None or not denominator["available"]:
        return None
    return amount * 100 / denominator["value_cad"]


def allocation_report(valuation: dict) -> dict:
    """Use the unrounded snapshot amounts, including the snapshot's selected cash sources."""
    snapshot = valuation["account_snapshot"]
    whole = _denominator(snapshot["value_cad"], snapshot["issues"])
    invested = _denominator(valuation.get("holdings_cad", valuation.get("reported_holdings_cad")), valuation["holdings_issues"])
    holdings = []
    for symbol, row in valuation["holdings"].items():
        amount = row["value_cad"]
        holdings.append({
            "symbol": symbol, "value_cad": amount, "source_line": row["source_line"],
            "whole_account_pct": _percentage(amount, whole),
            "invested_securities_pct": _percentage(amount, invested),
        })
    cash = [
        {"currency": currency, **row, "whole_account_pct": _percentage(row["value_cad"], whole)}
        for currency, row in snapshot["cash"].items()
    ]
    return {
        "as_of": valuation["as_of"], "default_measure": "whole_account_pct",
        "valuation_basis": valuation.get("valuation_basis", "broker_reference"),
        "denominators": {
            "whole_account": {**whole, "cash_basis": snapshot["cash_basis"]},
            "invested_securities": invested,
        },
        "holdings": holdings, "cash": cash,
    }
