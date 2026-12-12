"""Trailing sample volatility from verified session-to-session account returns."""

from datetime import date
from decimal import Decimal, localcontext
from itertools import pairwise
from statistics import stdev

from portfolio_analytics.benchmark import BenchmarkSeries
from portfolio_analytics.daily_history import validated_performance_intervals
from portfolio_analytics.trading_calendar import CALENDAR, TRADING_DAYS, trailing_sessions


WINDOW = 60


def _scale_to_year(session_stddev: Decimal) -> Decimal:
    return session_stddev * Decimal(TRADING_DAYS).sqrt()


def _session_return(first: date, last: date, missing: dict, links: dict) -> dict:
    row = {"start": first, "end": last, "return_pct": None}
    missing_endpoints = [day for day in (first, last) if day in missing]
    if missing_endpoints:
        return {**row, "status": "missing_session_valuation", "missing_dates": missing_endpoints}

    # Supported holiday or weekend observations can split one trading-session return.
    # The validated daily links connect the endpoints in increasing date order.
    day = first
    parts = []
    while day < last:
        link = links[day]
        parts.append(link)
        day = link["end"]
    failures = [{key: link[key] for key in ("start", "end", "status", "issues", "missing_flow_valuation_dates")}
                for link in parts if link["status"] != "calculated"]
    if failures:
        return {**row, "status": "unsupported_return", "failed_intervals": failures}
    if len(parts) == 1:
        rate = parts[0]["return_pct"]
    else:
        growth = Decimal(1)
        for link in parts:
            growth *= 1 + link["return_pct"] / 100
        rate = (growth - 1) * 100
    return {**row, "status": "calculated", "return_pct": rate, "source_interval_count": len(parts)}


def trailing_volatility(history: dict) -> dict:
    """Require 60 consecutive session returns ending at the calendar cutoff."""
    sessions = trailing_sessions(history["end"], WINDOW + 1)
    days = {row["date"]: row for row in history["days"]}
    links = {link["start"]: link for link in validated_performance_intervals(history)}
    missing = {}
    for day in sessions:
        if day < history["start"]:
            missing[day] = ["outside_selected_period"]
        elif day not in days:
            missing[day] = ["missing_history_date"]
        elif days[day]["status"] != "available":
            missing[day] = days[day]["issues"]

    with localcontext() as context:
        context.prec = 50
        returns = [_session_return(first, last, missing, links) for first, last in pairwise(sessions)]
        rates = [row["return_pct"] for row in returns if row["status"] == "calculated"]
        daily = stdev(rates) if len(rates) == WINDOW else None
        annualized = _scale_to_year(daily) if daily is not None else None

    return {
        "scope": history["scope"], "currency": history["currency"], "as_of": history["end"],
        "calendar": CALENDAR, "method": "sample_stddev_of_session_time_weighted_returns",
        "annualization_sessions": TRADING_DAYS, "required_returns": WINDOW, "supported_returns": len(rates),
        "window_start": sessions[0] if sessions else None, "window_end": sessions[-1] if sessions else None,
        "status": "calculated" if daily is not None else "unavailable",
        "issues": [] if sessions else ["outside_supported_calendar_window"],
        "session_volatility_pct": daily, "annualized_volatility_pct": annualized,
        "missing_valuations": [{"date": day, "issues": issues} for day, issues in missing.items()],
        "session_returns": returns,
    }


def benchmark_risk(account_volatility: dict, series: BenchmarkSeries) -> dict:
    """Compare the two series only when the complete 60-session sample is paired."""
    if account_volatility["currency"] != "CAD":
        raise ValueError("Account and benchmark volatility must use the same CAD basis.")
    pairs = []
    missing = set()
    benchmark_rates = []
    active_rates = []
    with localcontext() as context:
        context.prec = 50
        for session in account_volatility["session_returns"]:
            index = series.period_return(session["start"], session["end"])
            missing.update(index["missing_dates"])
            account_rate = session["return_pct"]
            index_rate = index["return_pct"]
            active = None
            if session["status"] == "calculated" and index_rate is not None:
                active = account_rate - index_rate
                active_rates.append(active)
                benchmark_rates.append(index_rate)
            pairs.append({
                "start": session["start"], "end": session["end"], "account_status": session["status"],
                "account_return_pct": account_rate, "benchmark_return_pct": index_rate, "active_return_pp": active,
                "benchmark_opening": index["opening"], "benchmark_closing": index["closing"],
                "missing_benchmark_dates": index["missing_dates"],
                "missing_account_dates": session.get("missing_dates", []),
                "failed_account_intervals": session.get("failed_intervals", []),
            })
        complete = len(active_rates) == WINDOW and account_volatility["status"] == "calculated"
        benchmark_vol = _scale_to_year(stdev(benchmark_rates)) if complete else None
        tracking_error = _scale_to_year(stdev(active_rates)) if complete else None
    issues = list(account_volatility["issues"])
    if account_volatility["status"] != "calculated":
        issues.append("incomplete_account_return_window")
    if missing:
        issues.append("missing_benchmark_valuations")
    return {
        **{key: account_volatility[key] for key in (
            "scope", "currency", "calendar", "as_of", "window_start", "window_end",
            "required_returns", "annualization_sessions",
        )},
        "benchmark": series.evidence(), "method": "sample_stddev_of_paired_session_active_returns",
        "status": "calculated" if complete else "unavailable", "issues": issues,
        "paired_return_count": len(active_rates), "missing_benchmark_dates": sorted(missing),
        "missing_account_valuations": account_volatility["missing_valuations"], "session_pairs": pairs,
        "account_annualized_volatility_pct": account_volatility["annualized_volatility_pct"] if complete else None,
        "benchmark_annualized_volatility_pct": benchmark_vol, "annualized_tracking_error_pp": tracking_error,
    }
