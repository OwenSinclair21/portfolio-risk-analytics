from datetime import date
from decimal import Decimal
from io import BytesIO
import json
import sqlite3

import pytest

from portfolio_analytics import fx


def mock_observations(monkeypatch, rows):
    def respond(request, timeout):
        assert request.full_url.startswith(fx.SOURCE + "?start_date=")
        return BytesIO(json.dumps({
            "seriesDetail": {fx.SERIES: {}},
            "observations": [{"d": day, fx.SERIES: {"v": rate}} for day, rate in rows],
        }).encode())
    monkeypatch.setattr(fx, "urlopen", respond)


def test_history_replay_revision_and_exact_date_lookup(tmp_path, monkeypatch):
    db = tmp_path / "rate data.sqlite3"
    friday, monday = date(2024, 1, 5), date(2024, 1, 8)
    rows = [("2024-01-05", "1.3201"), ("2024-01-08", "1.3100")]
    mock_observations(monkeypatch, rows)
    assert fx.sync_rates(db, friday, monday) == (2, 2)
    first = fx.lookup_rate(db, friday)
    assert first.cad_per_usd == Decimal("1.3201")
    assert (first.observation_date, first.series, first.source) == (friday, fx.SERIES, fx.SOURCE)
    assert fx.sync_rates(db, friday, monday) == (2, 0)
    assert fx.lookup_rate(db, friday) == first
    assert fx.lookup_rate(db, date(2024, 1, 6)) is None
    mock_observations(monkeypatch, [("2024-01-05", "1.3202")])
    assert fx.sync_rates(db, friday, friday) == (1, 1)
    assert fx.lookup_rate(db, friday).cad_per_usd == Decimal("1.3202")
    with sqlite3.connect(db) as connection:
        assert connection.execute("SELECT count(*) FROM usd_cad_rates").fetchone() == (3,)


@pytest.mark.parametrize("bad_row", [
    ("2024-01-05", "1.1"), ("2024-01-09", "1.1"), ("2024-01-08", "NaN"),
    ("2024-01-08", "-1"), ("2024-01-08", None),
])
def test_invalid_batch_cannot_partially_update_cache(tmp_path, monkeypatch, bad_row):
    db = tmp_path / "fx.db"
    day = date(2024, 1, 5)
    mock_observations(monkeypatch, [("2024-01-05", "1.2")])
    fx.sync_rates(db, day, day)
    mock_observations(monkeypatch, [("2024-01-05", "1.3"), bad_row])
    with pytest.raises(ValueError):
        fx.sync_rates(db, day, date(2024, 1, 8))
    assert fx.lookup_rate(db, day).cad_per_usd == Decimal("1.2")


def test_empty_publication_day_and_missing_store(tmp_path, monkeypatch):
    db = tmp_path / "fx.db"
    day = date(2024, 1, 7)
    assert fx.lookup_rate(db, day) is None
    assert not db.exists()
    mock_observations(monkeypatch, [])
    assert fx.sync_rates(db, day, day) == (0, 0)
    assert fx.lookup_rate(db, day) is None
