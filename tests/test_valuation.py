from datetime import date
from decimal import Decimal
import json

import pytest

from portfolio_analytics import fx
from portfolio_analytics.scotia_import import main


@pytest.fixture
def snapshot(tmp_path, monkeypatch, capsys):
    transactions = tmp_path / "synthetic-trades.csv"
    transactions.write_text(
        "Description,Symbol,Transaction date,Settlement date,Account Currency,Activity,"
        "Quantity,Currency of Price,Price,Settlement amount\n"
        "Funding,,2024-01-02,2024-01-02,CAD,Deposit,0,CAD,0,300\n"
        "Cross currency buy,LOCAL,2024-01-03,2024-01-04,CAD,BUY,2,USD,25,-70\n"
        "Buy,SECOND,2024-01-04,2024-01-05,CAD,BUY,1,CAD,100,-100\n"
        "Pending sale,SECOND,2024-01-08,2024-01-09,CAD,SELL,-1,CAD,102,102\n"
    )
    reference = tmp_path / "synthetic-positions.csv"
    db = tmp_path / "fx.sqlite3"
    day = date(2024, 1, 8)

    def run(*options, rows="LOCAL,2,CAD,75\nSECOND,1,USD,80", rates=None):
        reference.write_text("Symbol,Quantity,Currency,Market value ($)\n" + rows + "\n")
        if rates:
            monkeypatch.setattr(fx, "download_rates", lambda start, end: rates)
            fx.sync_rates(db, min(rates), max(rates))
        monkeypatch.setattr("sys.argv", [
            "scotia_import", str(transactions), "--as-of", day.isoformat(),
            "--valuation", "--positions-reference", str(reference), "--assume-zero-opening",
            "--opening-cash", "CAD=0", "--fx-db", str(db), *options,
        ])
        main()
        return json.loads(capsys.readouterr().out)

    return run


def test_valued_account_uses_reported_denomination_and_settled_cutoff(snapshot):
    day = date(2024, 1, 8)
    report = snapshot("--settled-positions", "--opening-cash", "USD=10.01",
                      rates={day: Decimal("1.25")})
    assert report["positions_reconciliation"]["counts"] == {"match": 2}
    value = report["valuation"]
    assert value["positions_source"] == "synthetic-positions.csv"
    assert value["holdings"]["LOCAL"] == {
        "quantity": "2", "source_line": 2, "currency": "CAD", "market_value": "75",
        "value_cad": "75",
    }
    assert value["holdings"]["SECOND"]["value_cad"] == "100.00"
    assert value["reported_holdings_cad"] == "175.00"
    assert value["cash"]["CAD"]["value_cad"] == "130"
    assert value["cash"]["USD"] == {
        "calculated_ending": "10.01", "value_cad": "12.5125", "statement_status": "unverified",
    }
    assert value["fx_observation"]["observation_date"] == value["as_of"] == day.isoformat()
    assert value["fx_observation"]["source"] == fx.SOURCE
    assert value["fx_required"] and value["issues"] == []
    assert value["status"] == "calculated"
    assert value["valued_items_subtotal_cad"] == value["calculated_account_value_cad"] == "317.5125"


def test_missing_exact_date_preserves_native_amounts_and_partial_value(snapshot):
    value = snapshot("--settled-positions", "--opening-cash", "USD=4",
                     rates={date(2024, 1, 5): Decimal("1.3")})["valuation"]
    assert value["fx_required"] and value["fx_observation"] is None
    assert value["holdings"]["SECOND"]["market_value"] == "80"
    assert value["holdings"]["SECOND"]["value_cad"] is None
    assert value["cash"]["USD"]["value_cad"] is None
    assert value["reported_holdings_cad"] is None
    assert value["valued_items_subtotal_cad"] == "205"
    assert value["status"] == "incomplete" and value["calculated_account_value_cad"] is None
    assert value["issues"] == ["missing_dated_usd_cad_rate"]


def test_missing_usd_balance_is_distinct_from_zero_and_a_later_observation(snapshot):
    rows = "LOCAL,2,CAD,75\nSECOND,1,CAD,100"
    value = snapshot("--settled-positions", "--observed-cash", "USD=0",
                     "--observed-on", "2024-01-09", rows=rows)["valuation"]
    assert value["reported_holdings_cad"] == "175" and value["valued_items_subtotal_cad"] == "305"
    assert value["issues"] == ["missing_cash_balance:USD"]
    assert value["calculated_account_value_cad"] is None
    value = snapshot("--settled-positions", "--opening-cash", "USD=0", rows=rows)["valuation"]
    assert not value["fx_required"] and value["fx_observation"] is None
    assert value["cash"]["USD"]["value_cad"] == "0"
    assert value["calculated_account_value_cad"] == "305"


def test_missing_reported_value_is_never_filled_from_transaction_price(snapshot):
    value = snapshot("--settled-positions", "--opening-cash", "USD=0",
                     rows="LOCAL,2,CAD,\nSECOND,1,CAD,100")["valuation"]
    assert value["issues"] == ["missing_market_value:LOCAL"]
    assert value["holdings"]["LOCAL"]["value_cad"] is None
    assert value["reported_holdings_cad"] is None and value["calculated_account_value_cad"] is None
    assert value["valued_items_subtotal_cad"] == "230"


def test_one_sided_positions_and_conflicting_same_day_cash_withhold_account_total(snapshot):
    report = snapshot("--settled-positions", "--opening-cash", "USD=0",
                      "--observed-cash", "CAD=131", "--observed-on", "2024-01-08",
                      rows="LOCAL,3,CAD,75\nEXTRA,1,CAD,80")
    assert report["positions_reconciliation"]["counts"] == {
        "quantity_mismatch": 1, "reference_only": 1, "calculated_only": 1,
    }
    value = report["valuation"]
    assert value["issues"] == ["position_quantities_unreconciled", "cash_discrepancy:CAD"]
    assert value["reported_holdings_cad"] == "155" and value["calculated_account_value_cad"] is None


@pytest.mark.parametrize(("options", "rows", "message"), [
    (["--trade-date-positions"], "LOCAL,2,CAD,75", "--settled-positions"),
    (["--settled-positions"], "LOCAL,2,EUR,75", "Positions CSV line 2"),
    (["--settled-positions"], "LOCAL,2,CAD,NaN", "Invalid decimal"),
    (["--settled-positions"], "LOCAL,0,CAD,75", "signed quantity"),
])
def test_valuation_rejects_incompatible_inputs(snapshot, capsys, options, rows, message):
    with pytest.raises(SystemExit) as error:
        snapshot(*options, rows=rows)
    assert error.value.code == 2 and message in capsys.readouterr().err
