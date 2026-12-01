"""Validation and return calculations for aligned daily adjusted prices."""

import numpy as np
import pandas as pd
from pandas.api.types import is_bool_dtype, is_numeric_dtype


def validate_prices(
    prices: pd.DataFrame,
    expected_sessions: pd.DatetimeIndex,
) -> None:
    """Validate a wide price table with one row per expected trading session."""
    if prices.empty or len(prices) < 2:
        raise ValueError("Provide at least two rows of adjusted prices.")

    if not isinstance(prices.index, pd.DatetimeIndex):
        raise ValueError("Prices must use a DatetimeIndex.")

    if not prices.index.is_unique:
        raise ValueError("Prices contain duplicate dates.")

    if not prices.index.is_monotonic_increasing:
        raise ValueError("Price dates must be sorted from oldest to newest.")

    if not prices.columns.is_unique:
        raise ValueError("Each ETF must have a unique column name.")

    if not prices.index.equals(expected_sessions):
        missing = expected_sessions.difference(prices.index)
        unexpected = prices.index.difference(expected_sessions)
        raise ValueError(
            "Price dates do not match expected trading sessions. "
            f"Missing: {missing.strftime('%Y-%m-%d').tolist()}. "
            f"Unexpected: {unexpected.strftime('%Y-%m-%d').tolist()}."
        )

    for ticker, column in prices.items():
        if not is_numeric_dtype(column) or is_bool_dtype(column):
            raise ValueError(f"{ticker} prices must be numeric.")

        values = column.to_numpy(dtype=float, na_value=np.nan)
        invalid = ~np.isfinite(values) | (values <= 0)
        if invalid.any():
            first_bad_date = column.index[invalid][0].date()
            raise ValueError(
                f"{ticker} has an invalid adjusted price on {first_bad_date}."
            )


def daily_returns(
    prices: pd.DataFrame,
    expected_sessions: pd.DatetimeIndex,
) -> pd.DataFrame:
    """Calculate close-to-close simple returns, indexed by the ending session."""
    validate_prices(prices, expected_sessions)
    return prices.pct_change(fill_method=None).iloc[1:]