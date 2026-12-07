"""Local cache of published Bank of Canada daily CAD-per-USD observations."""

import argparse
from collections.abc import Callable
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sqlite3
from urllib.parse import urlencode
from urllib.request import Request, urlopen


SERIES = "FXUSDCAD"
SOURCE = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json"
DEFAULT_DB = Path("data/fx/bank-of-canada.sqlite3")


@dataclass(frozen=True)
class FxObservation:
    observation_date: date
    cad_per_usd: Decimal
    retrieved_utc: str
    series: str = SERIES
    source: str = SOURCE


def exact_rate(day: date, lookup: Callable[[date], FxObservation | None]) -> FxObservation | None:
    rate = lookup(day)
    if rate is not None and (
        rate.observation_date != day or not rate.cad_per_usd.is_finite() or rate.cad_per_usd <= 0
    ):
        raise ValueError(f"Expected a positive CAD-per-USD observation for {day}.")
    return rate


def download_rates(start: date, end: date) -> dict[date, Decimal]:
    if end < start:
        raise ValueError("End date precedes start date.")
    query = urlencode({"start_date": start.isoformat(), "end_date": end.isoformat()})
    request = Request(f"{SOURCE}?{query}", headers={"Accept": "application/json"})
    with urlopen(request, timeout=30) as response:
        payload = json.load(response)
    rates = {}
    try:
        if SERIES not in payload["seriesDetail"] or not isinstance(payload["observations"], list):
            raise ValueError("Unexpected FX series or observations.")
        for row in payload["observations"]:
            day = date.fromisoformat(row["d"])
            rate = Decimal(row[SERIES]["v"])
            if day in rates or not start <= day <= end:
                raise ValueError("Duplicate or out-of-range FX date.")
            if not rate.is_finite() or rate <= 0:
                raise ValueError("Expected a positive finite CAD-per-USD rate.")
            rates[day] = rate
    except (KeyError, TypeError, InvalidOperation) as error:
        raise ValueError("Invalid Bank of Canada observations.") from error
    return rates


def sync_rates(db: Path, start: date, end: date) -> tuple[int, int]:
    """Validate one inclusive range and store new or revised observations atomically."""
    rates = download_rates(start, end)
    retrieved = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    db.parent.mkdir(parents=True, exist_ok=True)
    changes = 0
    with closing(sqlite3.connect(db)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS usd_cad_rates (
                observation_date TEXT NOT NULL,
                retrieved_utc TEXT NOT NULL,
                cad_per_usd TEXT NOT NULL,
                PRIMARY KEY (observation_date, retrieved_utc)
            )
        """)
        for day, rate in rates.items():
            previous = connection.execute(
                "SELECT cad_per_usd FROM usd_cad_rates WHERE observation_date = ? "
                "ORDER BY retrieved_utc DESC LIMIT 1", (day.isoformat(),),
            ).fetchone()
            if previous is None or Decimal(previous[0]) != rate:
                connection.execute("INSERT INTO usd_cad_rates VALUES (?, ?, ?)",
                                   (day.isoformat(), retrieved, str(rate)))
                changes += 1
    return len(rates), changes


def lookup_rate(db: Path, day: date) -> FxObservation | None:
    """Latest stored revision for this exact observation date."""
    if not db.exists():
        return None
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute(
            "SELECT cad_per_usd, retrieved_utc FROM usd_cad_rates WHERE observation_date = ? "
            "ORDER BY retrieved_utc DESC LIMIT 1", (day.isoformat(),),
        ).fetchone()
    return FxObservation(day, Decimal(row[0]), row[1]) if row else None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="Import a date or inclusive date range")
    sync.add_argument("--start", required=True, type=date.fromisoformat)
    sync.add_argument("--end", type=date.fromisoformat, help="Defaults to the start date")
    show = commands.add_parser("show", help="Look up an exact observation date offline")
    show.add_argument("date", type=date.fromisoformat)
    args = parser.parse_args()
    try:
        if args.command == "sync":
            count, changed = sync_rates(args.db, args.start, args.end or args.start)
            print(f"{count} observations returned, {changed} new or revised.")
        else:
            observation = lookup_rate(args.db, args.date)
            if observation is None:
                parser.exit(1, f"No stored {SERIES} observation for {args.date}.\n")
            print(json.dumps(asdict(observation), default=str, indent=2))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f"FX operation failed: {error}\n")


if __name__ == "__main__":
    main()
