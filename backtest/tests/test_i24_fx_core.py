"""I24 forex core (i24_fx_core.py): indicators, costs, positions and the segment ledger.

Run from the repo root: `uv run pytest backtest/tests/test_i24_fx_core.py`
"""

import i24_fx_core as F
import numpy as np
import pandas as pd
import pytest


def daily(closes, start="2024-01-01"):
    idx = pd.date_range(start, periods=len(closes), freq="D")
    c = np.asarray(closes, float)
    return pd.DataFrame({"open": c, "high": c + 0.001, "low": c - 0.001, "close": c}, index=idx)


@pytest.fixture
def walk():
    rng = np.random.default_rng(24)
    c = 1.1 * np.exp(np.cumsum(rng.normal(0, 0.006, 900)))
    return daily(c, "2021-01-01")


def test_round_trip_cost_in_bps_of_price():
    assert F.rt_bps("EURUSD", 1.10) == pytest.approx(1.2e-4 / 1.10 * 1e4)
    assert F.rt_bps("USDJPY", 150.0) == pytest.approx(1.2e-2 / 150 * 1e4)
    assert set(F.PAIRS) >= {"EURUSD", "GBPJPY"} and F.NPAIRS == 10


def test_rsi_is_flat_50_without_moves_and_saturates_on_trends():
    assert (F.rsi(pd.Series(np.ones(10))) == 50.0).all()
    up = pd.Series(np.linspace(1, 2, 30))
    assert F.rsi(up).iloc[-1] > 99
    assert F.rsi(up.iloc[::-1].reset_index(drop=True)).iloc[-1] < 1


def test_atr_true_range_includes_gaps():
    df = pd.DataFrame({"high": [1.0, 1.5], "low": [0.9, 1.4], "close": [0.95, 1.45]})
    a = F.atr(df, n=1)
    assert a.iloc[1] == pytest.approx(1.5 - 0.95)


def test_sma_positions_are_the_sign_of_close_minus_sma():
    d = daily([1, 2, 3, 2, 1, 1, 2])
    pos = F._positions_A(d, "sma", 3)
    sma = d["close"].rolling(3).mean()
    np.testing.assert_array_equal(pos.iloc[2:], np.sign(d["close"] - sma).iloc[2:])
    assert (pos.iloc[:2] == 0).all()


def test_donchian_positions_use_prior_highs_and_half_length_lows():
    d = daily([10, 10, 10, 10.6, 11.2, 10.0, 9.0])
    d["high"] = d["close"] + 0.5
    d["low"] = d["close"] - 0.5
    pos = F._positions_A(d, "don", 2)
    # Long once the close clears the prior two highs (10.5); short once it
    # breaks the prior one-bar low.
    assert pos.tolist() == [0, 0, 0, 1, 1, -1, -1]


def test_positions_never_read_a_later_bar(walk):
    for kind, n in (("sma", 50), ("don", 20)):
        full = F._positions_A(walk, kind, n)
        head = F._positions_A(walk.iloc[:500], kind, n)
        np.testing.assert_array_equal(head.to_numpy(), full.iloc[:500].to_numpy())


def test_ledger_earns_yesterdays_position_and_pays_turnover():
    d = daily([1.10, 1.11, 1.12, 1.10])
    pos = pd.Series([1.0, 1.0, 0.0, 0.0], index=d.index)
    nd, nx, segs = F._ledger_and_segments("EURUSD", d, pos)
    half = 0.5 * F.rt_bps("EURUSD", d["close"]) / 1e4
    assert nd.iloc[0] == pytest.approx(-half.iloc[0])
    assert nd.iloc[1] == pytest.approx(1.11 / 1.10 - 1)
    assert nd.iloc[2] == pytest.approx(1.12 / 1.11 - 1 - half.iloc[2])
    assert nx.iloc[2] == pytest.approx(1.12 / 1.11 - 1 - half.iloc[2] * F.STRESS)
    (seg,) = segs.itertuples()
    assert seg.side == 1 and seg.exit_ts == d.index[2]
    assert seg.net_bps == pytest.approx(nd.sum() * 1e4)


def test_a_flip_day_is_counted_once():
    """The flip day's return belongs to the old side, its cost is split."""
    d = daily([1.10, 1.11, 1.12, 1.10, 1.09, 1.11, 1.12, 1.13])
    pos = pd.Series([0, 1, 1, -1, -1, 1, 0, 0.0], index=d.index)
    nd, nx, segs = F._ledger_and_segments("EURUSD", d, pos)
    assert segs["side"].tolist() == [1, -1, 1]
    assert segs["net_bps"].sum() == pytest.approx(nd.sum() * 1e4)
    assert segs["net_stress"].sum() == pytest.approx(nx.sum() * 1e4)
    half = 0.5 * F.rt_bps("EURUSD", d["close"]) / 1e4
    long1 = (1.12 / 1.11 - 1) + (1.10 / 1.12 - 1)  # held on days 2 and 3
    cost1 = half.iloc[1] + 0.5 * 2 * half.iloc[3]  # full entry, half the flip
    assert segs["net_bps"].iloc[0] == pytest.approx((long1 - cost1) * 1e4)


@pytest.mark.parametrize("kind", ["sma", "don"])
def test_segments_reconcile_with_the_ledger_on_a_long_series(walk, kind):
    pos = F._positions_A(walk, kind, 20)
    nd, nx, segs = F._ledger_and_segments("GBPUSD", walk, pos)
    assert len(segs) > 20
    assert segs["net_bps"].sum() == pytest.approx(nd.sum() * 1e4)
    assert segs["net_stress"].sum() == pytest.approx(nx.sum() * 1e4)


def test_vol_scaled_tsmom_segments_also_reconcile(walk):
    segs, port, portx = F.fam_T({"EURUSD": {"d": walk}}, [63], "M", 0.10)
    assert segs["net_bps"].sum() == pytest.approx(port.sum() * 1e4)
    assert (segs["entry_ts"] < segs["exit_ts"]).all()


def test_family_a_portfolio_is_the_pair_average(walk):
    other = walk * 1.2
    segs, port, portx = F.fam_A({"EURUSD": {"d": walk}, "GBPUSD": {"d": other}}, "sma", 50)
    a = F._ledger_and_segments("EURUSD", walk, F._positions_A(walk, "sma", 50))[0]
    b = F._ledger_and_segments("GBPUSD", other, F._positions_A(other, "sma", 50))[0]
    pd.testing.assert_series_equal(port, (a + b) / 2, check_names=False)
    assert set(segs["pair"]) == {"EURUSD", "GBPUSD"}
    assert (portx <= port + 1e-15).all()


def test_event_trade_costs():
    ev = F._event_trade("EURUSD", -1, pd.Timestamp("2024-03-01"), 1.10, 1.089, "time")
    assert ev["gross_bps"] == pytest.approx(100.0)
    assert ev["net_bps"] == pytest.approx(100.0 - F.rt_bps("EURUSD", 1.10))
    assert ev["net_stress"] == pytest.approx(100.0 - 1.5 * F.rt_bps("EURUSD", 1.10))
    inr = F._event_trade("USDINR", 1, pd.Timestamp("2024-03-01"), 83.0, 83.0, "time")
    assert inr["net_bps"] == -F.USDINR_COST_BPS
