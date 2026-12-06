"""CAD valuation of one account's dated holdings and settled cash."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal

from portfolio_analytics.fx import FxObservation
from portfolio_analytics.ledger import CURRENCIES, ZERO, CashSummary, PositionComparison


@dataclass(frozen=True)
class ReportedPosition:
    quantity: Decimal
    source_line: int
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
) -> dict:
    """Value normalized inputs from one account, one cutoff and one settled basis."""
    amounts = [(p.currency, p.market_value) for p in positions.values()]
    amounts.extend((currency, cash[currency].calculated_ending) for currency in CURRENCIES)
    if any(currency not in CURRENCIES for currency, _ in amounts):
        raise ValueError("Expected a reported CAD or USD denomination for each amount.")
    fx_required = any(
        currency == "USD" and amount is not None and amount != ZERO for currency, amount in amounts
    )
    rate = lookup_usd_cad(as_of) if fx_required else None
    if rate is not None and (
        rate.observation_date != as_of or not rate.cad_per_usd.is_finite() or rate.cad_per_usd <= 0
    ):
        raise ValueError("Expected a positive CAD-per-USD observation for the snapshot date.")

    def in_cad(amount: Decimal | None, currency: str | None) -> Decimal | None:
        if amount is None or currency == "CAD" or amount == ZERO:
            return amount
        return amount * rate.cad_per_usd if rate is not None else None

    issues = []
    if any(row.status != "match" for row in comparisons):
        issues.append("position_quantities_unreconciled")
    if fx_required and rate is None:
        issues.append("missing_dated_usd_cad_rate")

    holdings = {}
    priced = []
    for symbol, position in positions.items():
        cad = in_cad(position.market_value, position.currency)
        holdings[symbol] = {**asdict(position), "value_cad": cad}
        if position.market_value is None:
            issues.append(f"missing_market_value:{symbol}")
        if cad is not None:
            priced.append(cad)
    holdings_cad = sum(priced, ZERO) if len(priced) == len(positions) else None

    cash_rows = {}
    valued = list(priced)
    for currency in CURRENCIES:
        summary = cash[currency]
        balance = summary.calculated_ending
        cad = in_cad(balance, currency)
        cash_rows[currency] = {
            "calculated_ending": balance, "value_cad": cad, "statement_status": summary.status,
        }
        if balance is None:
            issues.append(f"missing_cash_balance:{currency}")
        elif summary.status == "statement_mismatch" or (
            currency in same_day_observed_cash and same_day_observed_cash[currency] != balance
        ):
            issues.append(f"cash_discrepancy:{currency}")
        if cad is not None:
            valued.append(cad)

    subtotal = sum(valued, ZERO) if valued else None
    return {
        "as_of": as_of, "basis": "reported_holdings_and_calculated_settled_cash",
        "holdings": holdings, "cash": cash_rows,
        "fx_required": fx_required, "fx_observation": asdict(rate) if rate else None,
        "reported_holdings_cad": holdings_cad, "valued_items_subtotal_cad": subtotal,
        "calculated_account_value_cad": None if issues else subtotal,
        "status": "incomplete" if issues else "calculated", "issues": issues,
    }
