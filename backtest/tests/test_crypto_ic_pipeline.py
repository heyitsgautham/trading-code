"""Crypto inside-candle breakout (crypto_ic_prep.py + crypto_ic_sim.py) end to end.

A synthetic month of BTCUSDT 1m bars goes through prep() and every ablation
arm in ARMS, and each trade must respect the study's fill rules.

Run from the repo root: `uv run pytest backtest/tests/test_crypto_ic_pipeline.py`
"""

import crypto_ic_prep as prep_mod
import crypto_ic_sim as sim
import numpy as np
import pandas as pd
import pytest


def test_htf_values_only_become_visible_once_their_bar_closes():
    ts30 = pd.Series(pd.date_range("2024-01-01 00:00", periods=3, freq="30min"))
    ts5 = pd.Series(pd.date_range("2024-01-01 00:00", periods=18, freq="5min"))
    got = prep_mod.map_htf_asof(ts30, 30, {"v": np.array([1.0, 2.0, 3.0])}, ts5)["v"]
    assert np.isnan(got[:6]).all()  # the 00:00 bar closes at 00:30
    assert (got[6:12] == 1.0).all() and (got[12:18] == 2.0).all()


def test_mc_size_filter_compares_with_the_20_bars_before_the_mother():
    n = 26
    step = np.arange(n) * 0.01  # a rising channel, so no plain bar is an inside bar
    h, l = 101.0 + step, 99.0 + step
    h[9], l[9] = 101.2, 100.2  # narrow mother (range 1.0, under the 2.0 average)
    h[10], l[10] = 101.0, 100.4  # inside it
    h[22], l[22] = 103.0, 97.0  # wide mother (range 6.0)
    h[23], l[23] = 102.0, 98.0  # inside it
    h[24] = 104.0  # breaks out, not inside
    h[25] = 105.0
    df30 = pd.DataFrame(
        {"datetime": pd.date_range("2024-01-01", periods=n, freq="30min"), "high": h, "low": l}
    )
    off = prep_mod.build_ic_events(df30, False)
    on = prep_mod.build_ic_events(df30, True)
    assert [e["ic_idx"] for e in off] == [10, 23]
    assert [e["ic_idx"] for e in on] == [23]
    assert (on[0]["mc_high"], on[0]["mc_low"]) == (103.0, 97.0)
    assert on[0]["ic_close_time"] == df30["datetime"].iloc[23] + pd.Timedelta(30, unit="min")


@pytest.fixture(scope="module")
def P(tmp_path_factory):
    root = tmp_path_factory.mktemp("crypto1m")
    rng = np.random.default_rng(21)
    n = 60 * 24 * 30
    ts = pd.date_range("2024-03-01", periods=n, freq="1min")
    c = 60000 * np.exp(np.cumsum(rng.normal(0, 6e-4, n)))
    o = np.r_[c[0], c[:-1]]
    w = np.abs(rng.normal(0, 3e-4, n)) * c
    df = pd.DataFrame(
        {
            "datetime": ts,
            "open": o,
            "high": np.maximum(o, c) + w,
            "low": np.minimum(o, c) - w,
            "close": c,
            "volume": rng.integers(1, 50, n).astype(float),
        }
    )
    df.to_csv(root / "BTCUSDT.csv.gz", index=False)
    mp = pytest.MonkeyPatch()
    mp.setattr(prep_mod, "DATA_DIR", root)
    try:
        yield prep_mod.prep("BTCUSDT")
    finally:
        mp.undo()


def test_prep_shapes(P):
    assert P["n1"] == 60 * 24 * 30 and P["n5"] == P["n1"] // 5
    assert len(P["events_off"]) >= len(P["events_on"]) > 10
    assert np.isfinite(P["st5"][20:]).all()


@pytest.mark.parametrize("arm", sorted(prep_mod.ARMS))
def test_every_arm_obeys_the_fill_rules(P, arm):
    spec = prep_mod.ARMS[arm]
    trades = sim.simulate(P, spec, fee_bp=4.0, slip_bp=2.0)
    prev_exit = None
    for t in trades:
        entry, exit_ = pd.Timestamp(t["entry_time"]), pd.Timestamp(t["exit_time"])
        assert exit_ >= entry
        assert (exit_ - entry) <= pd.Timedelta(spec["max_hold_min"], unit="min")
        assert prev_exit is None or entry > prev_exit  # one position at a time
        prev_exit = exit_
        assert t["reason"] in {"sl", "tp", "time", "be"}
        assert t["risk_pct"] > 0
        assert t["net"] == pytest.approx(t["gross"] - t["costs"])
        if spec["direction"] == "long":
            assert t["dir"] == 1
        if spec["direction"] == "short":
            assert t["dir"] == -1
        if t["reason"] == "be":
            assert spec["be_at_1r"]
    if arm == "baseline":
        assert len(trades) > 5


def test_flip_null_mirrors_every_real_trade(P):
    spec = prep_mod.ARMS["baseline"]
    real = sim.simulate(P, spec, 4.0, 2.0)
    flip = sim.simulate_null(P, spec, 4.0, 2.0, "flip", np.random.default_rng(0))
    assert [t["entry_time"] for t in flip] == [t["entry_time"] for t in real]
    assert [t["dir"] for t in flip] == [-t["dir"] for t in real]
    rnd = sim.simulate_null(P, spec, 4.0, 2.0, "random", np.random.default_rng(0))
    assert len(rnd) <= len(real)
