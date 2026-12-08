from dataclasses import replace
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics.ledger import AccountScope, SplitReviewRequired
from portfolio_analytics.scotia_import import main, ScotiaLedger
from portfolio_analytics.splits import read_confirmations


FIX = Path(__file__).parent / "fixtures"
FILE = FIX / "splits" / "confirmed.csv"
DAY = date(2024, 1, 9)


def test_split_neutral_for_cash_and_performance(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", [
        "import", str(FIX / "statement" / "transactions.csv"), "--owner", "demo", "--account", "tfsa",
        "--opening-cash", "CAD=0", "--opening-cash", "USD=0", "--settled-positions", "--assume-zero-opening",
        "--confirmed-splits", str(FILE), "--security-map", str(FIX / "period" / "security-map.csv"),
        "--historical-closes", str(FIX / "splits" / "closes.csv"), "--as-of", str(DAY), "--period-start", "2024-01-08",
        "--money-weighted-return", "--time-weighted-return",
    ])
    main()
    result = json.loads(capsys.readouterr().out)
    assert result["net_traded_units_as_posted"]["FUND-A"] == "10" and result["net_position_changes"]["FUND-A"] == "40"
    assert result["valuation"]["holdings"]["FUND-A"]["split_quantity_change"] == "30"
    split, = result["confirmed_splits"]
    assert split["before_units"] == "10" and split["after_units"] == "40" and split["source"]["line"] == 2
    assert result["period_change"]["external_flows"] == [] and result["period_change"]["investment_gain_loss_cad"] == "0"
    assert result["settled_cash"]["CAD"]["calculated_ending"] == "1000"
    assert Decimal(result["time_weighted_return"]["period_return_pct"]) == 0
    assert Decimal(result["money_weighted_return"]["period_return_pct"]) == 0


def test_chronological_splits_apply_once_to_opening_units_before_same_day_trade(tmp_path):
    ledger = ScotiaLedger("demo", "tfsa")
    source = tmp_path / "trades.csv"
    header = (FIX / "statement" / "transactions.csv").read_text().splitlines()[0]
    source.write_text(header + "\nSame day,FUND-A,2024-01-09,2024-01-09,CAD,BUY,2,CAD,45,-90\n")
    ledger.import_csv(source)
    first, = read_confirmations(FILE)
    later = replace(first, effective_date=date(2024, 1, 11), new_units=1, old_units=2)
    ledger.add_confirmed_splits([later, first])
    ledger.add_confirmed_splits([first])
    def positions(day):
        return ledger.position_rollforward(day, opening={"FUND-A": Decimal(3)}, settled=True)
    assert positions(date(2024, 1, 8)).quantities["FUND-A"] == 3
    assert positions(DAY).quantities["FUND-A"] == 14
    result = positions(later.effective_date)
    assert result.quantities["FUND-A"] == 7
    assert result.split_changes["FUND-A"] == 2 and result.traded["FUND-A"] == 2
    assert ledger.reconcile_positions({"FUND-A": Decimal(7)}, later.effective_date,
                                      opening={"FUND-A": Decimal(3)}, settled=True)[0].status == "match"


@pytest.mark.parametrize(("old", "new", "cash", "prior", "reason"), [
    (3, 1, "none", "4", "Fractional"), (1, 2, "none", "0.5", "Fractional"),
    (1, 2, "reported", "4", "Cash in lieu"), (2, 1, "unknown", "4", "Cash in lieu"),
])
def test_unresolved_entitlements_require_review(old, new, cash, prior, reason):
    ledger = ScotiaLedger("demo", "tfsa")
    event, = read_confirmations(FILE)
    ledger.add_confirmed_splits([replace(event, old_units=old, new_units=new, cash_in_lieu=cash)])
    with pytest.raises(SplitReviewRequired, match=reason):
        ledger.position_quantities(DAY, opening={"FUND-A": Decimal(prior)}, settled=True)


@pytest.mark.parametrize("settles", ["2024-01-09", "2024-01-10"])
def test_crossing_trade_withholds_cli_results_and_keeps_aggregate_anonymous(tmp_path, monkeypatch, capsys, settles):
    tx = tmp_path / "crossing.csv"
    header = (FIX / "statement" / "transactions.csv").read_text().splitlines()[0]
    tx.write_text(header + f"\nEarlier buy,FUND-A,2024-01-08,{settles},CAD,BUY,2,CAD,180,-360\n")
    monkeypatch.setattr(sys, "argv", ["import", str(tx), "--owner", "demo", "--account", "tfsa", "--confirmed-splits",
                                    str(FILE), "--settled-positions", "--assume-zero-opening", "--as-of", str(DAY),
                                    "--coverage-only"])
    with pytest.raises(SystemExit) as error:
        main()
    output = capsys.readouterr()
    assert error.value.code == 2 and not output.out
    assert json.loads(output.err) == {"status": "review_required", "reason": "unresolved_split"}


def test_scope_or_conflicting_confirmations_cannot_partially_apply():
    event, = read_confirmations(FILE)
    ledger = ScotiaLedger("demo", "tfsa")
    for invalid in [replace(event, evidence="Second source"), replace(event, scope=AccountScope("other", "scotia_itrade", "tfsa"))]:
        with pytest.raises(ValueError):
            ledger.add_confirmed_splits([event, invalid])
        assert ledger.position_quantities(DAY, opening={"FUND-A": Decimal(2)}, settled=True)["FUND-A"] == 2


@pytest.mark.parametrize(("old", "new"), [(",4,1,", ",0,1,"), (",4,1,", ",1,1,"), (",none,", ",,"), ("2024-01-09", "20240109")])
def test_invalid_confirmations_reject_with_line(tmp_path, old, new):
    path = tmp_path / "split.csv"
    path.write_text(FILE.read_text().replace(old, new))
    with pytest.raises(ValueError, match="line 2"):
        read_confirmations(path)
