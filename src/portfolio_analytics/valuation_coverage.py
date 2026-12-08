"""Summarize evidence availability without exposing account records."""

from collections import Counter

from portfolio_analytics.ledger import CURRENCIES


def coverage_summary(report: dict) -> dict:
    valuation = report["valuation"]
    snapshots = [row["reconstruction"] for row in report.get("historical_valuations", [])]
    if not snapshots:
        snapshots = [valuation.get("reconstruction", valuation)]
    quantity_checks = Counter()
    value_checks = Counter()
    cash_sources = {currency: Counter() for currency in CURRENCIES}
    holdings = mapped = priced = converted = compared_dates = supported_dates = 0
    fx_required = fx_available = 0
    for snapshot in snapshots:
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
        "valuation_dates": len(snapshots), "dates_with_broker_reference": compared_dates,
        "dates_with_complete_reconstruction_inputs": supported_dates, "held_symbol_dates": holdings,
        "mapped_symbol_dates": mapped, "with_exact_close": priced, "with_cad_security_value": converted,
        "known_fx_required_dates": fx_required, "with_required_fx": fx_available,
        "quantity_checks": dict(quantity_checks), "broker_value_comparisons": dict(value_checks),
        "cash_sources_by_currency_and_date": {key: dict(counts) for key, counts in cash_sources.items()},
    }
