from datetime import date
from decimal import Decimal
import json
from pathlib import Path

import pytest

from portfolio_analytics import fx
from portfolio_analytics.ledger import AccountScope
from portfolio_analytics.scotia_import import main
from portfolio_analytics.statements import read_cash_statement


SAMPLE = Path(__file__).parent / "fixtures" / "statement"
DAY = date(2024, 1, 8)
SCOPE = AccountScope("demo", "scotia_itrade", "tfsa")
HEADER = "owner,broker,account,as_of,currency,settled_cash\n"


@pytest.fixture
def statement_report(tmp_path, monkeypatch, capsys):
    def run(rows=None, *, options=(), rate=None):
        statement = SAMPLE / "cash.csv"
        if rows is not None:
            statement = tmp_path / "balances.csv"
            statement.write_text(HEADER + "".join(
                f"demo,scotia_itrade,tfsa,2024-01-08,{ccy},{amount}\n" for ccy, amount in rows
            ))
        db = tmp_path / "fx.sqlite3"
        if rate is not None:
            monkeypatch.setattr(fx, "download_rates", lambda start, end: {DAY: Decimal(rate)})
            fx.sync_rates(db, DAY, DAY)
        monkeypatch.setattr("sys.argv", [
            "scotia_import", str(SAMPLE / "transactions.csv"), "--owner", "demo", "--account", "tfsa",
            "--as-of", DAY.isoformat(), "--assume-zero-opening", "--settled-positions",
            "--positions-reference", str(SAMPLE / "positions.csv"), "--valuation", "--fx-db", str(db),
            "--opening-cash", "CAD=0", "--cash-statement", str(statement), *options,
        ])
        main()
        return json.loads(capsys.readouterr().out)
    return run


def test_statement_only_zero_can_complete_snapshot(statement_report):
    report = statement_report()
    assert report["cash_statement"]["scope"] == report["scope"]
    assert report["cash_statement"]["source_lines"] == {"CAD": 2, "USD": 3}
    assert report["cash_statement"]["as_of"] == report["as_of"]
    assert report["settled_cash"]["CAD"]["status"] == "statement_match"
    usd = report["settled_cash"]["USD"]
    assert usd["statement_ending"] == "0" and usd["status"] == "statement_only"
    assert usd["calculated_ending"] is None and usd["difference"] is None
    valuation = report["valuation"]
    assert valuation["calculated_account_value_cad"] is None
    snapshot = valuation["account_snapshot"]
    assert snapshot["value_cad"] == "10000" and snapshot["issues"] == []
    assert snapshot["cash_basis"] == "statement" and not valuation["fx_required"]


def test_mixed_cash_and_conflicting_ledger_remain_traceable(statement_report):
    report = statement_report([("USD", "20")], options=["--opening-cash", "USD=21"], rate="1.25")
    assert report["settled_cash"]["USD"]["difference"] == "1"
    value = report["valuation"]
    assert value["calculated_account_value_cad"] is None and value["issues"] == ["cash_discrepancy:USD"]
    snapshot = value["account_snapshot"]
    assert snapshot["value_cad"] == "10025.00"
    assert snapshot["cash_basis"] == "statement_and_calculated"
    assert snapshot["cash"]["USD"] == {
        "amount": "20", "value_cad": "25.00", "source": "statement",
        "reconciliation_status": "statement_mismatch",
    }
    assert snapshot["cash"]["CAD"]["source"] == "calculated"


def test_rate_requirement_follows_amount_selected_for_each_total(statement_report):
    value = statement_report([("USD", "0")], options=["--opening-cash", "USD=20"])["valuation"]
    assert "missing_dated_usd_cad_rate" in value["issues"] and value["fx_required"]
    assert value["account_snapshot"]["value_cad"] == "10000"
    value = statement_report([("USD", "20")])["valuation"]
    assert value["account_snapshot"]["value_cad"] is None
    assert value["account_snapshot"]["issues"] == ["missing_dated_usd_cad_rate"]


def test_missing_statement_currency_and_conflicting_observation(statement_report):
    value = statement_report([("CAD", "1000")])["valuation"]
    assert value["account_snapshot"]["issues"] == ["missing_cash_balance:USD"]
    assert value["account_snapshot"]["value_cad"] is None
    value = statement_report(options=["--observed-cash", "CAD=990", "--observed-on", DAY.isoformat()])["valuation"]
    assert value["account_snapshot"]["issues"] == ["cash_discrepancy:CAD"]
    assert value["account_snapshot"]["value_cad"] is None


@pytest.mark.parametrize(("field", "value"), [
    ("owner", "other"), ("account", "other"), ("broker", "other"), ("as_of", "2024-01-09"),
    ("currency", "EUR"), ("settled_cash", ""), ("settled_cash", "Infinity"),
])
def test_statement_rejects_wrong_scope_date_or_amount(tmp_path, field, value):
    row = dict(zip(HEADER.strip().split(","), ["demo", "scotia_itrade", "tfsa", DAY.isoformat(), "USD", "0"]))
    row[field] = value
    path = tmp_path / "bad.csv"
    path.write_text(HEADER + ",".join(row.values()))
    with pytest.raises(ValueError, match="line 2"):
        read_cash_statement(path, SCOPE, DAY)


def test_statement_rejects_duplicate_currency_and_requires_explicit_cutoff(tmp_path, monkeypatch, capsys):
    path = tmp_path / "duplicate.csv"
    path.write_text(HEADER + "demo,scotia_itrade,tfsa,2024-01-08,USD,0\n" * 2)
    with pytest.raises(ValueError, match="line 3"):
        read_cash_statement(path, SCOPE, DAY)
    monkeypatch.setattr("sys.argv", ["scotia_import", str(SAMPLE / "transactions.csv"), "--cash-statement", str(path)])
    with pytest.raises(SystemExit):
        main()
    assert "explicit --as-of" in capsys.readouterr().err
