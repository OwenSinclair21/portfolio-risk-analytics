"""Value settled units using explicit listing identities and dated, as-traded closes."""

from collections import Counter
from collections.abc import Callable, Iterator
import csv
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from io import StringIO
from pathlib import Path

from portfolio_analytics.fx import FxObservation
from portfolio_analytics.ledger import AccountLedger, CashSummary, CURRENCIES, ZERO
from portfolio_analytics.valuation import ReportedPosition, value_settled_snapshot


@dataclass(frozen=True)
class Listing:
    venue: str
    ticker: str
    currency: str


@dataclass(frozen=True)
class Close:
    price: Decimal
    source: str
    source_line: int


def _rows(path: Path, columns: str, content: bytes | None = None) -> Iterator[tuple[int, dict[str, str]]]:
    source = (path.open(encoding="utf-8-sig", newline="") if content is None
              else StringIO(content.decode("utf-8-sig"), newline=""))
    with source as file:
        reader = csv.DictReader(file, strict=True)
        expected = columns.split()
        try:
            if sorted(reader.fieldnames or []) != sorted(expected):
                raise ValueError(f"{path.name}: expected columns {', '.join(expected)}.")
            for row in reader:
                if None in row or any(not (value or "").strip() for value in row.values()):
                    raise ValueError(f"{path.name} line {reader.line_num}: expected all fields.")
                yield reader.line_num, {key: value.strip() for key, value in row.items()}
        except csv.Error as error:
            raise ValueError(f"{path.name} line {reader.line_num}: {error}") from error


def _listing(row: dict, location: str) -> Listing:
    if row["currency"] not in CURRENCIES:
        raise ValueError(f"{location}: expected CAD or USD listing currency.")
    return Listing(row["venue"], row["ticker"], row["currency"])


def read_closes(path: Path, content: bytes | None = None) -> dict[tuple[date, Listing], Close]:
    closes = {}
    for line, row in _rows(path, "date venue ticker currency close price_basis source", content):
        location = f"{path.name} line {line}"
        if row["price_basis"] != "as_traded_close":
            raise ValueError(f"{location}: expected as_traded_close pricing.")
        try:
            day = date.fromisoformat(row["date"])
            price = Decimal(row["close"])
        except (ValueError, InvalidOperation) as error:
            raise ValueError(f"{location}: invalid date or close.") from error
        if day.isoformat() != row["date"] or not price.is_finite() or price <= 0:
            raise ValueError(f"{location}: expected YYYY-MM-DD and a positive finite close.")
        key = (day, _listing(row, location))
        if key in closes:
            raise ValueError(f"{location}: duplicate close for this listing and date.")
        closes[key] = Close(price, row["source"], line)
    return closes


@dataclass
class HistoricalCloses:
    mappings: dict[tuple[str, str], Listing]
    closes: dict[tuple[date, Listing], Close]
    mapping_file: str | None
    price_file: str | None
    snapshots: dict[str, dict] = field(default_factory=dict)
    snapshot_rows: dict[tuple[date, Listing], dict[str, int]] = field(default_factory=dict)

    @classmethod
    def read(cls, mapping_path: Path, price_path: Path | None) -> "HistoricalCloses":
        mappings = {}
        for line, row in _rows(mapping_path, "broker broker_symbol venue ticker currency"):
            location = f"{mapping_path.name} line {line}"
            key = (row["broker"], row["broker_symbol"])
            if key in mappings:
                raise ValueError(f"{location}: ambiguous listing for broker symbol.")
            mappings[key] = _listing(row, location)

        return cls(mappings, read_closes(price_path) if price_path else {}, mapping_path.name,
                   price_path.name if price_path else None)

    def mark_positions(self, broker: str, day: date, quantities: dict[str, Decimal]):
        positions = {}
        evidence = {}
        for symbol, units in sorted(quantities.items()):
            if not units:
                continue
            listing = self.mappings.get((broker, symbol))
            close = self.closes.get((day, listing)) if listing else None
            positions[symbol] = ReportedPosition(
                units, close.source_line if close else None, listing.currency if listing else None,
                units * close.price if close else None,
            )
            evidence[symbol] = {
                "listing": asdict(listing) if listing else None,
                "close": asdict(close) if close else None,
                "close_date": day if close else None,
                "issue": None if close else ("missing_close" if listing else "missing_listing_mapping"),
            }
            if (day, listing) in self.snapshot_rows:
                evidence[symbol]["snapshot_rows"] = self.snapshot_rows[day, listing]
        return positions, evidence


def reconstruct_settled_snapshot(
    ledger: AccountLedger, as_of: date, history: HistoricalCloses, opening_positions: dict[str, Decimal],
    cash: dict[str, CashSummary], *, opening_source: str | None,
    lookup_usd_cad: Callable[[date], FxObservation | None], observed_cash: dict[str, Decimal],
) -> dict:
    roll = ledger.position_rollforward(as_of, opening=opening_positions, settled=True)
    positions, evidence = history.mark_positions(ledger.scope.broker, as_of, roll.quantities)
    value = value_settled_snapshot(
        as_of, positions, [], cash, lookup_usd_cad=lookup_usd_cad,
        same_day_observed_cash=observed_cash, reconstructed=True,
        missing_price_reasons={symbol: row["issue"] for symbol, row in evidence.items() if row["issue"]},
    )
    value.update(
        scope=asdict(ledger.scope), positions_source="reviewed_settled_ledger", position_exceptions=[],
        opening_positions_source=opening_source, security_map=history.mapping_file, price_file=history.price_file,
        opening_basis="provided_positions" if opening_source else "assumed_zero", price_basis="as_traded_close",
    )
    for symbol, row in value["holdings"].items():
        opening = opening_positions.get(symbol, ZERO)
        row.update(evidence[symbol], opening_quantity=opening, settled_quantity_change=roll.traded.get(symbol, ZERO))
        if symbol in roll.split_changes:
            row["split_quantity_change"] = roll.split_changes[symbol]
    if roll.split_events:
        value["confirmed_splits"] = roll.split_events
    if history.snapshots:
        value["price_snapshots"] = history.snapshots
    return value


def compare_holdings(reconstructed: dict, broker: dict) -> dict:
    """Compare securities only. Both snapshots draw cash from the same accounting ledger."""
    if reconstructed["scope"] != broker["scope"] or reconstructed["as_of"] != broker["as_of"]:
        raise ValueError("Holdings comparisons require the same account and date.")
    left, right = reconstructed["holdings"], broker["holdings"]
    rows = {}
    for symbol in sorted(left.keys() | right.keys()):
        a, b = left.get(symbol), right.get(symbol)
        av, bv = a["value_cad"] if a else None, b["value_cad"] if b else None
        delta = av - bv if av is not None and bv is not None else None
        if a is None or b is None:
            status = "broker_only" if a is None else "reconstructed_only"
        elif a["quantity"] != b["quantity"]:
            status = "quantity_mismatch"
        elif delta is None:
            status = "missing_value"
        else:
            status = "match" if delta == 0 else "value_difference"
        rows[symbol] = {
            "status": status, "reconstructed_quantity": a["quantity"] if a else None,
            "broker_quantity": b["quantity"] if b else None, "broker_source_line": b["source_line"] if b else None,
            "reconstructed_value_cad": av, "broker_value_cad": bv, "reconstructed_minus_broker_cad": delta,
        }
    a_total, b_total = reconstructed["holdings_cad"], broker["holdings_cad"]
    return {
        "broker_positions_source": broker["positions_source"], "holdings": rows,
        "counts": dict(Counter(row["status"] for row in rows.values())),
        "reconstructed_minus_broker_cad": a_total - b_total if None not in (a_total, b_total) else None,
    }
