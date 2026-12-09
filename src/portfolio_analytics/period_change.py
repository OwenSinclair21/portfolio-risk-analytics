"""Explain the CAD change between two settled, end-of-day account snapshots."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from decimal import Decimal

from portfolio_analytics.fx import FxObservation, exact_rate
from portfolio_analytics.ledger import AccountLedger, CURRENCIES, ZERO


def valuation_endpoint(valuation: dict) -> dict:
    snapshot = valuation["account_snapshot"]
    return {
        "as_of": valuation["as_of"], "value_cad": snapshot["value_cad"],
        "positions_source": valuation["positions_source"],
        "valuation_basis": valuation.get("valuation_basis", "broker_reference"),
        "position_exceptions": valuation["position_exceptions"],
        "holdings_cad": valuation.get("holdings_cad", valuation.get("reported_holdings_cad")),
        "cash": snapshot["cash"], "cash_basis": snapshot["cash_basis"],
        "cash_statement": valuation.get("cash_statement"),
        "fx_observation": valuation["fx_observation"], "issues": snapshot["issues"],
    }


def period_change_report(
    ledger: AccountLedger, opening_valuation: dict, closing_valuation: dict,
    *, lookup_usd_cad: Callable[[date], FxObservation | None],
) -> dict:
    scope = asdict(ledger.scope)
    if any(v["scope"] != scope for v in (opening_valuation, closing_valuation)):
        raise ValueError("Both snapshots must belong to this ledger's owner, broker and account.")
    opening, closing = valuation_endpoint(opening_valuation), valuation_endpoint(closing_valuation)
    start, end = opening["as_of"], closing["as_of"]
    if start >= end:
        raise ValueError("The opening snapshot must precede the closing snapshot.")
    issues = [
        f"{label}:{issue}" for label, endpoint in (("opening", opening), ("closing", closing))
        for issue in endpoint["issues"]
    ]
    movements = dict.fromkeys(CURRENCIES, ZERO)
    flow_totals: dict[str, Decimal | None] = {"deposit": ZERO, "withdrawal": ZERO}
    flows = []
    for source, row in ledger.reviewed_rows():
        if not start < row.settlement_date <= end:
            continue
        currency, amount = row.account_currency, row.settlement_amount
        movements[currency] += amount
        if row.event_type in {"buy", "sell", "distribution", "tax"}:
            continue
        if row.event_type not in flow_totals:
            raise ValueError(f"Unclassified period activity at {source.filename}:{source.line}.")
        rate = None
        amount_cad = amount
        if currency == "USD" and amount != ZERO:
            rate = exact_rate(row.settlement_date, lookup_usd_cad)
            amount_cad = amount * rate.cad_per_usd if rate is not None else None
        if amount_cad is None:
            issues.append(f"missing_external_flow_fx:{row.settlement_date}")
            flow_totals[row.event_type] = None
        elif flow_totals[row.event_type] is not None:
            flow_totals[row.event_type] += amount_cad
        flows.append({
            "source": asdict(source), "settlement_date": row.settlement_date, "type": row.event_type,
            "currency": currency, "amount": amount, "amount_cad": amount_cad,
            "fx_observation": asdict(rate) if rate else None,
        })

    cash_check = {}
    for currency, movement in movements.items():
        first, last = opening["cash"][currency], closing["cash"][currency]
        difference = None
        if first["amount"] is not None and last["amount"] is not None:
            difference = first["amount"] + movement - last["amount"]
            if difference != ZERO:
                issues.append(f"period_cash_discrepancy:{currency}")
        cash_check[currency] = {
            "opening_amount": first["amount"], "settled_movement": movement,
            "closing_amount": last["amount"], "expected_minus_closing": difference,
        }
        for label, balance in (("opening", first), ("closing", last)):
            if balance["reconciliation_status"] == "statement_mismatch":
                issues.append(f"{label}:statement_mismatch:{currency}")

    deposits, withdrawals = flow_totals["deposit"], flow_totals["withdrawal"]
    net = deposits + withdrawals if deposits is not None and withdrawals is not None else None
    change = None
    if opening["value_cad"] is not None and closing["value_cad"] is not None:
        change = closing["value_cad"] - opening["value_cad"]
    residual = change - net if change is not None and net is not None else None
    status = "calculated"
    if residual is None:
        status = "incomplete"
    elif issues:
        status = "review_required"
    return {
        "scope": scope, "opening": opening, "closing": closing,
        "flow_basis": "reviewed_settlements_after_opening_through_closing",
        "activity_coverage": "supplied_exports",
        "external_flows": sorted(flows, key=lambda flow: flow["settlement_date"]),
        "deposits_cad": deposits, "withdrawals_signed_cad": withdrawals,
        "net_external_flow_cad": net, "account_value_change_cad": change,
        "change_after_external_flows_cad": residual, "cash_reconciliation": cash_check,
        "investment_gain_loss_cad": residual if not issues else None,
        "status": status,
        "issues": list(dict.fromkeys(issues)),
    }
