"""Read a local transcription of settled statement cash for a single account and date."""

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
import re

from portfolio_analytics.ledger import AccountScope, CURRENCIES


@dataclass(frozen=True)
class CashStatement:
    scope: AccountScope
    as_of: date
    filename: str
    balances: dict[str, Decimal]
    source_lines: dict[str, int]


def read_cash_statement(path: Path, scope: AccountScope, as_of: date) -> CashStatement:
    required = {"owner", "broker", "account", "as_of", "currency", "settled_cash"}
    balances = {}
    lines = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, strict=True)
        try:
            headers = reader.fieldnames or []
            if set(headers) != required or len(headers) != len(required):
                raise ValueError(f"Expected statement columns {', '.join(sorted(required))}.")
            for row in reader:
                if None in row or None in row.values():
                    raise ValueError("Unexpected column count.")
                row = {key: value.strip() for key, value in row.items()}
                if AccountScope(row["owner"], row["broker"], row["account"]) != scope:
                    raise ValueError("Statement owner, broker and account must match the ledger.")
                if row["as_of"] != as_of.isoformat():
                    raise ValueError("Statement date must match the explicit --as-of date.")
                currency = row["currency"]
                if currency not in CURRENCIES or currency in balances:
                    raise ValueError("Expected one entry per supplied CAD or USD balance.")
                if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", row["settled_cash"]):
                    raise ValueError("Use a signed decimal amount. Omit rows with unknown balances.")
                balances[currency] = Decimal(row["settled_cash"])
                lines[currency] = reader.line_num
            if not balances:
                raise ValueError("Expected at least one settled cash balance.")
        except (csv.Error, ValueError) as error:
            raise ValueError(f"Cash statement CSV line {reader.line_num}: {error}") from None
    return CashStatement(scope, as_of, path.name, balances, lines)
