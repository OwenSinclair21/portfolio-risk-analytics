import json
from pathlib import Path
import sys

import pytest

from portfolio_analytics.scotia_import import main


FIXTURES = Path(__file__).parent / "fixtures"
FIRST, LAST = FIXTURES / "statement", FIXTURES / "period"


@pytest.fixture
def audit(tmp_path, monkeypatch, capsys):
    def run(*options, extra_files=()):
        monkeypatch.setattr(sys, "argv", [
            "scotia_import", str(FIRST / "transactions.csv"), str(LAST / "activity.csv"), *map(str, extra_files),
            "--owner", "private-owner", "--account", "private-account", "--as-of", "2024-01-12",
            "--settled-positions", "--assume-zero-opening", "--coverage-only",
            "--positions-reference", str(LAST / "positions.csv"), "--fx-db", str(tmp_path / "fx.db"), *map(str, options),
        ])
        main()
        output = capsys.readouterr()
        assert not output.err
        for sensitive in ("private-owner", "private-account", "FUND-A", "FUND-B", ".csv", "2024-01", "10490"):
            assert sensitive not in output.out
        return json.loads(output.out)
    return run


def test_audit_without_prices_keeps_quantities_and_cash_distinct(audit):
    result = audit("--opening-cash", "CAD=0")
    assert result["valuation_dates"] == 1 and result["dates_with_broker_reference"] == 1
    assert result["held_symbol_dates"] == 2 and result["mapped_symbol_dates"] == result["with_exact_close"] == 0
    assert result["quantity_checks"] == {"match": 2} and result["broker_value_comparisons"] == {"missing_value": 2}
    assert result["cash_sources_by_currency_and_date"] == {"CAD": {"calculated": 1}, "USD": {"unknown": 1}}


@pytest.mark.parametrize("include_prices", [True, False])
def test_coverage_counts_unique_held_symbol_dates_and_keeps_partial_inputs(audit, include_prices):
    options = ["--historical-closes", LAST / "closes.csv"] if include_prices else []
    result = audit("--period-start", "2024-01-08", "--time-weighted-return", "--security-map", LAST / "security-map.csv",
                   "--opening-cash", "CAD=0", "--opening-cash", "USD=0", *options)
    assert result["valuation_dates"] == 3 and result["held_symbol_dates"] == result["mapped_symbol_dates"] == 6
    assert result["with_exact_close"] == result["with_cad_security_value"] == (6 if include_prices else 0)
    assert result["dates_with_complete_reconstruction_inputs"] == (3 if include_prices else 0)
    assert result["broker_value_comparisons"] == ({"match": 2} if include_prices else {"missing_value": 2})


def test_aggregate_review_contains_no_transactions(audit, capsys, tmp_path):
    duplicate = tmp_path / "personal.csv"
    duplicate.write_text("\n".join((LAST / "activity.csv").read_text().splitlines()[:2]))
    with pytest.raises(SystemExit):
        audit(extra_files=[duplicate])
    output = capsys.readouterr()
    assert not output.out and json.loads(output.err) == {"status": "review_required", "ambiguous_groups": 1}


def test_error_does_not_echo_brokerage_path(audit, capsys, tmp_path):
    with pytest.raises(SystemExit):
        audit("--positions-reference", tmp_path / "sensitive-name.csv")
    assert "sensitive" not in capsys.readouterr().err
