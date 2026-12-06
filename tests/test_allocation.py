from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics import fx
from portfolio_analytics.scotia_import import main


SAMPLE = Path(__file__).parent / "fixtures" / "statement"


@pytest.fixture
def allocate(tmp_path, monkeypatch, capsys):
    def run(*options, positions=None, transactions=None):
        reference = SAMPLE / "positions.csv"
        if positions is not None:
            reference = tmp_path / "positions.csv"
            reference.write_text("Symbol,Quantity,Currency,Market value ($)\n" + positions)
        monkeypatch.setattr(sys, "argv", [
            "scotia_import", str(transactions or SAMPLE / "transactions.csv"),
            "--account", "tfsa", "--owner", "demo", "--as-of", "2024-01-08",
            "--assume-zero-opening", "--settled-positions", "--positions-reference", str(reference),
            "--allocation", "--fx-db", str(tmp_path / "no-rates.sqlite3"), *options,
        ])
        main()
        return json.loads(capsys.readouterr().out)["allocation"]
    return run


def test_complete_statement_snapshot_uses_both_denominators(allocate):
    result = allocate("--opening-cash", "CAD=0", "--cash-statement", str(SAMPLE / "cash.csv"))
    assert result["default_measure"] == "whole_account_pct" and result["as_of"] == "2024-01-08"
    assert result["denominators"] == {
        "whole_account": {"available": True, "issues": [], "value_cad": "10000", "cash_basis": "statement"},
        "invested_securities": {"available": True, "issues": [], "value_cad": "9000"},
    }
    first, second = result["holdings"]
    assert first == {"symbol": "FUND-A", "source_line": 2, "value_cad": "1800",
                     "whole_account_pct": "18", "invested_securities_pct": "20"}
    assert second["whole_account_pct"] == "72" and second["invested_securities_pct"] == "80"
    cad, usd = result["cash"]
    assert cad["whole_account_pct"] == "10" and usd["whole_account_pct"] == "0"
    assert usd["reconciliation_status"] == "statement_only"
    assert all("invested_securities_pct" not in row for row in result["cash"])


@pytest.mark.parametrize(("options", "reason"), [
    ([], "missing_cash_balance:USD"), (["--opening-cash", "USD=3"], "missing_dated_usd_cad_rate"),
])
def test_cash_gaps_only_block_whole_account_weights(allocate, options, reason):
    result = allocate("--opening-cash", "CAD=0", *options)
    assert result["denominators"]["whole_account"]["issues"] == [reason]
    assert result["denominators"]["whole_account"]["value_cad"] is None
    assert all(row["whole_account_pct"] is None for row in result["holdings"] + result["cash"])
    assert sum(Decimal(row["invested_securities_pct"]) for row in result["holdings"]) == 100


@pytest.mark.parametrize(("positions", "reason"), [
    ("FUND-A,10,CAD,1800\nFUND-B,40,USD,7200", "missing_dated_usd_cad_rate"),
    ("FUND-A,10,CAD,\nFUND-B,40,CAD,7200", "missing_market_value:FUND-A"),
    ("FUND-A,10,CAD,1800", "position_quantities_unreconciled"),
])
def test_incomplete_holdings_never_renormalize_the_priced_subset(allocate, positions, reason):
    result = allocate("--opening-cash", "CAD=0", "--opening-cash", "USD=0", positions=positions)
    for denominator in result["denominators"].values():
        assert denominator["issues"] == [reason] and not denominator["available"]
    assert all(row["invested_securities_pct"] is None and row["whole_account_pct"] is None
               for row in result["holdings"])


@pytest.mark.parametrize("opening", ["-10000", "-11000"])
def test_zero_or_negative_account_equity_withholds_only_whole_account_percent(allocate, opening):
    result = allocate("--opening-cash", f"CAD={opening}", "--opening-cash", "USD=0")
    assert result["denominators"]["whole_account"]["issues"] == ["nonpositive_denominator"]
    assert result["holdings"][0]["whole_account_pct"] is None
    assert result["holdings"][0]["invested_securities_pct"] == "20"


def test_cash_only_account_and_negative_cash(allocate, tmp_path):
    path = tmp_path / "funding.csv"
    path.write_text("\n".join((SAMPLE / "transactions.csv").read_text().splitlines()[:2]))
    cash_only = allocate("--opening-cash", "CAD=0", "--opening-cash", "USD=0",
                         transactions=path, positions="")
    assert cash_only["holdings"] == [] and cash_only["cash"][0]["whole_account_pct"] == "100"
    assert cash_only["denominators"]["invested_securities"]["issues"] == ["nonpositive_denominator"]
    result = allocate("--opening-cash", "CAD=-2000", "--opening-cash", "USD=0")
    assert result["cash"][0]["whole_account_pct"] == "-12.5"
    assert sum(Decimal(row["whole_account_pct"]) for row in result["holdings"] + result["cash"]) == 100


def test_usd_holding_and_statement_cash_share_one_exact_rate(allocate, tmp_path, monkeypatch):
    day = date(2024, 1, 8)
    db = tmp_path / "rates.sqlite3"
    monkeypatch.setattr(fx, "download_rates", lambda start, end: {day: Decimal("1.25")})
    fx.sync_rates(db, day, day)
    statement = tmp_path / "statement.csv"
    statement.write_text("owner,broker,account,as_of,currency,settled_cash\n"
                         "demo,scotia_itrade,tfsa,2024-01-08,USD,160\n")
    result = allocate("--opening-cash", "CAD=0", "--opening-cash", "USD=0",
                      "--cash-statement", str(statement), "--fx-db", str(db),
                      positions="FUND-A,10,CAD,1800\nFUND-B,40,USD,7200")
    assert result["denominators"]["whole_account"]["cash_basis"] == "statement_and_calculated"
    assert Decimal(result["denominators"]["whole_account"]["value_cad"]) == 12000
    assert Decimal(result["denominators"]["invested_securities"]["value_cad"]) == 10800
    assert Decimal(result["holdings"][0]["whole_account_pct"]) == 15
    assert Decimal(result["holdings"][1]["whole_account_pct"]) == 75
    usd = result["cash"][1]
    assert usd["reconciliation_status"] == "statement_mismatch"
    assert Decimal(usd["whole_account_pct"]) == Decimal(200) * 100 / 12000
