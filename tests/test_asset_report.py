import numpy as np
import pandas as pd
import pytest

from portfolio_analytics.market_data import expected_sessions
from portfolio_analytics.prices import daily_returns
from portfolio_analytics.report import asset_statistics


def test_toronto_calendar_skips_canada_day():
    sessions = expected_sessions("2024-06-28", "2024-07-03")
    expected = pd.to_datetime(["2024-06-28", "2024-07-02"])
    assert sessions.equals(expected)


def test_asset_summary_matches_known_example():
    # Synthetic dates a half-year apart make the CAGR easy to check by hand.
    # The risk calculations use a separate daily fixture below.
    annual_prices = pd.DataFrame(
        {"ETF": [100.0, 110.0, 121.0]},
        index=pd.to_datetime(["2023-01-01", "2023-07-01", "2024-01-01"]),
    )
    sessions = pd.to_datetime(["2024-01-08", "2024-01-09", "2024-01-10"])
    daily_prices = pd.DataFrame({"ETF": [100.0, 110.0, 99.0]}, index=sessions)
    daily = daily_returns(daily_prices, sessions)

    annual = asset_statistics(annual_prices, annual_prices.pct_change().iloc[1:])
    assert annual.loc["ETF", "total_return"] == pytest.approx(0.21)
    assert annual.loc["ETF", "cagr"] == pytest.approx(0.21, abs=0.0002)

    stats = asset_statistics(daily_prices, daily)
    assert stats.loc["ETF", "annualized_arithmetic_mean"] == pytest.approx(0)
    # Sample variance of [+0.10, -0.10] is 0.02.
    assert stats.loc["ETF", "annualized_volatility"] == pytest.approx(
        np.sqrt(0.02 * 252)
    )