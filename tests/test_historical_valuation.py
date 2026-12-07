from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics import fx
from portfolio_analytics.historical_valuation import HistoricalCloses
from portfolio_analytics.scotia_import import main


FIXTURES = Path(__file__).parent / "fixtures"
FIRST, LAST = FIXTURES / "statement", FIXTURES / "period"
MAPPING, PRICES = LAST / "security-map.csv", LAST / "closes.csv"


@pytest.fixture
def run(tmp_path, monkeypatch, capsys):
    def report(*args, prices=PRICES, mapping=MAPPING, day="2024-01-12", files=(), opening=None):
        basis = ["--opening-positions", str(opening)] if opening else ["--assume-zero-opening"]
        monkeypatch.setattr(sys, "argv", [
            "scotia_import", str(FIRST / "transactions.csv"), str(LAST / "activity.csv"), *map(str, files),
            "--owner", "demo", "--account", "tfsa", "--as-of", day, "--settled-positions",
            *basis, "--opening-cash", "CAD=0", "--security-map", str(mapping),
            "--historical-closes", str(prices), "--fx-db", str(tmp_path / "fx.sqlite3"), *map(str, args),
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return report


PERIOD = ("--period-start", "2024-01-08", "--time-weighted-return")
START_CASH = ("--start-cash-statement", FIRST / "cash.csv")


def test_entire_return_without_broker_positions(run):
    report = run(*PERIOD, *START_CASH, "--allocation")
    assert "positions_reconciliation" not in report
    marks = report["historical_valuations"]
    assert [mark["selected_basis"] for mark in marks] == ["reconstructed"] * 3
    assert [Decimal(mark["reconstruction"]["account_snapshot"]["value_cad"]) for mark in marks] == [10000, 10600, 10490]
    mid = marks[1]["reconstruction"]
    assert mid["security_map"] == MAPPING.name and mid["price_file"] == PRICES.name
    holding = mid["holdings"]["FUND-B"]
    assert holding["opening_quantity"] == "0" and holding["settled_quantity_change"] == "40"
    assert holding["close"] == {"price": "181.25", "source": "fictional daily closes", "source_line": 5}
    assert holding["listing"] == {"venue": "XTSE", "ticker": "DEMO-B", "currency": "CAD"}
    assert holding["close_date"] == "2024-01-09" and mid["price_basis"] == "as_traded_close"
    assert mid["account_snapshot"]["cash"]["USD"]["calculation_anchor"]["as_of"] == "2024-01-08"
    assert report["allocation"]["denominators"]["whole_account"]["value_cad"] == "10490"
    twr = report["time_weighted_return"]
    assert all(row["valuation_basis"] == "reconstructed" for row in twr["valuation_coverage"])
    assert round(Decimal(twr["period_return_pct"]), 4) == Decimal("1.8575")
    assert twr["modified_dietz_estimate"] is None


def test_broker_value_wins_even_when_independent_close_differs(run, tmp_path):
    reference = tmp_path / "interim.csv"
    reference.write_text((LAST / "positions-2024-01-09.csv").read_text().replace("CAD,1850", "CAD,1848"))
    result = run(*PERIOD, *START_CASH, "--interim-positions", "2024-01-09", reference,
                 "--start-positions", FIRST / "positions.csv", "--positions-reference", LAST / "positions.csv")
    twr = result["time_weighted_return"]
    assert [mark["valuation_basis"] for mark in twr["valuation_coverage"]] == ["broker_reference"] * 3
    assert twr["subperiods"][0]["closing_value_cad"] == "10598"
    comparison = result["historical_valuations"][1]["reconstruction"]["broker_comparison"]
    assert comparison["holdings"]["FUND-A"]["status"] == "value_difference"
    assert comparison["holdings"]["FUND-A"]["reconstructed_minus_broker_cad"] == "2"
    assert Decimal(comparison["reconstructed_minus_broker_cad"]) == 2


def test_disagreements_are_visible_even_when_the_subtotals_match(run, tmp_path):
    positions = tmp_path / "positions.csv"
    positions.write_text("Symbol,Quantity,Currency,Market value ($)\nFUND-A,8,CAD,1710\nOTHER,2,CAD,7280\n")
    report = run(*PERIOD, *START_CASH, "--positions-reference", positions)
    checked = report["valuation"]["reconstruction"]["broker_comparison"]
    assert Decimal(checked["reconstructed_minus_broker_cad"]) == 0
    assert checked["counts"] == {"quantity_mismatch": 1, "broker_only": 1, "reconstructed_only": 1}
    assert checked["holdings"]["OTHER"]["reconstructed_quantity"] is None
    assert checked["holdings"]["FUND-B"]["broker_value_cad"] is None
    assert report["time_weighted_return"]["period_return_pct"] is None
    assert report["period_change"]["closing"]["issues"] == ["position_quantities_unreconciled"]


def test_an_empty_account_needs_no_prices(run):
    mark = run("--opening-cash", "USD=0", day="2024-01-02")["valuation"]
    assert mark["holdings"] == {} and mark["holdings_cad"] == "0"
    assert mark["account_snapshot"]["value_cad"] == "10000"


def test_reconstructed_interim_accepts_scoped_statement_and_rejects_foreign_one(run, tmp_path):
    args = (*PERIOD, "--interim-cash-statement", "2024-01-09")
    source = LAST / "cash-2024-01-09.csv"
    mid = run(*args, source)["historical_valuations"][1]["reconstruction"]
    assert mid["account_snapshot"]["cash"]["USD"]["source"] == "statement" and mid["cash_statement"]["filename"] == source.name
    foreign = tmp_path / "cash.csv"
    foreign.write_text(source.read_text().replace("demo,scotia_itrade", "different,scotia_itrade"))
    with pytest.raises(SystemExit) as error:
        run(*args, foreign)
    assert error.value.code == 2


@pytest.mark.parametrize(("change", "reason"), [
    ("2024-01-10,XTSE,DEMO-B,CAD", "missing_close"),
    ("2024-01-09,XNYS,DEMO-B,CAD", "missing_close"),
    ("2024-01-09,XTSE,DEMO-B,USD", "missing_close"),
    ("unmapped", "missing_listing_mapping"),
])
def test_missing_exact_observation_keeps_estimate_separate(run, tmp_path, change, reason):
    prices, mapping = tmp_path / "prices.csv", tmp_path / "map.csv"
    prices.write_text(PRICES.read_text().replace("2024-01-09,XTSE,DEMO-B,CAD", change) if change != "unmapped" else PRICES.read_text())
    mapping.write_text(MAPPING.read_text().replace("scotia_itrade,FUND-B", "other_broker,FUND-B") if change == "unmapped" else MAPPING.read_text())
    report = run(*PERIOD, *START_CASH, "--start-positions", FIRST / "positions.csv",
                 "--positions-reference", LAST / "positions.csv", prices=prices, mapping=mapping)
    twr = report["time_weighted_return"]
    mid = twr["valuation_coverage"][1]
    assert mid["status"] == "unusable" and mid["issues"] == [f"{reason}:FUND-B"]
    assert twr["period_return_pct"] is None
    assert round(Decimal(twr["modified_dietz_estimate"]["period_return_pct"]), 4) == Decimal("1.8313")
    assert report["historical_valuations"][1]["reconstruction"]["holdings"]["FUND-B"]["close"] is None


def test_usd_asset_and_cash_use_same_exact_rate_once(run, tmp_path, monkeypatch):
    mapping, prices = tmp_path / "map.csv", tmp_path / "prices.csv"
    mapping.write_text(MAPPING.read_text().replace("XTSE,DEMO-A,CAD", "XNAS,DEMO-A,USD"))
    prices.write_text(PRICES.read_text().replace("XTSE,DEMO-A,CAD", "XNAS,DEMO-A,USD"))
    def value():
        return run("--opening-cash", "USD=100", mapping=mapping, prices=prices)["valuation"]
    assert value()["account_snapshot"]["issues"] == ["missing_dated_usd_cad_rate"]
    day = date(2024, 1, 12)
    monkeypatch.setattr(fx, "download_rates", lambda start, end: {day: Decimal("1.25")})
    fx.sync_rates(tmp_path / "fx.sqlite3", day, day)
    v = value()
    assert v["fx_observation"]["observation_date"] == "2024-01-12"
    assert Decimal(v["holdings"]["FUND-A"]["value_cad"]) == Decimal("2137.50")
    assert Decimal(v["account_snapshot"]["value_cad"]) == Decimal("11042.50")


def test_settlement_cutoff_opening_units_and_sold_out_position(run, tmp_path):
    opening, sale = tmp_path / "opening.csv", tmp_path / "sale.csv"
    opening.write_text("Symbol,Quantity\nFUND-A,2\n")
    header = (LAST / "activity.csv").read_text().splitlines()[0]
    sale.write_text(header + "\nFinal sale,FUND-B,2024-01-08,2024-01-12,CAD,SELL,-40,CAD,178,7120\n")
    first = run("--opening-cash", "USD=0", day="2024-01-09", files=[sale], opening=opening)["valuation"]
    last = run("--opening-cash", "USD=0", files=[sale], opening=opening)["valuation"]
    assert first["holdings"]["FUND-B"]["quantity"] == "40" and "FUND-B" not in last["holdings"]
    assert first["holdings"]["FUND-A"]["quantity"] == "12" and last["holdings"]["FUND-A"]["quantity"] == "11"
    assert first["holdings"]["FUND-A"]["opening_quantity"] == "2" and first["opening_positions_source"] == "opening.csv"


def test_unknown_and_conflicting_cash_are_visible(run):
    unknown = run(*PERIOD)["time_weighted_return"]
    assert unknown["valuation_coverage"][1]["issues"] == ["missing_cash_balance:USD"]
    assert unknown["period_return_pct"] is None and unknown["modified_dietz_estimate"]["period_return_pct"] is None
    conflict = run(*PERIOD, "--opening-cash", "USD=1", "--interim-cash-statement", "2024-01-09",
                   LAST / "cash-2024-01-09.csv")["time_weighted_return"]
    assert "cash_discrepancy:USD" in conflict["valuation_coverage"][1]["issues"]
    assert conflict["period_return_pct"] is None


def test_anchor_rolls_only_post_statement_settlements(run, tmp_path):
    anchor, extra = tmp_path / "opening-cash.csv", tmp_path / "usd.csv"
    anchor.write_text((FIRST / "cash.csv").read_text().replace("USD,0", "USD,25"))
    header = (LAST / "activity.csv").read_text().splitlines()[0]
    extra.write_text(header + "\nBefore anchor,,2024-01-08,2024-01-08,USD,Deposit,0,USD,0,25\n"
                     "After anchor,,2024-01-09,2024-01-09,USD,Deposit,0,USD,0,5\n")
    mid = run(*PERIOD, "--start-cash-statement", anchor, files=[extra])["historical_valuations"][1]["reconstruction"]
    usd = mid["account_snapshot"]["cash"]["USD"]
    assert usd["source"] == "calculated" and usd["amount"] == "30"
    assert usd["calculation_anchor"]["settled_movement"] == "5"


@pytest.mark.parametrize(("old", "new"), [
    ("as_traded_close", "adjusted_close"), ("180,", "NaN,"), ("180,", "-2,"),
    ("2024-01-08", "2024-02-31"), ("fictional daily closes", ""),
    ("2024-01-12", "2024-01-08"),
])
def test_invalid_close_files_fail_with_line_evidence(tmp_path, old, new):
    prices = tmp_path / "prices.csv"
    prices.write_text(PRICES.read_text().replace(old, new))
    with pytest.raises(ValueError, match=r"prices.csv line \d+"):
        HistoricalCloses.read(MAPPING, prices)


def test_duplicate_mapping_rejected(tmp_path):
    mapping = tmp_path / "map.csv"
    mapping.write_text(MAPPING.read_text() + MAPPING.read_text().splitlines()[1] + "\n")
    with pytest.raises(ValueError, match="ambiguous listing"):
        HistoricalCloses.read(mapping, PRICES)
