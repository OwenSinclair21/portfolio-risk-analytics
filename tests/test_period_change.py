from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics import fx
from portfolio_analytics.period_change import period_change_report
from portfolio_analytics.scotia_import import ScotiaLedger, main


FIXTURES = Path(__file__).parent / "fixtures"
FIRST, LAST = FIXTURES / "statement", FIXTURES / "period"


@pytest.fixture
def run_period(tmp_path, monkeypatch, capsys):
    def run(*options, files=None, statements=True, rates=None):
        db = tmp_path / "fx.sqlite3"
        if rates:
            monkeypatch.setattr(fx, "download_rates", lambda start, end: rates)
            fx.sync_rates(db, min(rates), max(rates))
        if files is None:
            files = [FIRST / "transactions.csv", LAST / "activity.csv"]
        args = [
            "scotia_import", *map(str, files), "--owner", "demo", "--account", "tfsa",
            "--assume-zero-opening", "--settled-positions", "--opening-cash", "CAD=0",
            "--period-start", "2024-01-08", "--start-positions", str(FIRST / "positions.csv"),
            "--as-of", "2024-01-12", "--positions-reference", str(LAST / "positions.csv"),
            "--fx-db", str(db),
        ]
        if statements:
            args.extend(["--start-cash-statement", str(FIRST / "cash.csv"),
                         "--cash-statement", str(LAST / "cash.csv")])
        monkeypatch.setattr(sys, "argv", [*args, *options])
        main()
        return json.loads(capsys.readouterr().out)
    return run


def test_cash_explains_only_part_of_value_change(run_period):
    report = run_period()["period_change"]
    assert report["opening"]["value_cad"] == "10000" and report["closing"]["value_cad"] == "10490"
    assert report["opening"]["cash"]["USD"]["reconciliation_status"] == "statement_only"
    assert report["closing"]["cash_statement"]["source_lines"] == {"CAD": 2, "USD": 3}
    assert (report["deposits_cad"], report["withdrawals_signed_cad"], report["net_external_flow_cad"]) == (
        "500", "-200", "300",
    )
    assert report["account_value_change_cad"] == "490"
    assert report["investment_gain_loss_cad"] == report["change_after_external_flows_cad"] == "190"
    assert report["issues"] == [] and report["status"] == "calculated"
    assert report["cash_reconciliation"]["CAD"]["settled_movement"] == "500"
    assert [(f["type"], f["source"]["filename"], f["source"]["line"]) for f in report["external_flows"]] == [
        ("deposit", "activity.csv", 2), ("withdrawal", "activity.csv", 5),
    ]


def test_money_weighted_demo_reproduces_closing_balance(run_period):
    result = run_period("--money-weighted-return")["money_weighted_return"]
    assert result["investment_gain_loss_cad"] == "190" and result["period_days"] == 4
    actual = Decimal(result["period_return_pct"]) / 100
    annual = Decimal(result["annualized_equivalent_pct"]) / 100
    assert round(actual * 100, 2) == Decimal("1.83")
    assert round(annual * 100, 2) == Decimal("423.88")
    # The end-of-day withdrawal occurs after the final day's growth.
    closing = 10000 * (1 + actual) + 500 * (1 + actual) ** Decimal("0.75") - 200
    assert abs(closing - Decimal("10490")) < Decimal("1e-18")


def test_money_weighted_cli_keeps_missing_usd_reason(run_period):
    result = run_period("--money-weighted-return", statements=False)["money_weighted_return"]
    assert result["period_return_pct"] is None and result["annualized_equivalent_pct"] is None
    assert result["issues"] == ["opening:missing_cash_balance:USD", "closing:missing_cash_balance:USD"]


def extra_export(tmp_path, rows):
    path = tmp_path / "extra.csv"
    header = (LAST / "activity.csv").read_text().splitlines()[0]
    path.write_text("\n".join([header, *rows]))
    return [FIRST / "transactions.csv", LAST / "activity.csv", path]


def test_flows_use_start_exclusive_end_inclusive_settlement_dates(run_period, tmp_path):
    files = extra_export(tmp_path, [
        "On opening,,2024-01-08,2024-01-08,CAD,Deposit,0,CAD,0,11",
        "After opening,,2024-01-08,2024-01-09,CAD,Deposit,0,CAD,0,22",
        "At close,,2024-01-12,2024-01-12,CAD,Deposit,0,CAD,0,33",
        "After close,,2024-01-12,2024-01-15,CAD,Deposit,0,CAD,0,44",
    ])
    result = run_period("--opening-cash", "USD=0", files=files, statements=False)["period_change"]
    assert result["opening"]["value_cad"] == "10011"
    assert result["deposits_cad"] == "555" and result["investment_gain_loss_cad"] == "190"


@pytest.mark.parametrize("missing", [False, True])
def test_usd_external_flows_use_each_settlement_days_rate(run_period, tmp_path, missing):
    files = extra_export(tmp_path, [
        "USD funding,,2024-01-08,2024-01-09,USD,Deposit,0,USD,0,100",
        "USD withdrawal,,2024-01-11,2024-01-11,USD,Withdraw,0,USD,0,-20",
    ])
    rates = {date(2024, 1, 11): Decimal("1.30"), date(2024, 1, 12): Decimal("1.40")}
    if not missing:
        rates[date(2024, 1, 9)] = Decimal("1.25")
    result = run_period("--opening-cash", "USD=0", files=files, statements=False, rates=rates)["period_change"]
    usd_flows = [f for f in result["external_flows"] if f["currency"] == "USD"]
    assert result["withdrawals_signed_cad"] == "-226.00"
    assert result["closing"]["value_cad"] == "10602.00"
    assert result["cash_reconciliation"]["USD"]["expected_minus_closing"] == "0"
    if missing:
        assert usd_flows[0]["amount_cad"] is None and usd_flows[0]["amount"] == "100"
        assert result["deposits_cad"] is None and result["net_external_flow_cad"] is None
        assert result["investment_gain_loss_cad"] is None
        assert result["issues"] == ["missing_external_flow_fx:2024-01-09"]
    else:
        assert [f["fx_observation"]["observation_date"] for f in usd_flows] == ["2024-01-09", "2024-01-11"]
        assert result["deposits_cad"] == "625.00" and result["net_external_flow_cad"] == "399.00"
        assert result["investment_gain_loss_cad"] == "203.00"


def test_statement_discrepancy_keeps_arithmetic_but_withholds_gain(run_period, tmp_path):
    statement = tmp_path / "closing.csv"
    statement.write_text((LAST / "cash.csv").read_text().replace("CAD,1500", "CAD,1510"))
    result = run_period("--cash-statement", str(statement))["period_change"]
    assert result["closing"]["value_cad"] == "10500"
    assert result["cash_reconciliation"]["CAD"]["expected_minus_closing"] == "-10"
    assert result["change_after_external_flows_cad"] == "200"
    assert result["investment_gain_loss_cad"] is None and result["status"] == "review_required"
    assert set(result["issues"]) == {"period_cash_discrepancy:CAD", "closing:statement_mismatch:CAD"}


def test_incomplete_opening_does_not_hide_known_flows_or_closing(run_period):
    result = run_period("--cash-statement", str(LAST / "cash.csv"), statements=False)["period_change"]
    assert result["opening"]["value_cad"] is None and result["closing"]["value_cad"] == "10490"
    assert result["net_external_flow_cad"] == "300" and result["investment_gain_loss_cad"] is None
    assert result["issues"] == ["opening:missing_cash_balance:USD"]


def test_zero_external_flows_and_price_loss(run_period, tmp_path):
    closing = tmp_path / "lower.csv"
    closing.write_text((FIRST / "positions.csv").read_text().replace("7200", "7000"))
    result = run_period("--opening-cash", "USD=0", "--positions-reference", str(closing),
                        statements=False, files=[FIRST / "transactions.csv"])["period_change"]
    assert result["net_external_flow_cad"] == "0" and not result["external_flows"]
    assert result["investment_gain_loss_cad"] == "-200"


def test_overlap_review_is_shared_by_snapshots_and_external_flows(run_period, tmp_path, capsys):
    files = extra_export(tmp_path, ["Same funding,,2024-01-09,2024-01-09,CAD,Deposit,0,CAD,0,500"])
    with pytest.raises(SystemExit):
        run_period(files=files)
    output = capsys.readouterr()
    assert not output.out and json.loads(output.err)["status"] == "review_required"
    result = run_period("--keep-row", "activity.csv:2", "--exclude-row", "extra.csv:2", files=files)["period_change"]
    assert result["net_external_flow_cad"] == "300" and result["investment_gain_loss_cad"] == "190"


@pytest.mark.parametrize("options", [
    ["--period-start", "2024-01-12"], ["--period-start", "2024-01-13"],
    ["--start-cash-statement", str(LAST / "cash.csv")],
])
def test_wrong_dates_fail_before_reporting(run_period, options, capsys):
    with pytest.raises(SystemExit) as error:
        run_period(*options)
    assert error.value.code == 2 and not capsys.readouterr().out


def test_period_engine_rejects_cross_account_values(run_period):
    valuation = run_period()["valuation"]
    with pytest.raises(ValueError, match="owner, broker and account"):
        period_change_report(ScotiaLedger("demo", "another"), valuation, valuation, lookup_usd_cad=lambda day: None)


def test_new_account_funding_from_zero_is_zero_earnings(run_period, tmp_path):
    empty = tmp_path / "empty-holdings.csv"
    empty.write_text("Symbol,Quantity,Currency,Market value ($)\n")
    result = run_period("--period-start", "2024-01-01", "--start-positions", str(empty),
                        "--as-of", "2024-01-08", "--positions-reference", str(FIRST / "positions.csv"),
                        "--opening-cash", "USD=0", statements=False,
                        files=[FIRST / "transactions.csv"])["period_change"]
    assert result["opening"]["value_cad"] == "0" and result["closing"]["value_cad"] == "10000"
    assert result["net_external_flow_cad"] == "10000" and result["investment_gain_loss_cad"] == "0"


def test_two_statement_only_balances_can_expose_missing_activity(run_period, tmp_path):
    statement = tmp_path / "unexpected-usd.csv"
    statement.write_text((LAST / "cash.csv").read_text().replace("USD,0", "USD,10"))
    result = run_period("--cash-statement", str(statement),
                        rates={date(2024, 1, 12): Decimal("1.25")})["period_change"]
    assert result["opening"]["cash"]["USD"]["reconciliation_status"] == "statement_only"
    assert result["closing"]["cash"]["USD"]["reconciliation_status"] == "statement_only"
    assert result["change_after_external_flows_cad"] == "202.50"
    assert result["issues"] == ["period_cash_discrepancy:USD"]
    assert result["investment_gain_loss_cad"] is None


def test_start_quantity_difference_names_the_holding(run_period, tmp_path):
    start = tmp_path / "different-units.csv"
    start.write_text((FIRST / "positions.csv").read_text().replace("FUND-A,10", "FUND-A,8"))
    result = run_period("--start-positions", str(start))["period_change"]
    assert result["issues"] == ["opening:position_quantities_unreconciled"]
    exception, = result["opening"]["position_exceptions"]
    assert exception["symbol"] == "FUND-A" and exception["difference"] == "2"
    assert result["closing"]["value_cad"] == "10490" and result["investment_gain_loss_cad"] is None


def test_time_weighted_linked_and_estimated_reports_use_different_evidence(run_period):
    incomplete = run_period("--time-weighted-return")["time_weighted_return"]
    assert incomplete["missing_valuation_dates"] == ["2024-01-09"]
    assert incomplete["period_return_pct"] is None and incomplete["status"] == "incomplete"
    estimate = incomplete["modified_dietz_estimate"]
    assert estimate["status"] == "estimated" and Decimal(estimate["weighted_capital_cad"]) == 10375
    assert [row["days_remaining"] for row in estimate["flow_weights"]] == [3, 0]
    assert abs(Decimal(estimate["period_return_pct"]) - Decimal(19000) / 10375) < Decimal("1e-24")
    linked = run_period(
        "--time-weighted-return", "--interim-positions", "2024-01-09", str(LAST / "positions-2024-01-09.csv"),
        "--interim-cash-statement", "2024-01-09", str(LAST / "cash-2024-01-09.csv"),
    )["time_weighted_return"]
    expected = Decimal("1.01") * Decimal(10690) / 10600
    assert abs(Decimal(linked["period_return_pct"]) - (expected - 1) * 100) < Decimal("1e-24")
    assert abs(Decimal(linked["annualized_equivalent_pct"]) - (expected ** Decimal("91.25") - 1) * 100) < Decimal("1e-20")
    assert [part["closing_external_flow_cad"] for part in linked["subperiods"]] == ["500", "-200"]
    assert [mark["status"] for mark in linked["valuation_coverage"]] == ["available"] * 3
    assert linked["modified_dietz_estimate"] is None and linked["issues"] == []


def test_partial_or_conflicting_interim_evidence(run_period, tmp_path):
    def result(file):
        return run_period("--time-weighted-return", "--interim-positions", "2024-01-09", str(file),
                          "--interim-cash-statement", "2024-01-09", str(LAST / "cash-2024-01-09.csv"))["time_weighted_return"]
    path = tmp_path / "holdings.csv"
    rows = (LAST / "positions-2024-01-09.csv").read_text()
    path.write_text(rows.replace("CAD,1850", "CAD,"))
    missing_price = result(path)
    assert missing_price["valuation_coverage"][1]["issues"] == ["missing_market_value:FUND-A"]
    assert missing_price["period_return_pct"] is None
    assert missing_price["modified_dietz_estimate"]["status"] == "estimated"
    path.write_text(rows.replace("FUND-A,10", "FUND-A,9"))
    conflict = result(path)
    assert conflict["period_return_pct"] is None and conflict["modified_dietz_estimate"]["period_return_pct"] is None
    assert conflict["modified_dietz_estimate"]["issues"] == ["interim_reconciliation_discrepancy"]


def test_missing_cash_or_flow_fx_withholds_both_results(run_period, tmp_path):
    unknown_cash = run_period("--time-weighted-return", statements=False)["time_weighted_return"]
    assert unknown_cash["period_return_pct"] is None and unknown_cash["modified_dietz_estimate"]["period_return_pct"] is None
    files = extra_export(tmp_path, ["USD funding,,2024-01-09,2024-01-09,USD,Deposit,0,USD,0,10"])
    missing_fx = run_period("--time-weighted-return", "--opening-cash", "USD=0", files=files,
                            statements=False, rates={date(2024, 1, 12): Decimal("1.25")})["time_weighted_return"]
    estimate = missing_fx["modified_dietz_estimate"]
    assert missing_fx["period_return_pct"] is None and estimate["status"] == "unavailable"
    assert "missing_external_flow_fx:2024-01-09" in estimate["issues"]


@pytest.mark.parametrize("arguments", [
    ["--interim-positions", "2024-01-08", "unused.csv"],
    ["--interim-positions", "2024-01-13", "unused.csv"],
    ["--interim-positions", "2024-01-09", "first.csv", "--interim-positions", "2024-01-09", "second.csv"],
    ["--interim-cash-statement", "2024-01-09", "unused.csv"],
    ["--interim-positions", "2024-01-09", str(FIRST / "positions.csv"),
     "--interim-cash-statement", "2024-01-09", str(FIRST / "cash.csv")],
])
def test_time_weighted_cli_rejects_invalid_dates_or_inputs(run_period, capsys, arguments):
    with pytest.raises(SystemExit) as error:
        run_period("--time-weighted-return", *arguments)
    assert error.value.code == 2 and not capsys.readouterr().out


def test_usd_flows_and_holdings_share_dated_cad_basis(run_period, tmp_path):
    files = extra_export(tmp_path, [
        "USD funding,,2024-01-09,2024-01-09,USD,Deposit,0,USD,0,40",
        "USD withdrawal,,2024-01-12,2024-01-12,USD,Withdraw,0,USD,0,-20",
    ])
    twr = run_period(
        "--time-weighted-return", "--opening-cash", "USD=0",
        "--interim-positions", "2024-01-09", str(LAST / "positions-2024-01-09.csv"),
        "--interim-positions", "2024-01-11", str(FIRST / "positions.csv"),
        statements=False, files=files, rates={date(2024, 1, 9): Decimal("1.25"), date(2024, 1, 12): Decimal("1.30")},
    )["time_weighted_return"]
    assert twr["unused_nonflow_dates"] == ["2024-01-11"]
    assert [Decimal(p["closing_external_flow_cad"]) for p in twr["subperiods"]] == [550, -226]
    assert abs(Decimal(twr["period_return_pct"]) - (Decimal("1.01") * 10742 / 10650 - 1) * 100) < Decimal("1e-24")
    assert twr["modified_dietz_estimate"] is None
