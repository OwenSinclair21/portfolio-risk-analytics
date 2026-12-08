"""Explicit account confirmations for share splits taking effect before trading opens."""

import csv
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from io import StringIO
from pathlib import Path

from portfolio_analytics.ledger import AccountScope, SourceRow


@dataclass(frozen=True)
class ConfirmedSplit:
    scope: AccountScope
    symbol: str
    effective_date: date
    new_units: int
    old_units: int
    cash_in_lieu: str
    evidence: str
    source: SourceRow

    def __post_init__(self):
        if not self.symbol.strip() or not self.evidence.strip():
            raise ValueError("A split needs a broker symbol and a source reference.")
        if (type(self.new_units) is not int or type(self.old_units) is not int
                or min(self.new_units, self.old_units) < 1 or self.new_units == self.old_units):
            raise ValueError("A split needs a positive, non-unit ratio of new shares to old shares.")
        if self.cash_in_lieu not in {"none", "reported", "unknown"}:
            raise ValueError("Specify none, reported or unknown for cash_in_lieu.")


def read_confirmations(path: Path) -> list[ConfirmedSplit]:
    payload = path.read_bytes()
    digest = sha256(payload).hexdigest()
    reader = csv.DictReader(StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    expected = "owner broker account symbol effective_date new_units old_units cash_in_lieu evidence".split()
    events = []
    try:
        if sorted(reader.fieldnames or []) != sorted(expected):
            raise ValueError(f"Expected split columns {', '.join(expected)}.")
        for row in reader:
            if None in row or any(not (v or "").strip() for v in row.values()):
                raise ValueError("All split confirmation fields are required.")
            row = {k: v.strip() for k, v in row.items()}
            day = date.fromisoformat(row["effective_date"])
            if day.isoformat() != row["effective_date"]:
                raise ValueError("Use YYYY-MM-DD for the first post-split trading date.")
            events.append(ConfirmedSplit(
                AccountScope(row["owner"], row["broker"], row["account"]), row["symbol"], day,
                int(row["new_units"]), int(row["old_units"]), row["cash_in_lieu"], row["evidence"],
                SourceRow(digest, path.name, reader.line_num),
            ))
    except (csv.Error, ValueError) as error:
        raise ValueError(f"Split confirmation line {reader.line_num}: {error}") from error
    return events
