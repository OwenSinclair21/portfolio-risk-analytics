"""CAD valuation of one account's dated holdings and settled cash."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from portfolio_analytics.fx import FxObservation, exact_rate
from portfolio_analytics.ledger import CURRENCIES, ZERO, CashSummary, PositionComparison


@dataclass(frozen=True)
class ReportedPosition:
    quantity: Decimal
    source_line: int | None
    currency: str | None = None
    market_value: Decimal | None = None


def value_settled_snapshot(
    as_of: date,
    positions: dict[str, ReportedPosition],
    comparisons: list[PositionComparison],
    cash: dict[str, CashSummary],
    *,
    lookup_usd_cad: Callable[[date], FxObservation | None],
    same_day_observed_cash: dict[str, Decimal],
    reconstructed: bool = False,
    missing_price_reasons: dict[str, str] | None = None,
) -> dict:
    """Value normalized inputs from one account, one cutoff and one settled basis."""
    amounts = [(p.currency, p.market_value) for p in positions.values()]
    amounts.extend((currency, cash[currency].calculated_ending) for currency in CURRENCIES)
    amounts.extend((currency, cash[currency].statement_ending) for currency in CURRENCIES)
    if any(currency not in CURRENCIES and not (reconstructed and currency is None and amount is None)
           for currency, amount in amounts):
        raise ValueError("Expected a reported CAD or USD denomination for each amount.")
    fx_required = any(
        currency == "USD" and amount is not None and amount != ZERO for currency, amount in amounts
    )
    rate = exact_rate(as_of, lookup_usd_cad) if fx_required else None

    def in_cad(amount: Decimal | None, currency: str | None) -> Decimal | None:
        if amount is None or currency == "CAD" or amount == ZERO:
            return amount
        return amount * rate.cad_per_usd if rate is not None else None

    issues = []
    if any(row.status != "match" for row in comparisons):
        issues.append("position_quantities_unreconciled")

    holdings = {}
    priced = []
    for symbol, position in positions.items():
        cad = in_cad(position.market_value, position.currency)
        holdings[symbol] = {**asdict(position), "value_cad": cad}
        if position.market_value is None:
            reason = (missing_price_reasons or {}).get(symbol, "missing_market_value")
            issues.append(f"{reason}:{symbol}")
        elif cad is None and "missing_dated_usd_cad_rate" not in issues:
            issues.append("missing_dated_usd_cad_rate")
        if cad is not None:
            priced.append(cad)
    holdings_cad = sum(priced, ZERO) if len(priced) == len(positions) else None
    holdings_issues = issues.copy()

    cash_rows = {}
    snapshot_rows = {}
    snapshot_issues = issues.copy()
    valued = list(priced)
    for currency in CURRENCIES:
        summary = cash[currency]
        balance = summary.calculated_ending
        cad = in_cad(balance, currency)
        cash_rows[currency] = {
            "calculated_ending": balance, "value_cad": cad, "statement_status": summary.status,
        }
        if cad is not None:
            valued.append(cad)

        reported = summary.statement_ending
        selected = reported if reported is not None else balance
        selected_cad = in_cad(selected, currency)
        source = "statement" if reported is not None else "calculated"
        snapshot_rows[currency] = {
            "amount": selected, "source": source if selected is not None else "unknown",
            "value_cad": selected_cad, "reconciliation_status": summary.status,
        }
        if summary.calculation_anchor:
            cash_rows[currency]["calculation_anchor"] = summary.calculation_anchor
            snapshot_rows[currency]["calculation_anchor"] = summary.calculation_anchor
        for amount, value, problems in (
            (balance, cad, issues), (selected, selected_cad, snapshot_issues),
        ):
            if amount is None:
                problems.append(f"missing_cash_balance:{currency}")
            elif value is None and "missing_dated_usd_cad_rate" not in problems:
                problems.append("missing_dated_usd_cad_rate")
            if amount is not None and currency in same_day_observed_cash:
                if amount != same_day_observed_cash[currency]:
                    problems.append(f"cash_discrepancy:{currency}")
        if summary.status == "statement_mismatch":
            discrepancy = f"cash_discrepancy:{currency}"
            if discrepancy not in issues:
                issues.append(discrepancy)
            if reconstructed and discrepancy not in snapshot_issues:
                snapshot_issues.append(discrepancy)

    subtotal = sum(valued, ZERO) if valued else None
    cash_sources = {row["source"] for row in snapshot_rows.values()}
    if "unknown" in cash_sources:
        cash_basis = "incomplete"
    elif len(cash_sources) == 1:
        cash_basis = next(iter(cash_sources))
    else:
        cash_basis = "statement_and_calculated"
    snapshot_total = None
    if not snapshot_issues:
        snapshot_total = holdings_cad + sum(row["value_cad"] for row in snapshot_rows.values())
    return {
        "as_of": as_of, "valuation_basis": "reconstructed" if reconstructed else "broker_reference",
        "basis": ("settled_units_at_as_traded_close" if reconstructed else "reported_holdings_and_calculated_settled_cash"),
        "holdings": holdings, "cash": cash_rows,
        "fx_required": fx_required, "fx_observation": asdict(rate) if rate else None,
        "holdings_cad": holdings_cad, "holdings_issues": holdings_issues,
        **({} if reconstructed else {"reported_holdings_cad": holdings_cad}),
        "valued_items_subtotal_cad": subtotal,
        "calculated_account_value_cad": None if issues else subtotal,
        "status": "incomplete" if issues else "calculated", "issues": issues,
        "account_snapshot": {
            "value_cad": snapshot_total, "cash_basis": cash_basis, "cash": snapshot_rows,
            "issues": snapshot_issues,
        },
    }
