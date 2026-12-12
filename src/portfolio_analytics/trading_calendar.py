"""Toronto session dates and the annualization convention shared by risk reports."""

from datetime import date

import exchange_calendars as xcals
import pandas as pd


CALENDAR = "XTSE"
TRADING_DAYS = 252


def expected_sessions(start: str, end_exclusive: str) -> pd.DatetimeIndex:
    """Return Toronto trading dates in the half-open interval [start, end)."""
    calendar = xcals.get_calendar(CALENDAR)
    last_day = pd.Timestamp(end_exclusive) - pd.Timedelta(days=1)
    return calendar.sessions_in_range(start, last_day).tz_localize(None)


def trailing_sessions(as_of: date, count: int) -> list[date]:
    """End on the last scheduled session on or before as_of, even if its valuation is missing."""
    cal = xcals.get_calendar(CALENDAR)
    if not cal.first_session.date() <= as_of <= cal.last_session.date():
        return []
    stop = cal.sessions.searchsorted(pd.Timestamp(as_of), side="right")
    if stop < count:
        return []
    return list(cal.sessions[stop - count:stop].date)
