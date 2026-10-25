"""I23 long/cash harness: signal families, the daily simulator and its metrics.

PREREG-I23 locks the conventions these tests hold: signals on closed daily
bars, fills at the next open, 8 bp per leg, funding paid on each day held.

Run from the repo root: `uv run pytest backtest/i23_core/test_i23_lib.py`
"""

import i23_lib as L
import numpy as np
import pandas as pd
import pytest

LEG = 8e-4


def frame(opens, closes, start="2024-01-01"):
    n = len(closes)
    dt = pd.date_range(start, periods=n, freq="D")
    o, c = np.asarray(opens, float), np.asarray(closes, float)
    return pd.DataFrame(
        {"datetime": dt, "open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c}
    )


@pytest.fixture
def walk():
    rng = np.random.default_rng(3)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 400)))
    o = np.r_[100.0, c[:-1]] * (1 + rng.normal(0, 0.002, 400))
    return frame(o, c)


# ---- indicators and signal families ---------------------------------------


def test_wilder_rsi_matches_a_hand_rolled_recursion():
    close = pd.Series([10, 11, 10.5, 11.5, 12, 11, 11.8, 12.4, 12.1, 13.0])
    w = 3
    d = close.diff().to_numpy()
    au = ad = None
    want = [np.nan] * len(close)
    for i in range(1, len(close)):
        up, dn = max(d[i], 0.0), max(-d[i], 0.0)
        au = up if au is None else au + (up - au) / w
        ad = dn if ad is None else ad + (dn - ad) / w
        if i >= w:  # min_periods counts the leading NaN diff
            want[i] = 100 - 100 / (1 + au / ad)
    np.testing.assert_allclose(L.wilder_rsi(close, w).to_numpy(), want, equal_nan=True)


def test_rsi_is_undefined_without_down_moves():
    """A zero average loss maps to NaN, so sig_rsi sits in cash on a pure uptrend."""
    close = pd.Series(np.arange(1.0, 30.0))
    assert L.wilder_rsi(close, 14).dropna().empty
    assert (L.sig_rsi(frame(close, close), 14, 50) == 0).all()


def test_donchian_bands_exclude_the_current_bar(walk):
    hi = L.donchian_high(walk, 20)
    lo = L.donchian_low(walk, 10)
    assert hi.iloc[20] == walk["high"].iloc[0:20].max()
    assert lo.iloc[10] == walk["low"].iloc[0:10].min()
    assert hi.iloc[:20].isna().all()


def test_donchian_signal_enters_on_breakout_and_holds_until_breakdown():
    c = [10, 10, 10, 12, 11, 11, 9, 9, 10]
    df = frame(c, c)
    pos = L.sig_donchian(df, 3, 2).tolist()
    assert pos == [0, 0, 0, 1, 1, 1, 0, 0, 0]


def test_sma_signal_is_zero_during_warmup(walk):
    pos = L.sig_sma(walk, 50)
    assert (pos.iloc[:49] == 0).all()
    sma = walk["close"].rolling(50).mean()
    np.testing.assert_array_equal(pos.iloc[49:], (walk["close"] > sma).iloc[49:].astype(float))


def test_rsi_signal_threshold(walk):
    pos = L.sig_rsi(walk, 14, 50)
    r = L.wilder_rsi(walk["close"], 14)
    assert set(pos.unique()) <= {0.0, 1.0}
    assert ((pos == 1) == (r > 50)).all()


def test_weekly_tsmom_uses_only_completed_weeks(walk):
    """Truncating mid-week must not change any position already taken."""
    full = L.sig_weekly_tsmom(walk, 2)
    for cut in (200, 203, 206):
        head = L.sig_weekly_tsmom(walk.iloc[:cut].copy(), 2)
        np.testing.assert_array_equal(head.to_numpy(), full.iloc[:cut].to_numpy())


def test_weekly_tsmom_switches_on_mondays(walk):
    pos = L.sig_weekly_tsmom(walk, 1)
    changes = walk["datetime"][pos.diff().fillna(0) != 0]
    assert len(changes) > 5
    assert (changes.dt.dayofweek == 0).all()


@pytest.mark.parametrize("family", sorted(L.FAMILIES))
def test_every_family_grid_runs_and_stays_long_or_cash(family, walk):
    spec = L.FAMILIES[family]
    assert spec["primary"] in spec["grid"]
    for p in spec["grid"]:
        pos = spec["fn"](walk, p)
        assert len(pos) == len(walk)
        assert set(np.unique(pos)) <= {0.0, 1.0}


# ---- simulator ---------------------------------------------------------------


def test_simulate_fills_at_the_next_open_and_charges_each_leg():
    o = [100, 101, 102, 104, 103, 106]
    c = [100, 101, 103, 105, 106, 107]
    df = frame(o, c)
    res = L.simulate(df, pd.Series([0, 1, 1, 0, 0, 0.0]))
    r = res["r"].to_numpy()
    assert r[1] == 0.0
    assert r[2] == pytest.approx(103 / 102 - 1 - LEG)
    assert r[3] == pytest.approx(105 / 103 - 1)
    assert r[4] == pytest.approx(103 / 105 - 1 - LEG)
    assert r[5] == 0.0
    assert res["n_fills"] == 2
    assert [f[1:] for f in res["fills"]] == [(0.0, 1.0), (1.0, 0.0)]


def test_trade_return_is_open_to_open_net_of_both_legs():
    o = [100, 101, 102, 104, 103, 106]
    c = [100, 101, 103, 105, 106, 107]
    res = L.simulate(frame(o, c), pd.Series([0, 1, 1, 0, 0, 0.0]))
    (t,) = res["trades"]
    assert t["ret_net"] == pytest.approx(103 / 102 - 1 - 2 * LEG)
    assert t["exit"] == pd.Timestamp("2024-01-05")


def test_funding_is_paid_only_on_days_held():
    o = [100, 100, 100, 100, 100, 100]
    df = frame(o, o)
    fund = pd.Series(0.001, index=df["datetime"])
    res = L.simulate(df, pd.Series([0, 1, 1, 0, 0, 0.0]), funding_daily=fund)
    np.testing.assert_allclose(res["r"].to_numpy(), [0, 0, -LEG - 0.001, -0.001, -LEG, 0])
    assert res["funding_drag_total"] == pytest.approx(0.002)


def test_trade_funding_matches_the_equity_curve():
    """A trade's funding is the funding the daily returns paid, no more."""
    o = [100, 100, 100, 100, 100, 100]
    df = frame(o, o)
    fund = pd.Series(0.001, index=df["datetime"])
    res = L.simulate(df, pd.Series([0, 1, 1, 0, 0, 0.0]), funding_daily=fund)
    (t,) = res["trades"]
    assert t["fund_paid"] == pytest.approx(res["funding_drag_total"])
    assert t["ret_net"] == pytest.approx(-2 * LEG - 0.002)


def test_open_trade_at_the_end_has_no_exit(walk):
    pos = pd.Series(0.0, index=walk.index)
    pos.iloc[300:] = 1.0
    (t,) = L.simulate(walk, pos)["trades"]
    assert t["exit"] is None
    assert t["entry"] == walk["datetime"].iloc[301]


def test_equity_compounds_the_daily_returns(walk):
    res = L.simulate(walk, L.sig_sma(walk, 50))
    np.testing.assert_allclose(res["equity"].to_numpy(), np.cumprod(1 + res["r"].to_numpy()))


# ---- metrics, baseline and null ------------------------------------------------


def test_metrics_report_the_closed_trade_set(walk):
    res = L.simulate(walk, L.sig_donchian(walk, 20, 10))
    m = L.metrics(res, walk["datetime"])
    assert m["n_trades"] == len(res["trades"])
    assert 0 < m["exposure"] < 1
    assert m["maxdd"] <= 0
    assert set(m["per_year"]) == {2024, 2025}
    assert np.prod([1 + v for v in m["per_year"].values()]) == pytest.approx(
        res["equity"].iloc[-1], rel=1e-3
    )


def test_metrics_with_no_trades(walk):
    res = L.simulate(walk, pd.Series(0.0, index=walk.index))
    m = L.metrics(res, walk["datetime"])
    assert m["n_trades"] == 0
    assert m["exposure"] == 0
    assert m["sharpe"] == 0.0


def test_buy_and_hold_pays_one_leg_each_end():
    c = [100, 110, 121]
    out = L.bh_baseline(frame([100, 100, 110], c), cost_rt_bps=16.0)
    total = (1 + 0 - LEG) * 1.1 * (1.1 - LEG)
    assert out["cagr"] == pytest.approx(round(total ** (365.25 / 2) - 1, 4))


def test_random_null_is_seeded_and_brackets_its_median(walk):
    a = L.random_null(walk, 20, n_draws=30)
    b = L.random_null(walk, 20, n_draws=30)
    assert a == b
    assert a["q05"] <= a["median_cagr"] <= a["q95"]
    assert L.random_null(walk, 20, n_draws=30, seed0=1) != a
