"""Trailing sample volatility from verified session-to-session account returns."""

from datetime import date
from decimal import Decimal, localcontext
from itertools import pairwise
from statistics import stdev

from portfolio_analytics.daily_history import validated_performance_intervals
from portfolio_analytics.trading_calendar import CALENDAR, TRADING_DAYS, trailing_sessions


WINDOW = 60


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
        annualized = daily * Decimal(TRADING_DAYS).sqrt() if daily is not None else None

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
