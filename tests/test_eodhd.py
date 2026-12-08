from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics import eodhd, fx
from portfolio_analytics.historical_valuation import HistoricalCloses, Listing
from portfolio_analytics.scotia_import import main as import_account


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


def test_multiple_pins_preserve_source_rows_and_reject_conflicting_revisions(tmp_path, monkeypatch):
    mapping = tmp_path / "map.csv"
    mapping.write_text("broker,broker_symbol,venue,ticker,currency\ndemo,TEST,XNAS,AAPL,USD\n")
    feed(monkeypatch, [BAR])
    first = eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    tomorrow = DAY + timedelta(days=1)
    feed(monkeypatch, [BAR, {**BAR, "date": str(tomorrow)}])
    longer = eodhd.sync(tmp_path, "AAPL.US", DAY, tomorrow)
    history = eodhd.snapshot_history(mapping, [longer, first, first])
    _, evidence = history.mark_positions("demo", DAY, {"TEST": Decimal(3)})
    assert evidence["TEST"]["snapshot_rows"] == {first.name: 2, longer.name: 2}
    assert len(history.closes) == 2 and len(history.snapshots) == 2
    feed(monkeypatch, [{**BAR, "close": 101}])
    revised = eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    with pytest.raises(ValueError, match="Conflicting snapshot closes"):
        eodhd.snapshot_history(mapping, [first, revised])
    (longer / "response.json").write_text("[]")
    with pytest.raises(ValueError):
        eodhd.snapshot_history(mapping, [first, longer])


def test_pinned_price_through_account_cli_uses_offline_fx_and_confirmed_split(tmp_path, monkeypatch, capsys):
    first, last = date(2020, 8, 28), date(2020, 8, 31)
    bars = [{**BAR, "date": str(first)}, {**BAR, "date": str(last), "low": 24, "close": 25.03125, "high": 26}]
    feed(monkeypatch, bars)
    snapshot = eodhd.sync(tmp_path, "AAPL.US", first, last)
    monkeypatch.setattr(eodhd, "urlopen", lambda *a, **k: pytest.fail("unexpected network access"))
    rates = {first: Decimal("1.25"), last: Decimal("1.30")}
    monkeypatch.setattr(fx, "download_rates", lambda a, b: rates)
    db = tmp_path / "fx.db"
    fx.sync_rates(db, first, last)
    fixture = Path(__file__).parent / "fixtures" / "public-split"
    monkeypatch.setattr(sys, "argv", [
        "import", str(fixture / "activity.csv"), "--owner", "demo", "--account", "fictional",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0", "--settled-positions", "--assume-zero-opening",
        "--confirmed-splits", str(fixture / "splits.csv"), "--security-map", str(fixture / "listings.csv"),
        "--price-snapshot", str(snapshot), "--as-of", str(last), "--period-start", str(first),
        "--time-weighted-return", "--fx-db", str(db),
    ])
    import_account()
    report = json.loads(capsys.readouterr().out)
    assert Decimal(report["time_weighted_return"]["period_return_pct"]) == 4
    mark = report["valuation"]
    assert mark["holdings"]["DEMO-US"]["snapshot_rows"] == {snapshot.name: 3}
    assert mark["price_snapshots"][snapshot.name]["symbol"] == "AAPL.US"
    assert Decimal(mark["holdings"]["DEMO-US"]["market_value"]) == Decimal("100.125")


def test_two_listings_on_the_same_date_keep_independent_prices(tmp_path, monkeypatch):
    mapping = tmp_path / "map.csv"
    mapping.write_text("broker,broker_symbol,venue,ticker,currency\nother,FIRST,XNAS,AAPL,USD\nother,SECOND,XNAS,AMZN,USD\n")
    feed(monkeypatch, [BAR])
    first = eodhd.sync(tmp_path, "AAPL.US", DAY, DAY)
    monkeypatch.setattr(eodhd, "urlopen", lambda *a, **k: BytesIO(json.dumps([{**BAR, "close": 101}]).encode()))
    second = eodhd.sync(tmp_path, "AMZN.US", DAY, DAY)
    history = eodhd.snapshot_history(mapping, [second, first])
    positions, evidence = history.mark_positions("other", DAY, {"FIRST": Decimal(1), "SECOND": Decimal(2)})
    assert positions["SECOND"].market_value == 202 and positions["FIRST"].market_value == Decimal("100.125")
    assert evidence["SECOND"]["snapshot_rows"] == {second.name: 2}
