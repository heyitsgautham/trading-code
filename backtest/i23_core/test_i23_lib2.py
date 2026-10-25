"""I23-a/-b two-sided harness: mirrored signals, funding-z, simulate2 and its nulls.

Run from the repo root: `uv run pytest backtest/i23_core/test_i23_lib2.py`
"""

import i23_lib2 as L2
import numpy as np
import pandas as pd
import pytest

LEG = 8e-4


def frame(opens, closes, start="2024-01-01"):
    dt = pd.date_range(start, periods=len(closes), freq="D")
    o, c = np.asarray(opens, float), np.asarray(closes, float)
    return pd.DataFrame(
        {"datetime": dt, "open": o, "high": np.maximum(o, c), "low": np.minimum(o, c), "close": c}
    )


@pytest.fixture
def walk():
    rng = np.random.default_rng(8)
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, 500)))
    o = np.r_[100.0, c[:-1]] * (1 + rng.normal(0, 0.002, 500))
    return frame(o, c)


def settlements(days, rates):
    """Three funding settlements a day (00, 08, 16 UTC)."""
    ts = pd.date_range(days[0], periods=3 * len(days), freq="8h")
    return pd.DataFrame({"datetime": ts, "rate": np.asarray(rates, float)})


# ---- signals -------------------------------------------------------------------


def test_donchian2_goes_short_on_breakdown_and_flat_on_recovery():
    c = [10, 10, 10, 8, 9, 9, 11, 11, 12]
    pos = L2.sig_donchian2(frame(c, c), 3, 2).tolist()
    # 8 < min(10, 10): short; 9 is not above the prior 3-bar high 10, so the
    # short holds; 11 > 9.0 high: flat then long in the same bar.
    assert pos == [0, 0, 0, -1, -1, -1, 1, 1, 1]


def test_sma2_is_signed_and_zero_on_the_line(walk):
    pos = L2.sig_sma2(walk, 50)
    sma = walk["close"].rolling(50).mean()
    assert (pos.iloc[:49] == 0).all()
    np.testing.assert_array_equal(pos.iloc[49:], np.sign(walk["close"] - sma).iloc[49:])


def test_rsi2_holds_its_side_between_thresholds(walk):
    from i23_lib import wilder_rsi

    pos = L2.sig_rsi2(walk, 14, 60)
    r = wilder_rsi(walk["close"], 14)
    assert (pos[r > 60] == 1).all()
    assert (pos[r < 40] == -1).all()
    mid = (r >= 40) & (r <= 60)
    prev = pos.shift(1)
    assert (pos[mid].iloc[1:] == prev[mid].iloc[1:]).all()


def test_weekly_signed_is_causal(walk):
    full = L2._weekly_signed(walk, 4)
    for cut in (300, 304):
        head = L2._weekly_signed(walk.iloc[:cut].copy(), 4)
        np.testing.assert_array_equal(head.to_numpy(), full.iloc[:cut].to_numpy())
    assert {-1.0, 1.0} <= set(full.unique())


@pytest.mark.parametrize("family", sorted(L2.AFAMILIES))
def test_a_families_are_three_state(family, walk):
    spec = L2.AFAMILIES[family]
    assert spec["primary"] in spec["grid"]
    for p in spec["grid"]:
        assert set(np.unique(spec["fn"](walk, p))) <= {-1.0, 0.0, 1.0}


# ---- funding-z contrarian ----------------------------------------------------------


@pytest.fixture
def funding_case():
    """300 days of quiet funding, then a negative run that drives z below -2."""
    days = pd.date_range("2024-01-01", periods=300, freq="D")
    rng = np.random.default_rng(1)
    rates = 1e-4 + rng.normal(0, 2e-5, 3 * len(days))
    rates[3 * 200 : 3 * 215] = -3e-4
    c = np.full(len(days), 100.0)
    return frame(c, c), settlements(days, rates)


def test_fundz_goes_long_when_funding_is_extremely_negative(funding_case):
    df, fund = funding_case
    pos = L2.sig_fundz(df, fund, 21, 2.0, 30)
    assert (pos.iloc[:200] == 0).all()
    assert (pos.iloc[200:230] == 1).any()
    assert (pos >= 0).all()


def test_fundz_records_time_cap_dates_while_z_is_still_extreme(funding_case):
    df, fund = funding_case
    pos = L2.sig_fundz(df, fund, 21, 2.0, 5)
    dates = pos.attrs["time_exit_dates"]
    assert dates
    assert all(pd.Timestamp("2024-07-19") < d <= pd.Timestamp("2024-08-20") for d in dates)
    assert L2.sig_fundz(df, fund, 21, 2.0, 300).attrs["time_exit_dates"] == []


def test_fundz_never_reads_a_later_settlement(funding_case):
    """Truncating the funding history must leave earlier positions unchanged."""
    df, fund = funding_case
    full = L2.sig_fundz(df, fund, 21, 2.0, 30)
    for cut_day in (100, 190, 205):
        head = L2.sig_fundz(df, fund.iloc[: 3 * cut_day], 21, 2.0, 30)
        np.testing.assert_array_equal(head.iloc[:cut_day], full.iloc[:cut_day])


def test_fundz_does_not_fill_a_gap_from_the_future(funding_case):
    """A day with no settlements keeps the last known z, not the next one."""
    df, fund = funding_case
    gap = 203  # z first crosses -2 on day 203; day 204 is further out still
    day = fund["datetime"].dt.normalize()
    gapped = fund[day != df["datetime"].iloc[gap]]
    full = L2.sig_fundz(df, gapped, 21, 2.0, 30)
    head = L2.sig_fundz(df, gapped[day[gapped.index] <= df["datetime"].iloc[gap]], 21, 2.0, 30)
    assert full.iloc[gap] == head.iloc[gap]


def test_fundz_warmup_is_flat_even_when_the_first_z_is_extreme():
    """Before 180 settlements there is no z; it must not be borrowed from later."""
    days = pd.date_range("2024-01-01", periods=120, freq="D")
    rates = np.r_[np.full(3 * 56, 1e-4), np.full(3 * 64, -5e-4)]
    rates = rates + np.random.default_rng(2).normal(0, 1e-6, len(rates))
    c = np.full(len(days), 100.0)
    pos = L2.sig_fundz(frame(c, c), settlements(days, rates), 21, 2.0, 30)
    assert (pos.iloc[:59] == 0).all()
    assert (pos.iloc[60:70] == 1).all()


# ---- simulate2 ----------------------------------------------------------------------


def test_simulate2_short_profits_from_a_fall_and_pays_negative_funding():
    o = [100, 100, 100, 90, 80, 80]
    c = [100, 100, 95, 85, 80, 80]
    df = frame(o, c)
    fund = pd.Series(-0.001, index=df["datetime"])  # shorts pay when funding < 0
    res = L2.simulate2(df, pd.Series([0, -1, -1, 0, 0, 0.0]), funding_daily=fund)
    r = res["r"].to_numpy()
    assert r[2] == pytest.approx(-(95 / 100 - 1) - LEG - 0.001)
    assert r[3] == pytest.approx(-(85 / 95 - 1) - 0.001)
    assert r[4] == pytest.approx(-(80 / 85 - 1) - LEG)
    (t,) = res["trades"]
    assert t["side"] == -1
    assert t["ret_net"] == pytest.approx(1 - 80 / 100 - 2 * LEG - 0.002)
    assert t["days"] == 2


def test_simulate2_reversal_is_two_trades_and_two_legs():
    o = [100, 100, 110, 120, 110, 100]
    c = [100, 105, 115, 115, 105, 100]
    res = L2.simulate2(frame(o, c), pd.Series([1, 1, -1, -1, -1, -1.0]))
    assert [f[1:] for f in res["fills"]] == [(0.0, 1.0), (1.0, -1.0)]
    assert res["r"].iloc[3] == pytest.approx((120 / 115 - 1) - (115 / 120 - 1) - 2 * LEG)
    long_t, short_t = res["trades"]
    assert long_t["ret_net"] == pytest.approx(120 / 100 - 1 - 2 * LEG)
    assert long_t["days"] == 2
    assert short_t["exit"] is None
    assert short_t["ret_net"] == pytest.approx(round(1 - 100 / 120 - 2 * LEG, 6))


def test_simulate2_flags_trades_that_end_on_a_time_exit_date():
    o = c = [100, 101, 102, 103, 104, 105, 106]
    pos = pd.Series([0, 1, 1, 0, -1, 0, 0.0])
    df = frame(o, c)
    pos.attrs["time_exit_dates"] = [df["datetime"].iloc[4]]
    res = L2.simulate2(df, pos)
    assert [t["time_exit"] for t in res["trades"]] == [True, False]
    assert L2.metrics2(res)["time_exit_pct"] == 0.5


def test_metrics2_splits_long_and_short(walk):
    res = L2.simulate2(walk, L2.sig_donchian2(walk, 20, 10))
    m = L2.metrics2(res)
    assert m["n_long"] + m["n_short"] == m["n_trades"]
    assert m["n_long"] > 0 and m["n_short"] > 0
    closed = [t for t in res["trades"] if t["exit"] is not None]
    assert m["net_long"] + m["net_short"] == pytest.approx(
        sum(t["ret_net"] for t in closed), abs=1e-3
    )


def test_random_null2_is_seeded(walk):
    a = L2.random_null2(walk, 30, n_draws=25)
    assert a == L2.random_null2(walk, 30, n_draws=25)
    assert a["q05"] <= a["median_cagr"] <= a["q95"]
