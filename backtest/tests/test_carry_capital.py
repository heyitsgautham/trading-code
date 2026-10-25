"""Capital accounting for the I9/I12 carry streams (carry_capital.py).

Run from the repo root: `uv run pytest backtest/tests/test_carry_capital.py`
"""

import carry_capital as cap
import crypto_costs as cc
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def trades():
    return pd.DataFrame(
        {
            "t0": pd.to_datetime(["2024-01-01", "2024-03-01", "2024-06-10"]),
            "t1": pd.to_datetime(["2024-01-11", "2024-03-01", "2024-06-20"]),
            "gross_bps": [60.0, 10.0, -20.0],
            "worst_perp_adverse_bps": [3000.0, 500.0, 9000.0],
            "worst_basis_adverse_bps": [-40.0, -10.0, -80.0],
        }
    )


def test_recost_swaps_the_fee_tier_and_applies_tax_and_tds(trades):
    net, cost = cap._recost_trades(trades, "taker", 0.0, 0.0)
    assert cost == cc.pair_round_trip(cc.SPOT_TAKER, cc.PERP_TAKER) == 15.0
    np.testing.assert_allclose(net, (trades["gross_bps"] - 15.0) / 1e4)
    net_t, _ = cap._recost_trades(trades, "taker", 0.3, 0.001)
    pre = (trades["gross_bps"].to_numpy() - 15.0) / 1e4
    want = pre - np.where(pre > 0, pre * 0.3, 0.0) - 0.001
    np.testing.assert_allclose(net_t, want)
    assert cap._recost_trades(trades, "maker_bnb", 0, 0)[1] == pytest.approx(9.3)


def test_published_capital_model_reproduces_simple_carry(trades):
    out = cap.reprice(trades, 2, "2024-01-01", "2024-12-31", usdt_apr=0.0, base_asset_apr=0.0)
    years = (pd.Timestamp("2024-12-31") - pd.Timestamp("2024-01-01")) / pd.Timedelta(
        365.25, unit="D"
    )
    net, _ = cap._recost_trades(trades, "taker", 0, 0)
    assert out["carry_pct_yr"] == pytest.approx(round(net.sum() / 2 / years * 100, 4))
    assert out["excess_pct_yr"] == out["total_pct_yr"] == out["carry_pct_yr"]
    assert (out["spot_frac_of_capital"], out["margin_frac_of_capital"]) == (0.5, 0.5)


def test_yield_is_the_opportunity_cost_not_a_bonus(trades):
    out = cap.reprice(trades, 2, "2024-01-01", "2024-12-31", usdt_apr=0.06, base_asset_apr=0.003)
    assert out["base_yield_pct_yr"] == pytest.approx((0.5 * 0.003 + 0.5 * 0.06) * 100)
    assert out["baseline_pct_yr"] == pytest.approx(6.0)
    assert out["excess_pct_yr"] == pytest.approx(out["total_pct_yr"] - 6.0, abs=1e-4)


def test_margin_efficiency_and_leverage_scale_the_carry(trades):
    base = cap.reprice(trades, 2, "2024-01-01", "2024-12-31")
    cross = cap.reprice(trades, 2, "2024-01-01", "2024-12-31", denominator_mult=1.0)
    lev = cap.reprice(trades, 2, "2024-01-01", "2024-12-31", leverage=2.0)
    assert cross["carry_pct_yr"] == pytest.approx(2 * base["carry_pct_yr"], abs=1e-3)
    assert lev["carry_pct_yr"] == pytest.approx(2 * base["carry_pct_yr"], abs=1e-3)
    assert cross["spot_frac_of_capital"] == 1.0


def test_futures_only_structure_earns_full_usdt_yield_less_the_drag(trades):
    out = cap.reprice(
        trades,
        2,
        "2024-01-01",
        "2024-12-31",
        structure="futures_only",
        quarterly_basis_drag_apr=0.01,
    )
    base = cap.reprice(trades, 2, "2024-01-01", "2024-12-31")
    assert out["base_yield_pct_yr"] == pytest.approx(6.0)
    assert out["carry_pct_yr"] == pytest.approx(base["carry_pct_yr"] - 1.0, abs=1e-3)
    assert "ILLUSTRATIVE" in out["note"]
    with pytest.raises(ValueError, match="unknown structure"):
        cap.reprice(trades, 2, "2024-01-01", "2024-12-31", structure="spot_only")
    assert cap.reprice(trades.iloc[:0], 2, "2024-01-01", "2024-12-31") == {"n": 0}


def test_daily_equity_spreads_each_trade_over_its_hold(trades):
    net = np.array([0.01, 0.002, -0.004])
    eq, daily = cap._daily_equity(trades, net, 1, 1.0, 0.0, "2024-01-01", "2024-12-31")
    jan = daily[:10]
    np.testing.assert_allclose(jan, 0.001)  # 0.01 over ten days, exit day excluded
    assert daily[10] == 0.0
    assert daily[60] == pytest.approx(0.002)  # same-day trade lands on its day
    assert eq.iloc[-1] == pytest.approx(1 + net.sum())
    eq2, d2 = cap._daily_equity(trades, net, 1, 1.0, 3.6525, "2024-01-01", "2024-01-11")
    assert d2[0] == pytest.approx(0.001 + 0.0001)  # carry plus 3.6525%/yr of daily yield
    # A trade whose exit falls past the window is left out of the curve.
    _, d3 = cap._daily_equity(trades, net, 1, 1.0, 0.0, "2024-01-01", "2024-01-10")
    assert not d3.any()


def test_curve_stats():
    eq = pd.Series([1.0, 1.1, 0.99, 1.2])
    daily = np.array([0.0, 0.1, -0.11, 0.21])
    s = cap._curve_stats(eq, daily)
    assert s["max_dd_pct"] == pytest.approx(-10.0)
    assert s["return_over_abs_maxdd"] == pytest.approx(round(0.2 / 0.1, 3))


def test_liquidation_check_isolated_versus_cross(trades):
    out = cap.liquidation_check(trades, leverage_grid=[1, 5, 20])
    assert out["by_leverage"]["1x"]["isolated_margin_n_breach"] == 0
    five = out["by_leverage"]["5x"]
    assert five["threshold_pct"] == pytest.approx(19.5)
    assert five["isolated_margin_n_breach"] == 2  # the 30% and 90% perp moves
    twenty = out["by_leverage"]["20x"]
    assert twenty["isolated_margin_n_breach"] == 3
    assert twenty["cross_margin_n_breach"] == 0  # netted basis moves stay under 1%
    assert twenty["cross_margin_worst_pct"] == pytest.approx(0.8)
    assert cap.liquidation_check(trades.iloc[:0]) == {"n": 0}
