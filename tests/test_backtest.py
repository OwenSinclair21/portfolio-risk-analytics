import numpy as np
import pandas as pd
import pytest

from portfolio_analytics.backtest import run_backtest


@pytest.fixture
def dates():
    # Synthetic market: every weekday is a session. Live data uses XTSE.
    return pd.bdate_range("2020-01-01", "2020-04-30")


@pytest.fixture
def prices(dates):
    rng = np.random.default_rng(42)
    moves = rng.normal(0, [0.008, 0.015], size=(len(dates), 2))
    return pd.DataFrame(
        100 * np.cumprod(1 + moves, axis=0),
        index=dates,
        columns=["A", "B"],
    )


def run(prices, strategy="equal_weight", cost_bps=0):
    return run_backtest(
        prices,
        prices.index,
        strategy,
        lookback_months=1,
        max_weight=1.0,
        initial_cash=1_000,
        cost_bps=cost_bps,
    )


def test_monthly_schedule_and_training_cutoff(prices):
    result = run(prices)
    expected = pd.to_datetime(["2020-02-03", "2020-03-02", "2020-04-01"])
    assert result.rebalances.index.equals(expected)
    for execution, trade in result.rebalances.iterrows():
        assert trade["last_training_return"] < execution.to_period("M").start_time


def test_future_price_change_cannot_change_earlier_decisions(prices):
    original = run(prices, "minimum_variance")
    changed = prices.copy()
    changed.loc["2020-03-02":, "A"] *= 1.75
    rerun = run(changed, "minimum_variance")

    # Even the March 2 target must be identical: it was decided using February.
    pd.testing.assert_frame_equal(
        original.rebalances.loc[:"2020-03-02", ["A", "B"]],
        rerun.rebalances.loc[:"2020-03-02", ["A", "B"]],
    )
    pd.testing.assert_frame_equal(
        original.daily.loc[:"2020-02-28"],
        rerun.daily.loc[:"2020-02-28"],
    )


def test_execution_day_jump_is_not_earned_by_initial_cash(dates):
    flat = pd.DataFrame(100.0, index=dates, columns=["A", "B"])
    flat.loc["2020-02-03":, "A"] = 200.0
    result = run(flat)
    assert result.daily.iloc[0]["value_cad"] == pytest.approx(1_000)
    assert result.daily.iloc[0]["gross_return"] == pytest.approx(0)


def test_holdings_drift_until_next_rebalance(dates):
    flat = pd.DataFrame(100.0, index=dates, columns=["A", "B"])
    flat.loc["2020-02-04":, "A"] = 200.0
    flat.loc["2020-02-05":, "A"] = 300.0
    result = run(flat)

    # Start with $500 in each. A goes $500 -> $1,000 -> $1,500.
    assert result.daily.loc["2020-02-04", "value_cad"] == pytest.approx(1_500)
    assert result.daily.loc["2020-02-05", "value_cad"] == pytest.approx(2_000)
    # To restore 50/50 in March, sell $500 of A and buy $500 of B.
    assert result.rebalances.loc["2020-03-02", "dollars_traded"] == pytest.approx(1_000)


def test_flat_prices_charge_initial_fee_only(dates):
    flat = pd.DataFrame(100.0, index=dates, columns=["A", "B"])
    result = run(flat, cost_bps=10)
    invested = 1_000 / 1.001
    assert result.daily.iloc[-1]["value_cad"] == pytest.approx(invested)
    assert result.daily["fee_cad"].sum() == pytest.approx(1_000 - invested)


def test_net_returns_reconcile_to_final_wealth(prices):
    result = run(prices, cost_bps=5)
    reconstructed = 1_000 * (1 + result.daily["net_return"]).cumprod()
    np.testing.assert_allclose(reconstructed, result.daily["value_cad"])