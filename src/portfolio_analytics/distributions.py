"""Settled distribution and tax cash, grouped by reported holding and currency."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from portfolio_analytics.ledger import AccountLedger, SourceRow, ZERO


@dataclass(frozen=True)
class CashPosting:
    source: SourceRow
    activity: str
    transaction_date: date
    amount: Decimal


@dataclass(frozen=True)
class DistributionDay:
    settlement_date: date
    association: str
    postings: list[CashPosting]


@dataclass(frozen=True)
class HoldingDistributions:
    symbol: str | None
    posting_currency: str
    distribution_cash: Decimal
    tax_cash: Decimal
    posted_net_cash: Decimal
    days: list[DistributionDay]


def _association(symbol: str | None, distributions: int, taxes: int) -> str:
    if not symbol:
        return "missing_symbol"
    if taxes == 0:
        return "distribution_only"
    if distributions == 0:
        return "unmatched_tax"
    if distributions == taxes == 1:
        return "candidate_pair"
    return "ambiguous"


def distribution_report(ledger: AccountLedger, as_of: date) -> list[HoldingDistributions]:
    """Include each reviewed distribution or tax posting once through the cutoff."""
    by_holding: dict[tuple[str | None, str], dict[date, list[CashPosting]]] = {}
    for source, row in ledger.reviewed_rows():
        if row.event_type not in {"distribution", "tax"} or row.settlement_date > as_of:
            continue
        key = (row.symbol, row.account_currency)
        by_date = by_holding.setdefault(key, {})
        by_date.setdefault(row.settlement_date, []).append(
            CashPosting(source, row.event_type, row.transaction_date, row.settlement_amount)
        )

    holdings = []
    for (symbol, currency), by_date in by_holding.items():
        totals = defaultdict(Decimal)
        days = []
        for settlement_date, postings in sorted(by_date.items()):
            for posting in postings:
                totals[posting.activity] += posting.amount
            taxes = sum(posting.activity == "tax" for posting in postings)
            association = _association(symbol, len(postings) - taxes, taxes)
            days.append(DistributionDay(settlement_date, association, postings))
        distributions = totals.get("distribution", ZERO)
        tax = totals.get("tax", ZERO)
        holdings.append(HoldingDistributions(
            symbol, currency, distributions, tax, distributions + tax, days,
        ))
    return sorted(holdings, key=lambda holding: (holding.posting_currency, holding.symbol or ""))
