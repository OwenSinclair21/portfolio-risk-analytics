"""Observed peak-to-trough losses on a settled account's time-weighted return series."""

from decimal import Decimal, localcontext
from itertools import groupby, pairwise


def _stretch(intervals: list[dict]) -> dict:
    """Follow one unit of capital from the opening observation of a connected stretch."""
    level = high = Decimal(1)
    high_date = intervals[0]["start"]
    deepest = Decimal(0)
    peak_date = trough_date = None
    with localcontext() as context:
        context.prec = 50  # Match the precision of the linked period returns.
        for interval in intervals:
            end = interval["end"]
            rate = interval["return_pct"]
            if rate is None or not rate.is_finite() or rate < -100:
                raise ValueError("A calculated interval needs a finite return of at least -100%.")
            level *= 1 + rate / 100
            if level > high:
                high, high_date = level, end
            loss = (level / high - 1) * 100
            if loss < deepest:
                deepest, peak_date, trough_date = loss, high_date, end
    return {
        "start": intervals[0]["start"], "end": intervals[-1]["end"], "interval_count": len(intervals),
        "max_drawdown_pct": deepest, "peak_date": peak_date, "trough_date": trough_date,
    }


def observed_drawdown(history: dict) -> dict:
    """Use calculated period percentages only. Each failed link resets the running peak."""
    intervals = history["performance_intervals"]
    observed = [row["date"] for row in history["days"] if row["status"] == "available"]
    for link, (first, last) in zip(intervals, pairwise(observed), strict=True):
        if (link["start"], link["end"]) != (first, last) or not history["start"] <= first < last <= history["end"]:
            raise ValueError("Performance intervals must join consecutive observed dates in the requested period.")

    stretches = []
    breaks = []
    for calculated, group in groupby(intervals, key=lambda link: link["status"] == "calculated"):
        if calculated:
            stretches.append(_stretch(list(group)))
        else:
            breaks.extend({k: link[k] for k in ("start", "end", "status", "issues", "missing_flow_valuation_dates")}
                          for link in group)

    worst = min(stretches, key=lambda stretch: stretch["max_drawdown_pct"], default=None)
    complete = len(stretches) == 1 and (worst["start"], worst["end"]) == (history["start"], history["end"])
    status = "unavailable" if worst is None else "complete" if complete else "partial"
    return {
        "scope": history["scope"], "start": history["start"], "end": history["end"],
        "method": "linked_time_weighted_returns_at_supported_closes", "currency": history["currency"],
        "status": status, "first_supported_date": observed[0] if observed else None,
        "last_supported_date": observed[-1] if observed else None,
        "unvalued_calendar_days": len(history["days"]) - len(observed),
        "stretches": stretches, "breaks": breaks, "worst_observed": worst,
        "full_period_max_drawdown_pct": worst["max_drawdown_pct"] if complete else None,
    }
