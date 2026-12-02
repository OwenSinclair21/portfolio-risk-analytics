"""Monthly walk-forward simulation with close execution and proportional costs."""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from portfolio_analytics.optimization import minimum_variance_weights
from portfolio_analytics.prices import daily_returns


@dataclass
class BacktestResult:
    daily: pd.DataFrame
    rebalances: pd.DataFrame


def rebalance_positions(
    holdings: np.ndarray,
    cash: float,
    target: np.ndarray,
    cost_rate: float,
) -> tuple[np.ndarray, float, float]:
    """Return new holdings, dollars traded, and fees for a fully invested trade."""
    wealth = float(holdings.sum() + cash)

    if cost_rate == 0:
        new_holdings = target * wealth
    else:
        # The dollars available to invest equal wealth minus the trading fee.
        # The fee itself depends on how many dollars we buy and sell.
        low, high = 0.0, wealth
        for _ in range(60):
            invested = (low + high) / 2
            dollars_traded = np.abs(target * invested - holdings).sum()
            if invested + cost_rate * dollars_traded > wealth:
                high = invested
            else:
                low = invested
        new_holdings = target * ((low + high) / 2)

    traded = float(np.abs(new_holdings - holdings).sum())
    fee = cost_rate * traded
    return new_holdings, traded, fee


def run_backtest(
    prices: pd.DataFrame,
    sessions: pd.DatetimeIndex,
    strategy: str,
    *,
    lookback_months: int = 36,
    max_weight: float = 0.35,
    initial_cash: float = 100_000,
    cost_bps: float = 5.0,
) -> BacktestResult:
    """Run one strategy on complete exchange sessions from a month-aligned snapshot."""
    if strategy not in {"minimum_variance", "equal_weight"}:
        raise ValueError("Unknown strategy.")
    if not isinstance(lookback_months, int) or lookback_months < 1:
        raise ValueError("lookback_months must be a positive integer.")
    if not np.isfinite(initial_cash) or initial_cash <= 0:
        raise ValueError("initial_cash must be positive and finite.")
    if not np.isfinite(cost_bps) or not 0 <= cost_bps < 10_000:
        raise ValueError("cost_bps must be in [0, 10000).")

    returns = daily_returns(prices, sessions)
    n_assets = prices.shape[1]
    if not 0 < max_weight <= 1 or n_assets * max_weight < 1 - 1e-12:
        raise ValueError("The weight cap must permit a fully invested portfolio.")

    months = prices.index.to_period("M")
    start_month = months[0] + lookback_months
    test_dates = prices.index[months >= start_month]
    if test_dates.empty:
        raise ValueError("Insufficient history for the lookback and evaluation period.")

    equal_target = np.full(n_assets, 1 / n_assets)
    holdings = np.zeros(n_assets)
    cash = float(initial_cash)
    yesterday_value = float(initial_cash)
    previous_month = None
    daily_rows = []
    trade_rows = []

    for date in test_dates:
        # These holdings were already owned at yesterday's close.
        holdings *= 1 + returns.loc[date].to_numpy(dtype=float)
        pretrade_value = float(holdings.sum() + cash)
        gross_return = pretrade_value / yesterday_value - 1
        fee = 0.0
        traded = 0.0

        month = date.to_period("M")
        if month != previous_month:
            window_start = (month - lookback_months).start_time
            training = returns.loc[
                (returns.index >= window_start)
                & (returns.index < month.start_time)
            ]
            if len(training) < 2:
                raise ValueError(f"Too few training observations before {date.date()}.")

            if strategy == "minimum_variance":
                target = minimum_variance_weights(
                    training.cov(), max_weight=max_weight
                ).to_numpy()
            else:
                target = equal_target

            holdings, traded, fee = rebalance_positions(
                holdings, cash, target, cost_bps / 10_000
            )
            cash = 0.0
            trade_rows.append({
                "execution_date": date,
                "first_training_return": training.index[0],
                "last_training_return": training.index[-1],
                "training_observations": len(training),
                "dollars_traded": traded,
                "fee_cad": fee,
                **dict(zip(prices.columns, target)),
            })
            previous_month = month

        value = float(holdings.sum() + cash)
        daily_rows.append({
            "date": date,
            "value_cad": value,
            "gross_return": gross_return,
            "net_return": value / yesterday_value - 1,
            "fee_cad": fee,
            "traded_fraction": traded / pretrade_value,
        })
        yesterday_value = value

    return BacktestResult(
        daily=pd.DataFrame(daily_rows).set_index("date"),
        rebalances=pd.DataFrame(trade_rows).set_index("execution_date"),
    )