from datetime import date
from decimal import Decimal

import pytest

from portfolio_analytics.ledger import AccountLedger, AccountScope, Transaction


class SyntheticAdapter:
    """One CAD deposit per line, for exercising the adapter contract."""

    broker = "synthetic"

    def parse(self, payload):
        day = date(2024, 1, 3)
        return [
            Transaction(
                "deposit", None, day, day, "CAD", "CAD",
                Decimal(0), Decimal(0), Decimal(amount), "", line,
            )
            for line, amount in enumerate(payload.decode().splitlines(), start=1)
        ]


def test_replay_and_accounting_are_scoped_to_owner_broker_and_account(tmp_path):
    export = tmp_path / "export.txt"
    export.write_text("1.10\n2.20\n")
    alice = AccountScope("alice", "synthetic", "tfsa")
    ledger = AccountLedger(alice)
    adapter = SyntheticAdapter()
    assert ledger.import_export(export, alice, adapter) == 2
    assert ledger.import_export(export, alice, adapter) == 0
    for scope in (
        AccountScope("bob", "synthetic", "tfsa"),
        AccountScope("alice", "synthetic", "rrsp"),
    ):
        with pytest.raises(ValueError, match="match the ledger"):
            ledger.import_export(export, scope, adapter)
        independent = AccountLedger(scope)
        assert independent.import_export(export, scope, adapter) == 2
    other_broker = AccountScope("alice", "other", "tfsa")
    with pytest.raises(ValueError, match="match the ledger"):
        AccountLedger(other_broker).import_export(export, other_broker, adapter)
    assert ledger.cash_summary(date(2024, 1, 3))["CAD"].reported_net_movement == Decimal("3.30")


def test_overlaps_withhold_accounting_and_preserve_source_multiplicity(tmp_path):
    scope = AccountScope("alice", "synthetic", "tfsa")
    ledger = AccountLedger(scope)
    for name, contents in [("first.txt", "1.10\n1.10\n"), ("second.txt", "1.10\n2.20\n")]:
        export = tmp_path / name
        export.write_text(contents)
        ledger.import_export(export, scope, SyntheticAdapter())
    groups = ledger.overlap_groups()
    assert len(groups) == 1
    sources = next(iter(groups.values()))
    assert [(s.filename, s.line) for s in sources] == [
        ("first.txt", 1), ("first.txt", 2), ("second.txt", 1),
    ]
    assert sources[0].file_digest != sources[2].file_digest
    with pytest.raises(ValueError, match="possible duplicate"):
        ledger.position_changes(date(2024, 1, 3))
    with pytest.raises(ValueError, match="possible duplicate"):
        ledger.cash_summary(date(2024, 1, 3))

    keep, exclude = set(sources[:2]), {sources[2]}
    with pytest.raises(ValueError, match="match the ledger"):
        ledger.resolve_overlaps(AccountScope("bob", "synthetic", "tfsa"), keep=keep, exclude=exclude)
    for kept, excluded in [(keep, set()), (keep, set(sources)), (set(), set(sources))]:
        with pytest.raises(ValueError):
            ledger.resolve_overlaps(scope, keep=kept, exclude=excluded)
    ledger.resolve_overlaps(scope, keep=keep, exclude=exclude)
    assert ledger.import_export(export, scope, SyntheticAdapter()) == 0
    assert ledger.cash_summary(date(2024, 1, 3))["CAD"].reported_net_movement == Decimal("4.40")
    third = tmp_path / "third.txt"
    third.write_text("3.30\n")
    ledger.import_export(third, scope, SyntheticAdapter())
    with pytest.raises(ValueError, match="possible duplicate"):
        ledger.cash_summary(date(2024, 1, 3))
