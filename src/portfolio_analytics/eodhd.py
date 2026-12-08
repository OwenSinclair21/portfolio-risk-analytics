"""Fetch public demo equity closes and replay a dated price snapshot offline."""

import argparse
import csv
from datetime import date, datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from portfolio_analytics.historical_valuation import HistoricalCloses, Listing, read_closes


ROOT = Path("data/prices/eodhd")
ENDPOINT = "https://eodhd.com/api/eod/"
DEMO_LISTINGS = {f"{ticker}.US": Listing("XNAS", ticker, "USD") for ticker in ("AAPL", "AMZN", "TSLA")}
PRICE_FIELDS = ("date", "venue", "ticker", "currency", "close", "price_basis", "source")


def _request(symbol: str, start: date, end: date) -> str:
    if symbol not in DEMO_LISTINGS:
        raise ValueError("Select a supported public demo listing.")
    if start > end:
        raise ValueError("Start date must be on or before end date.")
    query = urlencode({"from": start, "to": end, "period": "d", "order": "a", "fmt": "json"})
    return f"{ENDPOINT}{symbol}?{query}"


def _normalized(payload: bytes, symbol: str, start: date, end: date) -> bytes:
    rows = json.loads(payload, parse_float=Decimal, parse_int=Decimal)
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected daily bars for this inclusive range. No prices were imported.")
    listing = DEMO_LISTINGS[symbol]
    prices = {}
    for n, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            raise ValueError(f"Invalid daily bar {n}.")
        try:
            day = date.fromisoformat(row["date"])
            low, close, high = (row[k] for k in ("low", "close", "high"))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f"Missing raw OHLC or invalid date at bar {n}.") from error
        if day.isoformat() != row["date"] or not start <= day <= end or day in prices:
            raise ValueError(f"Duplicate, noncanonical or out-of-range trading date at bar {n}.")
        if not all(isinstance(v, Decimal) and v.is_finite() for v in (low, close, high)) or not 0 < low <= close <= high:
            raise ValueError(f"Invalid raw close or daily price range at bar {n}.")
        prices[day] = close
    out = StringIO(newline="")
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(PRICE_FIELDS)
    for day, price in sorted(prices.items()):
        writer.writerow((day, listing.venue, listing.ticker, listing.currency, price, "as_traded_close",
                         f"EODHD eod/{symbol} daily close"))
    return out.getvalue().encode("utf-8")


def _snapshot_id(request: str, payload: bytes) -> str:
    return sha256(request.encode("ascii") + b"\x00" + payload).hexdigest()


def _verified_prices(folder: Path) -> tuple[dict, bytes]:
    """Reproduce the normalized CSV from the archived provider bytes."""
    manifest = json.loads((folder / "manifest.json").read_bytes())
    try:
        symbol = manifest["symbol"]
        start, end = (date.fromisoformat(manifest[k]) for k in ("start", "end"))
        request = _request(symbol, start, end)
        payload = (folder / "response.json").read_bytes()
        prices = _normalized(payload, symbol, start, end)
        retrieved = datetime.fromisoformat(manifest["retrieved_utc"])
        valid = (manifest["schema_version"] == 1 and manifest["request"] == request
                 and retrieved.utcoffset() == timezone.utc.utcoffset(None)
                 and manifest["snapshot_id"] == folder.name == _snapshot_id(request, payload)
                 and manifest["response_sha256"] == sha256(payload).hexdigest()
                 and manifest["closes_sha256"] == sha256(prices).hexdigest()
                 and manifest["observations"] == len(prices.splitlines()) - 1
                 and (folder / "closes.csv").read_bytes() == prices)
    except (KeyError, TypeError) as error:
        raise ValueError("Incomplete price snapshot manifest.") from error
    if not valid:
        raise ValueError("Price snapshot failed content verification.")
    return manifest, prices


def verify(folder: Path) -> dict:
    manifest, _ = _verified_prices(folder)
    return manifest


def snapshot_history(mapping: Path, folders: list[Path]) -> HistoricalCloses:
    """Load only verified bytes. Preserve every agreeing source for overlapping dates."""
    history = HistoricalCloses.read(mapping, None)
    for folder in sorted(set(folders), key=lambda p: (p.name, str(p))):
        manifest, payload = _verified_prices(folder)
        identifier = manifest["snapshot_id"]
        history.snapshots[identifier] = manifest
        for key, close in read_closes(folder / "closes.csv", payload).items():
            previous = history.closes.setdefault(key, close)
            if previous.price != close.price:
                day, listing = key
                raise ValueError(f"Conflicting snapshot closes for {listing.ticker} on {day}. Select one revision.")
            history.snapshot_rows.setdefault(key, {})[identifier] = close.source_line
    return history


def sync(root: Path, symbol: str, start: date, end: date) -> Path:
    request = _request(symbol, start, end)
    with urlopen(Request(request + "&api_token=demo", headers={"Accept": "application/json"}), timeout=30) as response:
        payload = response.read()
    prices = _normalized(payload, symbol, start, end)
    identifier = _snapshot_id(request, payload)
    folder = root / identifier
    if folder.exists():
        verify(folder)
        return folder
    root.mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1, "snapshot_id": identifier, "request": request, "symbol": symbol,
        "start": start.isoformat(), "end": end.isoformat(), "retrieved_utc": datetime.now(timezone.utc).isoformat(),
        "observations": len(prices.splitlines()) - 1, "response_sha256": sha256(payload).hexdigest(),
        "closes_sha256": sha256(prices).hexdigest(),
    }
    with TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / identifier
        staged.mkdir()
        (staged / "response.json").write_bytes(payload)
        (staged / "closes.csv").write_bytes(prices)
        (staged / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        verify(staged)
        try:
            staged.rename(folder)
        except OSError:
            if not folder.is_dir():
                raise
            verify(folder)
    return folder


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    download = sub.add_parser("sync", help="Download one public demo stock using the public demo token.")
    download.add_argument("symbol", choices=sorted(DEMO_LISTINGS))
    download.add_argument("--start", required=True, type=date.fromisoformat)
    download.add_argument("--end", required=True, type=date.fromisoformat)
    download.add_argument("--root", type=Path, default=ROOT)
    check = sub.add_parser("verify", help="Validate stored bytes and reproduce the price CSV offline.")
    check.add_argument("folder", type=Path)
    args = parser.parse_args()
    try:
        folder = sync(args.root, args.symbol, args.start, args.end) if args.command == "sync" else args.folder
        result = verify(folder)
        print(json.dumps({**result, "closes_path": str(folder / "closes.csv")}, indent=2))
    except (ValueError, OSError) as error:
        parser.exit(2, f"Price operation failed: {error}\n")


if __name__ == "__main__":
    main()
