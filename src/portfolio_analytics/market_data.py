"""Download and validate a development snapshot of Canadian ETF prices."""

import json
from datetime import datetime, timezone
from importlib.metadata import version
from pathlib import Path

import exchange_calendars as xcals
import pandas as pd
import yfinance as yf

from portfolio_analytics.prices import validate_prices


SYMBOLS = ("VFV.TO", "XIC.TO", "XEF.TO", "XEC.TO", "XBB.TO")
START = "2014-01-01"
END_EXCLUSIVE = "2023-01-01"
SNAPSHOT_ROOT = Path("data/snapshots")


def expected_sessions(start: str, end_exclusive: str) -> pd.DatetimeIndex:
    """Return Toronto trading dates in the half-open interval [start, end)."""
    calendar = xcals.get_calendar("XTSE")
    last_day = pd.Timestamp(end_exclusive) - pd.Timedelta(days=1)
    return calendar.sessions_in_range(start, last_day).tz_localize(None)


def fetch_adjusted_prices(
    symbol: str, sessions: pd.DatetimeIndex
) -> pd.Series:
    """Retrieve one CAD adjusted-close series and check its full coverage."""
    ticker = yf.Ticker(symbol)
    history = ticker.history(
        start=START,
        end=END_EXCLUSIVE,
        interval="1d",
        auto_adjust=False,
        actions=False,
        keepna=True,
        repair=False,
        timeout=30,
    )
    if history.empty or "Adj Close" not in history:
        raise ValueError(f"{symbol}: provider returned no adjusted-close history.")

    metadata = ticker.get_history_metadata()
    if metadata.get("symbol") != symbol or metadata.get("currency") != "CAD":
        raise ValueError(
            f"{symbol}: unexpected provider metadata. "
            f"Symbol={metadata.get('symbol')}, currency={metadata.get('currency')}."
        )

    prices = history["Adj Close"].rename(symbol)
    # Retain the exchange-local calendar date for each daily observation.
    prices.index = prices.index.tz_localize(None).normalize()

    try:
        validate_prices(prices.to_frame(), sessions)
    except ValueError as error:
        raise ValueError(f"{symbol}: {error}") from error

    return prices


def download_snapshot() -> Path:
    sessions = expected_sessions(START, END_EXCLUSIVE)
    series = []
    for symbol in SYMBOLS:
        print(f"Fetching {symbol} ...", flush=True)
        series.append(fetch_adjusted_prices(symbol, sessions))

    prices = pd.concat(series, axis=1)
    validate_prices(prices, sessions)

    retrieved = datetime.now(timezone.utc)
    folder = SNAPSHOT_ROOT / retrieved.strftime("%Y%m%dT%H%M%S%fZ")
    folder.mkdir(parents=True)
    prices.to_csv(folder / "adjusted_close.csv", index_label="date")

    manifest = {
        "source": "Yahoo Finance via yfinance",
        "retrieved_utc": retrieved.isoformat(),
        "symbols": list(SYMBOLS),
        "currency": "CAD",
        "field": "Adj Close",
        "calendar": "XTSE",
        "start": START,
        "end_exclusive": END_EXCLUSIVE,
        "first_session": str(sessions[0].date()),
        "last_session": str(sessions[-1].date()),
        "session_count": len(sessions),
        "packages": {
            name: version(name)
            for name in ("yfinance", "exchange-calendars", "pandas", "numpy")
        },
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    return folder


if __name__ == "__main__":
    saved = download_snapshot()
    print(f"Validated snapshot saved to {saved}")