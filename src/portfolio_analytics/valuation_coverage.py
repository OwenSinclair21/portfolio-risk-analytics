"""Summarize evidence availability without exposing account records."""

from collections import Counter
from collections.abc import Iterable

from portfolio_analytics.ledger import CURRENCIES
from portfolio_analytics.period_change import valuation_endpoint


def endpoint_coverage(endpoint: dict) -> dict:
    issues = list(endpoint["issues"])
    for currency, cash in endpoint["cash"].items():
        if cash["reconciliation_status"] == "statement_mismatch":
            issues.append(f"statement_mismatch:{currency}")
    return {
        "date": endpoint["as_of"], "value_cad": endpoint["value_cad"],
        "status": "unusable" if issues or endpoint["value_cad"] is None else "available",
        "positions_source": endpoint["positions_source"], "cash_basis": endpoint["cash_basis"],
        "valuation_basis": endpoint.get("valuation_basis", "broker_reference"),
        "cash_statement": endpoint["cash_statement"], "fx_observation": endpoint["fx_observation"],
        "issues": issues,
    }


def coverage_summary(report: dict) -> dict:
    if "daily_coverage_summary" in report:
        return report["daily_coverage_summary"]
    snapshots = (row["reconstruction"] for row in report.get("historical_valuations", []))
    return summarize_valuations(snapshots if "historical_valuations" in report else [report["valuation"]])


def summarize_valuations(valuations: Iterable[dict], *, daily: bool = False) -> dict:
    quantity_checks = Counter()
    value_checks = Counter()
    cash_sources = {currency: Counter() for currency in CURRENCIES}
    holdings = mapped = priced = converted = compared_dates = supported_dates = 0
    fx_required = fx_available = 0
    dates = 0
    statuses = Counter()
    for valuation in valuations:
        dates += 1
        if daily:
            coverage = endpoint_coverage(valuation_endpoint(valuation))
            statuses["available" if coverage["status"] == "available" else "gap"] += 1
        snapshot = valuation.get("reconstruction", valuation)
        for holding in snapshot["holdings"].values():
            holdings += 1
            mapped += holding["listing"] is not None
            priced += holding["close"] is not None
            converted += holding["value_cad"] is not None
        account = snapshot["account_snapshot"]
        supported_dates += account["value_cad"] is not None
        for currency, row in account["cash"].items():
            cash_sources[currency][row["source"]] += 1
        fx_required += snapshot["fx_required"]
        fx_available += snapshot["fx_observation"] is not None
        if "broker_comparison" in snapshot:
            compared_dates += 1
            comparison = snapshot["broker_comparison"]
            value_checks.update(comparison["counts"])
            quantity_checks.update(comparison["quantity_counts"])
    return {
        **({"daily_history_status_counts": dict(statuses)} if daily else {}),
        "valuation_dates": dates, "dates_with_broker_reference": compared_dates,
        "dates_with_complete_reconstruction_inputs": supported_dates, "held_symbol_dates": holdings,
        "mapped_symbol_dates": mapped, "with_exact_close": priced, "with_cad_security_value": converted,
        "known_fx_required_dates": fx_required, "with_required_fx": fx_available,
        "quantity_checks": dict(quantity_checks), "broker_value_comparisons": dict(value_checks),
        "cash_sources_by_currency_and_date": {key: dict(counts) for key, counts in cash_sources.items()},
    }
