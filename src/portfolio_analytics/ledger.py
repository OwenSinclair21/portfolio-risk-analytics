"""Account-scoped import, reconciliation and cash accounting for normalized transactions."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import Protocol, TYPE_CHECKING

if TYPE_CHECKING:
    from portfolio_analytics.splits import ConfirmedSplit
    from portfolio_analytics.statements import CashStatement


CURRENCIES = ("CAD", "USD")
ZERO = Decimal(0)


@dataclass(frozen=True)
class Transaction:
    """Normalized event. account_currency denominates the signed cash posting."""

    event_type: str
    symbol: str | None
    transaction_date: date
    settlement_date: date
    account_currency: str
    price_currency: str
    quantity: Decimal
    unit_price: Decimal
    settlement_amount: Decimal
    description: str = field(compare=False)
    source_line: int = field(compare=False)


@dataclass(frozen=True)
class CashSummary:
    reported_net_movement: Decimal | None
    calculated_ending: Decimal | None
    statement_ending: Decimal | None
    difference: Decimal | None
    status: str
    movement_by_activity: dict[str, Decimal] = field(default_factory=dict)
    net_deposits: Decimal | None = None
    calculation_anchor: dict | None = None


@dataclass(frozen=True)
class PositionComparison:
    symbol: str
    calculated_quantity: Decimal | None
    reference_quantity: Decimal | None
    difference: Decimal
    status: str


@dataclass(frozen=True)
class AccountScope:
    owner: str
    broker: str
    account: str

    def __post_init__(self) -> None:
        if not all(value.strip() for value in (self.owner, self.broker, self.account)):
            raise ValueError("Owner, broker, and account are required.")


class TransactionAdapter(Protocol):
    broker: str

    def parse(self, payload: bytes) -> list[Transaction]: ...


@dataclass(frozen=True)
class SourceRow:
    file_digest: str
    filename: str
    line: int


class SplitReviewRequired(ValueError):
    """The supplied evidence cannot determine the post-split position."""


@dataclass
class PositionRollforward:
    quantities: dict[str, Decimal]
    traded: dict[str, Decimal]
    split_changes: dict[str, Decimal]
    split_events: list[dict]


@dataclass(frozen=True)
class TradeSettlement:
    source: SourceRow
    event_type: str
    symbol: str | None
    transaction_date: date
    settlement_date: date
    quantity: Decimal
    unit_price: Decimal
    price_currency: str
    signed_principal: Decimal
    settlement_currency: str
    settlement_amount: Decimal
    settlement_minus_principal: Decimal | None
    implied_settlement_per_price_currency: Decimal | None


class AccountLedger:
    """One account per instance. The caller supplies the file's account context."""

    def __init__(self, scope: AccountScope) -> None:
        self._scope = scope
        self._batches: dict[str, tuple[str, tuple[Transaction, ...]]] = {}
        self._review: dict[SourceRow, bool] = {}
        self._splits: dict[tuple[str, date], ConfirmedSplit] = {}

    @property
    def scope(self) -> AccountScope:
        return self._scope

    def import_export(self, path: Path, scope: AccountScope, adapter: TransactionAdapter) -> int:
        if scope != self.scope or adapter.broker != scope.broker:
            raise ValueError("Import owner, broker and account must match the ledger.")
        payload = path.read_bytes()
        digest = sha256(payload).hexdigest()
        if digest in self._batches:
            return 0
        rows = tuple(adapter.parse(payload))
        if not rows or len({row.source_line for row in rows}) != len(rows):
            raise ValueError("The adapter must return transactions with distinct source lines.")
        for row in rows:
            if row.account_currency not in CURRENCIES:
                raise ValueError("Unsupported cash posting currency.")
            if not all(value.is_finite() for value in (row.quantity, row.unit_price, row.settlement_amount)):
                raise ValueError("Normalized quantities, prices and cash postings must be finite.")
        self._batches[digest] = (path.name, rows)
        self._review.clear()
        return len(rows)

    @property
    def transactions(self) -> tuple[Transaction, ...]:
        """All imported source transactions, including reviewed repeats, for audit."""
        return tuple(row for _, batch in self._batches.values() for row in batch)

    def overlap_groups(self) -> dict[Transaction, list[SourceRow]]:
        groups = defaultdict(list)
        for digest, (name, batch) in self._batches.items():
            for row in batch:
                groups[row].append(SourceRow(digest, name, row.source_line))
        return {event: sources for event, sources in groups.items() if len(sources) > 1}

    @property
    def duplicate_candidate_groups(self) -> int:
        return len(self.overlap_groups())

    def resolve_overlaps(
        self, scope: AccountScope, *, keep: set[SourceRow], exclude: set[SourceRow],
    ) -> None:
        """Apply a complete review for exactly this account and current batch set."""
        if scope != self.scope:
            raise ValueError("Review owner, broker and account must match the ledger.")
        groups = self.overlap_groups()
        candidates = {source for sources in groups.values() for source in sources}
        if keep & exclude or (keep | exclude) != candidates:
            raise ValueError("Mark every candidate exactly once as kept or excluded.")
        if any(keep.isdisjoint(sources) for sources in groups.values()):
            raise ValueError("Keep at least one occurrence of each candidate transaction.")
        self._review = {source: source in keep for source in candidates}

    def reviewed_rows(self) -> Iterator[tuple[SourceRow, Transaction]]:
        """Yield source references and retained events for this account's reports."""
        if not self._review and self.duplicate_candidate_groups:
            raise ValueError("Review possible duplicate transactions before calculating totals.")
        for digest, (name, batch) in self._batches.items():
            for row in batch:
                source = SourceRow(digest, name, row.source_line)
                if self._review.get(source, True):
                    yield source, row

    def trade_settlements(self, as_of: date) -> list[TradeSettlement]:
        """Explain the reported cash posting for each reviewed trade settled by as_of."""
        trades = []
        for source, row in self.reviewed_rows():
            if row.event_type not in {"buy", "sell"} or row.settlement_date > as_of:
                continue
            # Positive units bought use cash. Negative units sold release cash.
            signed_principal = -row.quantity * row.unit_price
            difference = None
            implied_rate = None
            if row.price_currency == row.account_currency:
                difference = row.settlement_amount - signed_principal
            else:
                if signed_principal == ZERO:
                    raise ValueError("A cross-currency trade needs nonzero principal to imply a rate.")
                implied_rate = row.settlement_amount / signed_principal
            trades.append(TradeSettlement(
                source=source, event_type=row.event_type, symbol=row.symbol,
                transaction_date=row.transaction_date, settlement_date=row.settlement_date,
                quantity=row.quantity, unit_price=row.unit_price, price_currency=row.price_currency,
                signed_principal=signed_principal, settlement_currency=row.account_currency,
                settlement_amount=row.settlement_amount, settlement_minus_principal=difference,
                implied_settlement_per_price_currency=implied_rate,
            ))
        return trades

    def position_changes(
        self, as_of: date, *, settled: bool = False,
    ) -> dict[str, Decimal]:
        """Return net traded units by raw symbol through the inclusive cutoff."""
        changes = defaultdict(Decimal)
        for _, row in self.reviewed_rows():
            effective_date = row.settlement_date if settled else row.transaction_date
            if row.symbol and row.quantity and effective_date <= as_of:
                changes[row.symbol] += row.quantity
        return dict(changes)

    def position_quantities(
        self, as_of: date, *, opening: dict[str, Decimal], settled: bool,
    ) -> dict[str, Decimal]:
        return self.position_rollforward(as_of, opening=opening, settled=settled).quantities

    def add_confirmed_splits(self, events: list["ConfirmedSplit"]) -> None:
        confirmed = self._splits.copy()
        for event in events:
            if event.scope != self.scope:
                raise ValueError("Split owner, broker and account must match the ledger.")
            key = (event.symbol, event.effective_date)
            if key in confirmed and confirmed[key] != event:
                raise ValueError("More than one confirmation for the same symbol and split date.")
            confirmed[key] = event
        self._splits = confirmed

    def position_rollforward(self, as_of: date, *, opening: dict[str, Decimal], settled: bool) -> PositionRollforward:
        traded = self.position_changes(as_of, settled=settled)
        quantities = opening.copy()
        for symbol, change in traded.items():
            quantities[symbol] = quantities.get(symbol, ZERO) + change
        result = PositionRollforward(quantities, traded, {}, [])
        events = sorted((e for e in self._splits.values() if e.effective_date <= as_of),
                        key=lambda e: (e.effective_date, e.symbol))
        if not events:
            return result
        if not settled:
            raise ValueError("Confirmed splits require the settled position basis.")
        trades = defaultdict(list)
        for _, row in self.reviewed_rows():
            if row.symbol and row.quantity:
                trades[row.symbol].append(row)
        for event in events:
            symbol, day = event.symbol, event.effective_date
            prior = opening.get(symbol, ZERO) + result.split_changes.get(symbol, ZERO)
            source_label = f"{symbol} on {day} ({event.source.filename} line {event.source.line})"
            for row in trades[symbol]:
                if row.transaction_date < day <= row.settlement_date:
                    raise SplitReviewRequired(f"Trade unsettled across split for {source_label}.")
                if row.settlement_date < day:
                    prior += row.quantity
            if event.cash_in_lieu != "none":
                raise SplitReviewRequired(f"Cash in lieu requires review for {source_label}.")
            after, remainder = divmod(int(prior) * event.new_units, event.old_units)
            if prior != int(prior) or remainder:
                raise SplitReviewRequired(f"Fractional split units require review for {source_label}.")
            change = Decimal(after) - prior
            result.split_changes[symbol] = result.split_changes.get(symbol, ZERO) + change
            if change:
                quantities[symbol] = quantities.get(symbol, ZERO) + change
            result.split_events.append({**asdict(event), "before_units": prior, "after_units": Decimal(after),
                                        "unit_change": change})
        return result

    def reconcile_positions(
        self,
        reference: dict[str, Decimal],
        as_of: date,
        *,
        opening: dict[str, Decimal],
        settled: bool,
    ) -> list[PositionComparison]:
        """Compare quantities using opening units from before the loaded activity."""
        calculated = self.position_quantities(as_of, opening=opening, settled=settled)

        open_symbols = {symbol for symbol, quantity in calculated.items() if quantity}
        comparisons = []
        for symbol in sorted(open_symbols | reference.keys()):
            actual = calculated.get(symbol)
            expected = reference.get(symbol)
            difference = calculated.get(symbol, ZERO) - reference.get(symbol, ZERO)
            if actual is None:
                status = "reference_only"
            elif expected is None:
                status = "calculated_only"
            else:
                status = "match" if difference == ZERO else "quantity_mismatch"
            comparisons.append(PositionComparison(symbol, actual, expected, difference, status))
        return comparisons

    def cash_summary(
        self,
        as_of: date,
        *,
        opening: dict[str, Decimal] | None = None,
        statement: dict[str, Decimal] | None = None,
        prior_statement: "CashStatement | None" = None,
    ) -> dict[str, CashSummary]:
        """Compare provisional postings with optional settled statement balances.

        Opening balances must precede all loaded activity. Statement balances
        must use the requested cutoff and the same account scope.
        """
        opening = opening or {}
        statement = statement or {}
        if prior_statement and (prior_statement.scope != self.scope or prior_statement.as_of >= as_of):
            raise ValueError("Cash anchor must be an earlier statement for the same account.")
        by_currency = {currency: defaultdict(Decimal) for currency in CURRENCIES}
        since_statement = defaultdict(Decimal)
        for _, row in self.reviewed_rows():
            if row.settlement_date <= as_of:
                by_currency[row.account_currency][row.event_type] += row.settlement_amount
                if prior_statement and row.settlement_date > prior_statement.as_of:
                    since_statement[row.account_currency] += row.settlement_amount

        result = {}
        for currency in CURRENCIES:
            by_activity = dict(by_currency[currency])
            movement = sum(by_activity.values(), ZERO) if by_activity else None
            net_deposits = None
            if by_activity:
                net_deposits = by_activity.get("deposit", ZERO) + by_activity.get("withdrawal", ZERO)
            reported = statement.get(currency)
            calculated = None
            anchor = None
            if currency in opening:
                calculated = opening[currency] + (movement if movement is not None else ZERO)
            elif prior_statement and currency in prior_statement.balances:
                base = prior_statement.balances[currency]
                calculated = base + since_statement[currency]
                anchor = {
                    "as_of": prior_statement.as_of, "amount": base, "filename": prior_statement.filename,
                    "source_line": prior_statement.source_lines[currency], "settled_movement": since_statement[currency],
                }
            difference = None
            status = "statement_only" if reported is not None else "unverified"
            if calculated is not None and reported is not None:
                difference = calculated - reported
                status = "statement_match" if difference == ZERO else "statement_mismatch"
            result[currency] = CashSummary(
                reported_net_movement=movement,
                calculated_ending=calculated,
                statement_ending=reported,
                difference=difference,
                status=status,
                movement_by_activity=by_activity,
                net_deposits=net_deposits,
                calculation_anchor=anchor,
            )
        return result
