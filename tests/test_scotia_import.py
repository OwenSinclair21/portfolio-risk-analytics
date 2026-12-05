from datetime import date
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

import pytest

from portfolio_analytics.scotia_import import ScotiaLedger, main, read_position_quantities


def test_cli_identifies_each_ambiguous_source_and_withholds_totals(monkeypatch, capsys):
    folder = Path(__file__).parent / "fixtures" / "overlap"
    monkeypatch.setattr("sys.argv", [
        "scotia_import", str(folder / "earlier.csv"), str(folder / "later.csv"),
        "--owner", "sample", "--account", "tfsa",
    ])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
    output = capsys.readouterr()
    assert not output.out
    report = json.loads(output.err)
    assert report["status"] == "review_required"
    assert report["scope"] == {"owner": "sample", "broker": "scotia_itrade", "account": "tfsa"}
    group, = report["groups"]
    assert group["transaction"]["quantity"] == "2"
    assert [(s["filename"], s["line"]) for s in group["sources"]] == [
        ("earlier.csv", 3), ("earlier.csv", 4), ("later.csv", 2),
    ]


@pytest.mark.parametrize(("decision", "units", "cash", "count"), [
    ("--exclude-row", "4", "961", 4),
    ("--keep-row", "6", "941", 5),
])
def test_explicit_review_controls_both_positions_and_cash(monkeypatch, capsys, decision, units, cash, count):
    folder = Path(__file__).parent / "fixtures" / "overlap"
    monkeypatch.setattr("sys.argv", [
        "scotia_import", str(folder / "earlier.csv"), str(folder / "later.csv"),
        "--keep-row", "earlier.csv:3", "--keep-row", "earlier.csv:4",
        decision, "later.csv:2", "--opening-cash", "CAD=0", "--trade-settlements",
    ])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["rows_imported"] == 5
    assert report["rows_counted"] == count
    assert report["net_position_changes"] == {"DEMO": units}
    assert report["settled_cash"]["CAD"]["calculated_ending"] == cash
    assert report["settled_cash"]["CAD"]["movement_by_activity"] == {
        "deposit": "1000", "buy": str(-10 * int(units)), "distribution": "1",
    }
    assert report["settled_cash"]["USD"]["calculated_ending"] is None
    assert len(report["overlap_review"]["excluded"]) == 5 - count
    trades = report["trade_settlements"]["trades"]
    assert sum(Decimal(t["quantity"]) for t in trades) == Decimal(units)
    assert len({(t["source"]["file_digest"], t["source"]["line"]) for t in trades}) == len(trades)
    later_fills = [t for t in trades if t["source"]["filename"] == "later.csv"]
    assert len(later_fills) == (1 if decision == "--keep-row" else 0)


SYNTHETIC_EXPORT = """Description,Symbol,Transaction date,Settlement date,Account Currency,Activity,Quantity,Currency of Price,Price,Settlement amount
Funding,,2024-01-02,2024-01-02,CAD,Deposit,0,CAD,0,"1,000"
Local buy,DEMO,2024-01-03,2024-01-04,CAD,BUY,10,CAD,10,-100
Cross currency buy,SAMPLE,2024-01-04,2024-01-05,CAD,BUY,2,USD,50,-135
Local sell,DEMO,2024-01-08,2024-01-09,CAD,SELL,-4,CAD,15,60
Distribution,DEMO,2024-01-10,2024-01-10,CAD,Stock dividend,0,CAD,0,8
Withholding,DEMO,2024-01-10,2024-01-10,CAD,Tax,0,CAD,0,-2
Withdrawal,,2024-01-11,2024-01-11,CAD,Withdraw,0,CAD,0,-25
"""


@pytest.fixture
def export(tmp_path):
    path = tmp_path / "synthetic.csv"
    path.write_text(SYNTHETIC_EXPORT, encoding="utf-8-sig")
    return path


def test_trade_settlements_compare_signed_principal_and_keep_subcent_difference(export):
    with export.open("a", encoding="utf-8") as source:
        source.write("Fractional fill,DEMO,2024-01-15,2024-01-16,CAD,BUY,1.25,CAD,8.002,-10.01\n")
        source.write("Sale,DEMO,2024-01-16,2024-01-17,CAD,SELL,-1.25,CAD,8,9.90\n")
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    trades = ledger.trade_settlements(date(2024, 1, 17))
    assert len(trades) == 5
    buy, _, sell, fractional, sale = trades
    assert (buy.signed_principal, buy.settlement_minus_principal) == (-100, 0)
    assert (sell.signed_principal, sell.settlement_minus_principal) == (60, 0)
    assert fractional.signed_principal == Decimal("-10.0025")
    assert fractional.settlement_minus_principal == Decimal("-0.0075")
    assert sale.signed_principal == 10
    assert sale.settlement_minus_principal == Decimal("-0.10")
    assert fractional.implied_settlement_per_price_currency is None
    assert fractional.source.file_digest == sha256(export.read_bytes()).hexdigest()
    assert fractional.source.line == 9
    assert ledger.trade_settlements(date(2024, 1, 16)) == trades[:-1]
    assert ledger.trade_settlements(date(2024, 1, 3)) == []


def test_fx_rate_has_cash_currency_per_unit_of_price_currency(export):
    with export.open("a", encoding="utf-8") as source:
        source.write("Reverse direction,DEMO,2024-01-15,2024-01-16,USD,SELL,-3,CAD,40,90\n")
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    trades = ledger.trade_settlements(date(2024, 1, 16))
    buy, sell = [t for t in trades if t.price_currency != t.settlement_currency]
    assert (buy.signed_principal, buy.price_currency) == (-100, "USD")
    assert (buy.settlement_amount, buy.settlement_currency) == (-135, "CAD")
    assert buy.implied_settlement_per_price_currency == Decimal("1.35")
    assert (sell.signed_principal, sell.price_currency) == (120, "CAD")
    assert (sell.settlement_amount, sell.settlement_currency) == (90, "USD")
    assert sell.implied_settlement_per_price_currency == Decimal("0.75")
    assert sell.settlement_minus_principal is None and buy.settlement_minus_principal is None
    cash = ledger.cash_summary(date(2024, 1, 16))
    for currency, summary in cash.items():
        for activity in ("buy", "sell"):
            reported = sum(t.settlement_amount for t in trades
                           if t.settlement_currency == currency and t.event_type == activity)
            assert reported == summary.movement_by_activity.get(activity, 0)


def test_cli_trade_settlement_report_exposes_exceptions_without_inferring_fees(export, monkeypatch, capsys):
    with export.open("a", encoding="utf-8") as source:
        source.write("Unexplained credit,DEMO,2024-01-09,2024-01-10,CAD,SELL,-1,CAD,20,20.01\n")
    monkeypatch.setattr("sys.argv", ["scotia_import", str(export), "--trade-settlements"])
    main()
    report = json.loads(capsys.readouterr().out)["trade_settlements"]
    assert report["exact_same_currency"] == 2
    assert report["different_same_currency"] == 1
    assert report["cross_currency"] == 1
    assert report["trades"][-1]["settlement_minus_principal"] == "0.01"
    assert report["commission_status"] == report["fx_markup_status"] == "unverified"


def test_cash_breakdown_explains_settled_balance(export):
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    cutoff = date(2024, 1, 11)
    cad = ledger.cash_summary(cutoff, opening={"CAD": Decimal("5.25")})["CAD"]
    assert cad.movement_by_activity == {
        "deposit": 1000, "withdrawal": -25, "buy": -235, "sell": 60,
        "distribution": 8, "tax": -2,
    }
    assert cad.net_deposits == 975
    direct_sum = sum(row.settlement_amount for row in ledger.transactions)
    assert sum(cad.movement_by_activity.values()) == cad.reported_net_movement == direct_sum
    assert cad.calculated_ending == Decimal("811.25")


def test_cash_breakdown_obeys_cutoff_and_distinguishes_zero_from_missing(export):
    with export.open("a", encoding="utf-8") as source:
        source.write("USD funding,,2024-01-15,2024-01-15,USD,Deposit,0,USD,0,20.05\n")
        source.write("USD settlement,MOCK,2024-01-15,2024-01-16,USD,BUY,1,CAD,27,-20.05\n")
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    before = ledger.cash_summary(date(2024, 1, 11))["USD"]
    assert before.movement_by_activity == {}
    assert before.reported_net_movement is None and before.net_deposits is None
    funding_day = ledger.cash_summary(date(2024, 1, 15))["USD"]
    assert funding_day.movement_by_activity == {"deposit": Decimal("20.05")}
    after = ledger.cash_summary(date(2024, 1, 16))
    assert after["USD"].movement_by_activity == {"deposit": Decimal("20.05"), "buy": Decimal("-20.05")}
    assert after["USD"].reported_net_movement == Decimal("0.00")
    assert after["USD"].net_deposits == Decimal("20.05")
    assert after["USD"].calculated_ending is None
    assert after["CAD"].reported_net_movement == 806


def test_positions_and_settled_cash(export):
    ledger = ScotiaLedger()
    assert ledger.import_csv(export) == 7
    cutoff = date(2024, 1, 4)
    assert ledger.position_changes(cutoff) == {"DEMO": Decimal(10), "SAMPLE": Decimal(2)}
    assert ledger.position_changes(cutoff, settled=True) == {"DEMO": Decimal(10)}
    assert ledger.cash_summary(cutoff)["CAD"].reported_net_movement == Decimal(900)

    cutoff = date(2024, 1, 11)
    assert ledger.position_changes(cutoff) == {"DEMO": Decimal(6), "SAMPLE": Decimal(2)}
    cash = ledger.cash_summary(cutoff)
    assert cash["CAD"].reported_net_movement == Decimal(806)
    assert cash["CAD"].calculated_ending is None
    assert cash["CAD"].status == "unverified"
    assert cash["USD"].reported_net_movement is None
    assert cash["USD"].status == "unverified"
    assert [row.event_type for row in ledger.transactions][-3:] == [
        "distribution", "tax", "withdrawal",
    ]

    cash = ledger.cash_summary(
        cutoff,
        opening={"CAD": Decimal(0), "USD": Decimal(20)},
        statement={"CAD": Decimal(806), "USD": Decimal(21)},
    )
    assert cash["CAD"].status == "statement_match"
    assert cash["USD"].calculated_ending == Decimal(20)
    assert cash["USD"].difference == Decimal(-1)
    assert cash["USD"].status == "statement_mismatch"


def test_replay_and_overlap_are_distinct(export, tmp_path):
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    copy = tmp_path / "copy.csv"
    copy.write_bytes(export.read_bytes())
    assert ledger.import_csv(copy) == 0
    overlap = tmp_path / "overlap.csv"
    header, _, buy, *_ = SYNTHETIC_EXPORT.splitlines()
    overlap.write_text(f"{header}\n{buy.replace('Local buy', 'Different narrative')}\n")
    assert ledger.import_csv(overlap) == 1
    assert ledger.duplicate_candidate_groups == 1
    assert len(ledger.transactions) == 8
    with pytest.raises(ValueError, match="possible duplicate"):
        ledger.trade_settlements(date(2024, 1, 11))
    with pytest.raises(ValueError, match="possible duplicate"):
        ledger.reconcile_positions({}, date(2024, 1, 11), opening={}, settled=True)


@pytest.mark.parametrize(("original", "replacement", "message"), [
    (",Tax,", ",Journal,", "Unsupported activity"),
    (",SELL,-4,", ",SELL,4,", "Unexpected quantity"),
    (",2024-01-09,", ",2024-01-07,", "Settlement precedes"),
    (",15,60", ",15,NaN", "Invalid decimal"),
])
def test_invalid_export_does_not_partially_import(
    export, tmp_path, original, replacement, message,
):
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    invalid = tmp_path / "invalid.csv"
    invalid.write_text(SYNTHETIC_EXPORT.replace(original, replacement))
    with pytest.raises(ValueError, match=message):
        ledger.import_csv(invalid)
    assert len(ledger.transactions) == 7


def test_cli_outputs_decimal_strings_and_unverified_balances(export, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["scotia_import", str(export), "--as-of", "2024-01-04"])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["net_position_changes"] == {"DEMO": "10", "SAMPLE": "2"}
    assert report["settled_cash"]["CAD"]["reported_net_movement"] == "900"
    assert report["settled_cash"]["CAD"]["calculated_ending"] is None
    assert report["settled_cash"]["USD"]["status"] == "unverified"


def test_reconcile_units_with_opening_and_one_sided_positions(export):
    ledger = ScotiaLedger()
    ledger.import_csv(export)
    rows = ledger.reconcile_positions(
        {"DEMO": Decimal("6.25"), "UNSEEN": Decimal(3), "CARRY": Decimal(2)},
        date(2024, 1, 11),
        opening={"DEMO": Decimal("0.5"), "CARRY": Decimal(2), "CLOSED": Decimal(0)},
        settled=True,
    )
    by_symbol = {row.symbol: row for row in rows}
    assert {symbol: row.status for symbol, row in by_symbol.items()} == {
        "CARRY": "match", "DEMO": "quantity_mismatch",
        "SAMPLE": "calculated_only", "UNSEEN": "reference_only",
    }
    assert by_symbol["DEMO"].calculated_quantity == Decimal("6.5")
    assert by_symbol["DEMO"].difference == Decimal("0.25")
    assert by_symbol["SAMPLE"].reference_quantity is None
    assert by_symbol["SAMPLE"].difference == Decimal(2)
    assert by_symbol["UNSEEN"].calculated_quantity is None
    assert by_symbol["UNSEEN"].difference == Decimal(-3)


@pytest.mark.parametrize(("basis", "status"), [
    ("--trade-date-positions", "match"), ("--settled-positions", "reference_only"),
])
def test_cli_reconciliation_basis_and_cash_separation(
    export, tmp_path, monkeypatch, capsys, basis, status,
):
    reference = tmp_path / "positions.csv"
    reference.write_text("Security name,Symbol,Asset class,Currency,Quantity\n"
                         "Demo,DEMO,Equity,CAD,10\nExample,SAMPLE,Equity,CAD,2\n")
    monkeypatch.setattr("sys.argv", [
        "scotia_import", str(export), "--positions-reference", str(reference),
        "--as-of", "2024-01-04", basis, "--assume-zero-opening",
    ])
    main()
    report = json.loads(capsys.readouterr().out)
    positions = report["positions_reconciliation"]
    assert positions["opening_basis"] == "assumed_zero"
    assert {row["symbol"]: row["status"] for row in positions["positions"]} == {
        "DEMO": "match", "SAMPLE": status,
    }
    for currency in ("CAD", "USD"):
        assert report["settled_cash"][currency]["status"] == "unverified"


def test_positions_csv_rejects_ambiguous_symbols(tmp_path):
    reference = tmp_path / "positions.csv"
    reference.write_text("Symbol,Quantity\nDEMO,1\nDEMO,2\n")
    with pytest.raises(ValueError, match="nonblank and unique"):
        read_position_quantities(reference)


def test_cli_compares_dated_cash_observation_without_statement_verification(
    export, monkeypatch, capsys,
):
    monkeypatch.setattr("sys.argv", [
        "scotia_import", str(export), "--as-of", "2024-01-11",
        "--opening-cash", "CAD=0", "--observed-cash", "CAD=806.00",
        "--observed-cash", "USD=20", "--observed-on", "2024-01-12",
    ])
    main()
    report = json.loads(capsys.readouterr().out)
    comparison = report["cash_observation"]
    assert comparison["ledger_as_of"] == "2024-01-11"
    assert comparison["observed_on"] == "2024-01-12"
    assert comparison["same_date"] is False
    assert comparison["currencies"]["CAD"]["calculated_minus_observed"] == "0.00"
    assert comparison["currencies"]["USD"]["calculated_minus_observed"] is None
    assert report["settled_cash"]["CAD"]["statement_ending"] is None
    assert report["settled_cash"]["CAD"]["status"] == "unverified"


def test_cli_observation_difference_uses_only_settled_postings(export, monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", [
        "scotia_import", str(export), "--as-of", "2024-01-04",
        "--opening-cash", "CAD=10", "--opening-cash", "USD=20",
        "--observed-cash", "CAD=912", "--observed-on", "2024-01-04",
    ])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["cash_observation"]["same_date"] is True
    assert report["cash_observation"]["currencies"]["CAD"]["calculated_minus_observed"] == "-2"
    assert report["settled_cash"]["USD"]["calculated_ending"] == "20"


@pytest.mark.parametrize("arguments", [
    ["--observed-cash", "CAD=5"],
    ["--observed-on", "2024-01-12"],
    ["--opening-cash", "USD=1", "--opening-cash", "USD=2"],
    ["--opening-cash", "EUR=1"],
    ["--opening-cash", "CAD=NaN"],
])
def test_cli_rejects_ambiguous_cash_inputs(export, monkeypatch, arguments):
    monkeypatch.setattr("sys.argv", ["scotia_import", str(export), *arguments])
    with pytest.raises(SystemExit) as error:
        main()
    assert error.value.code == 2
