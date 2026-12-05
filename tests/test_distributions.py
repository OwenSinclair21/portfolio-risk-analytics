import csv
from datetime import date
from decimal import Decimal
import json

import pytest

from portfolio_analytics.distributions import distribution_report
from portfolio_analytics.scotia_import import COLUMNS, ScotiaLedger, main


def write_export(path, events):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(COLUMNS)
        for activity, symbol, settled, currency, amount in events:
            writer.writerow(["Synthetic", symbol, "2024-01-02", settled, currency,
                             activity, 0, currency, 0, amount])
    return path


def test_cli_explains_reported_cash_and_candidate_evidence(tmp_path, monkeypatch, capsys):
    path = write_export(tmp_path / "income.csv", [
        ("Tax", "DEMO", "2024-01-04", "CAD", "-1.25"),
        ("Stock dividend", "DEMO", "2024-01-04", "CAD", "8.50"),
        ("Stock dividend", "DEMO", "2024-01-10", "CAD", "2.00"),
        ("Deposit", "", "2024-01-04", "CAD", "1000.00"),
        ("Stock dividend", "DEMO", "2024-01-12", "CAD", "5.00"),
    ])
    monkeypatch.setattr("sys.argv", ["scotia_import", str(path), "--as-of", "2024-01-10", "--distributions"])
    main()
    report = json.loads(capsys.readouterr().out)
    holding, = report["distributions"]
    assert (holding["symbol"], holding["posting_currency"]) == ("DEMO", "CAD")
    assert holding["distribution_cash"] == "10.50"
    assert holding["tax_cash"] == "-1.25"
    assert holding["posted_net_cash"] == "9.25"
    paired, separate = holding["days"]
    assert (paired["settlement_date"], paired["association"]) == ("2024-01-04", "candidate_pair")
    assert separate["association"] == "distribution_only"
    assert [(p["source"]["filename"], p["source"]["line"], p["activity"], p["amount"])
            for p in paired["postings"]] == [
        ("income.csv", 2, "tax", "-1.25"), ("income.csv", 3, "distribution", "8.50"),
    ]
    cash = report["settled_cash"]["CAD"]["movement_by_activity"]
    assert (holding["tax_cash"], holding["distribution_cash"]) == (cash["tax"], cash["distribution"])


def test_associations_respect_symbol_currency_date_and_missing_identifiers(tmp_path):
    events = [
        ("Stock dividend", "A", "2024-01-04", "CAD", "10"),
        ("Tax", "B", "2024-01-04", "CAD", "-1"),
        ("Tax", "A", "2024-01-05", "CAD", "-2"),
        ("Tax", "A", "2024-01-04", "USD", "-0.50"),
        ("Tax", "", "2024-01-04", "CAD", "-0.20"),
        ("Stock dividend", "", "2024-01-04", "CAD", "1.50"),
    ]
    ledger = ScotiaLedger()
    ledger.import_csv(write_export(tmp_path / "income.csv", events))
    assert distribution_report(ledger, date(2024, 1, 3)) == []
    holdings = {(h.symbol, h.posting_currency): h for h in distribution_report(ledger, date(2024, 1, 5))}
    assert [d.association for d in holdings["A", "CAD"].days] == ["distribution_only", "unmatched_tax"]
    assert holdings["A", "USD"].days[0].association == "unmatched_tax"
    assert holdings["B", "CAD"].days[0].association == "unmatched_tax"
    assert holdings[None, "CAD"].days[0].association == "missing_symbol"
    assert holdings[None, "CAD"].posted_net_cash == Decimal("1.30")
    for currency, summary in ledger.cash_summary(date(2024, 1, 5)).items():
        rows = [h for h in holdings.values() if h.posting_currency == currency]
        assert sum(h.posted_net_cash for h in rows) == summary.reported_net_movement


@pytest.mark.parametrize(("credits", "debits"), [
    ([8, 9], [-1]), ([8], [-1, -2]), ([8, 9], [-1, -2]),
])
def test_ambiguous_groups_preserve_every_posting_once(tmp_path, credits, debits):
    events = [("Stock dividend", "DEMO", "2024-01-04", "CAD", v) for v in credits]
    events.extend(("Tax", "DEMO", "2024-01-04", "CAD", v) for v in debits)
    ledger = ScotiaLedger()
    ledger.import_csv(write_export(tmp_path / "income.csv", events))
    holding, = distribution_report(ledger, date(2024, 1, 4))
    day, = holding.days
    assert day.association == "ambiguous"
    assert len(day.postings) == len(events)
    assert [p.source.line for p in day.postings] == list(range(2, len(events) + 2))
    assert holding.posted_net_cash == sum(credits) + sum(debits)


def test_report_uses_reviewed_rows_across_exports(tmp_path):
    credit = ("Stock dividend", "DEMO", "2024-01-04", "CAD", "10")
    tax = ("Tax", "DEMO", "2024-01-04", "CAD", "-1.50")
    ledger = ScotiaLedger()
    ledger.import_csv(write_export(tmp_path / "first.csv", [credit]))
    ledger.import_csv(write_export(tmp_path / "second.csv", [credit, tax]))
    cutoff = date(2024, 1, 4)
    with pytest.raises(ValueError, match="possible duplicate"):
        distribution_report(ledger, cutoff)
    original, repeat = next(iter(ledger.overlap_groups().values()))
    ledger.resolve_overlaps(ledger.scope, keep={original}, exclude={repeat})
    holding, = distribution_report(ledger, cutoff)
    assert holding.days[0].association == "candidate_pair"
    assert holding.posted_net_cash == Decimal("8.50")
    assert [p.source.filename for p in holding.days[0].postings] == ["first.csv", "second.csv"]
