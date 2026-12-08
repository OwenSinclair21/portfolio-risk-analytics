from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date
from decimal import Decimal
from io import BytesIO
import json

import pytest

from portfolio_analytics import eodhd
from portfolio_analytics.historical_valuation import HistoricalCloses, Listing


DAY = date(2024, 1, 8)
BAR = {"date": DAY.isoformat(), "low": 99, "close": 100.125, "high": 102, "adjusted_close": 24}


def feed(monkeypatch, rows):
    payload = json.dumps(rows).encode()
    def fetch(request, timeout):
        assert request.full_url.startswith("https://eodhd.com/api/eod/AAPL.US?") and timeout > 0
        return BytesIO(payload)
    monkeypatch.setattr(eodhd, "urlopen", fetch)


def test_cache_replays_exact_close_through_valuation_reader(tmp_path, monkeypatch):
    feed(monkeypatch, [BAR])
    folder = eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    info = eodhd.verify(folder)
    assert info["observations"] == 1 and "token" not in info["request"]
    assert folder == eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    mapping = tmp_path / "map.csv"
    mapping.write_text("broker,broker_symbol,venue,ticker,currency\ndemo,TEST,XNAS,AAPL,USD\n")
    stored = HistoricalCloses.read(mapping, folder / "closes.csv")
    assert stored.closes[DAY, Listing("XNAS", "AAPL", "USD")].price == Decimal("100.125")
    feed(monkeypatch, [{**BAR, "close": 101}])
    revision = eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    assert revision != folder and eodhd.verify(folder) == info
    with (revision / "closes.csv").open() as source:
        assert next(csv.DictReader(source))["close"] == "101"


@pytest.mark.parametrize("rows", [
    [], {"error": "no data"}, [BAR, BAR], [{**BAR, "date": "2024-01-09"}],
    [{**BAR, "close": None}], [{**BAR, "close": True}], [{**BAR, "close": 103}],
    [{k: v for k, v in BAR.items() if k != "close"}], [{**BAR, "low": 0}],
])
def test_bad_bars_leave_no_snapshot(tmp_path, monkeypatch, rows):
    feed(monkeypatch, rows)
    with pytest.raises(ValueError):
        eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    assert not list(tmp_path.iterdir())


def test_private_symbol_never_reaches_network(tmp_path, monkeypatch):
    monkeypatch.setattr(eodhd, "urlopen", lambda *a, **k: pytest.fail("unexpected request"))
    with pytest.raises(ValueError, match="public demo"):
        eodhd.sync(tmp_path, "CUSTOM.TO", DAY, DAY)


def test_concurrent_identical_import_and_corruption_detection(tmp_path, monkeypatch):
    feed(monkeypatch, [BAR])
    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = list(pool.map(lambda _: eodhd.sync(tmp_path, "AAPL.US", DAY, DAY), range(2)))
    assert a == b and list(tmp_path.iterdir()) == [a]
    (a / "closes.csv").write_text("wrong")
    with pytest.raises(ValueError, match="verification"):
        eodhd.verify(a)
    with pytest.raises(ValueError, match="verification"):
        eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
