import numpy as np
import pandas as pd
import pytest

from portfolio_analytics.prices import daily_returns, validate_prices


@pytest.fixture
def sessions():
    return pd.to_datetime(["2024-01-08", "2024-01-09", "2024-01-10"])


@pytest.fixture
def prices(sessions):
    return pd.DataFrame(
        {
            "EQUITY": [100.0, 110.0, 99.0],
            "BOND": [50.0, 50.0, 51.0],
        },
        index=sessions,
    )


def test_daily_returns_match_hand_calculation(prices, sessions):
    result = daily_returns(prices, sessions)

    assert result.index.equals(sessions[1:])
    np.testing.assert_allclose(result["EQUITY"], [0.10, -0.10])
    np.testing.assert_allclose(result["BOND"], [0.0, 0.02])


def test_compounded_returns_match_price_change(prices, sessions):
    returns = daily_returns(prices, sessions)
    compounded = (1 + returns).prod() - 1
    price_change = prices.iloc[-1] / prices.iloc[0] - 1

    np.testing.assert_allclose(compounded, price_change)
    assert compounded["EQUITY"] == pytest.approx(-0.01)


def test_missing_entire_session_is_rejected(prices, sessions):
    incomplete = prices.drop(index=sessions[1])

    with pytest.raises(ValueError, match="2024-01-09"):
        daily_returns(incomplete, sessions)


def test_duplicate_dates_are_rejected(prices, sessions):
    duplicated = pd.concat([prices.iloc[:1], prices])

    with pytest.raises(ValueError, match="duplicate dates"):
        validate_prices(duplicated, sessions)


@pytest.mark.parametrize("bad_price", [np.nan, 0.0, np.inf])
def test_invalid_price_identifies_asset_and_date(prices, sessions, bad_price):
    prices.loc[sessions[1], "BOND"] = bad_price

    with pytest.raises(ValueError, match="BOND.*2024-01-09"):
        validate_prices(prices, sessions)