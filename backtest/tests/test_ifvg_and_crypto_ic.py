"""Inversion detection (ifvg_core.find_inversions) and the crypto IC exit walk
(crypto_ic_sim.walk_exit, stats, _cost_trade).

Run from the repo root: `uv run pytest backtest/tests/test_ifvg_and_crypto_ic.py`
"""

import crypto_ic_sim as ics
import ict_core
import ifvg_core
import numpy as np
import pandas as pd
import pytest


class Bars:
    def __init__(self, o, h, l, c, atr):
        self.o, self.h, self.l, self.c = (np.asarray(x, float) for x in (o, h, l, c))
        self.atr = np.asarray(atr, float)

    def __len__(self):
        return len(self.c)


def test_a_failed_bullish_gap_triggers_a_short():
    # Bullish gap at bar 2 (low 103 > high[0] 101): zone [101, 103], far edge 101.
    # Bar 5's whole body closes below 101 - 0.1*ATR, so the gap has inverted.
    o = [100, 101, 103.5, 103, 102, 100.5, 100]
    c = [100.5, 102.5, 104, 102.5, 101.5, 100.0, 99.5]
    h = [101, 103, 104.5, 103.5, 102.5, 101, 100.5]
    l = [99.5, 100.5, 103, 102, 101, 99.5, 99]
    b = Bars(o, h, l, c, np.full(7, 1.0))
    gi, tdir, trig, far, near, gatr = ifvg_core.find_inversions(b, 0.0, 10, 0.1)
    k = list(gi).index(2)
    assert tdir[k] == -1
    assert trig[k] == 5
    assert (far[k], near[k]) == (101.0, 103.0)
    assert gatr[k] == pytest.approx(2.0)


def test_inversion_must_happen_within_max_age():
    o = [100, 101, 103.5, 103, 103, 103, 100.5]
    c = [100.5, 102.5, 104, 103.2, 103.1, 103.0, 100.0]
    h = [101, 103, 104.5, 103.5, 103.5, 103.5, 101]
    l = [99.5, 100.5, 103, 102.8, 102.8, 102.8, 99.5]
    b = Bars(o, h, l, c, np.full(7, 1.0))
    gi, *_ = ifvg_core.find_inversions(b, 0.0, 3, 0.1)
    assert 2 not in gi  # the break comes 4 bars after the gap
    gi, _, trig, *_ = ifvg_core.find_inversions(b, 0.0, 4, 0.1)
    assert 2 in gi


def test_inversions_agree_with_the_gap_finder_on_a_walk():
    rng = np.random.default_rng(5)
    n = 2000
    c = 100 + rng.normal(0, 1, n).cumsum()
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) + np.abs(rng.normal(0, 0.5, n))
    l = np.minimum(o, c) - np.abs(rng.normal(0, 0.5, n))
    a = ict_core.atr(h, l, c, 14)
    b = Bars(o, h, l, c, a)
    gi, tdir, trig, far, near, gatr = ifvg_core.find_inversions(b, 0.1, 20, 0.25)
    idx, dirn, *_ = ict_core.find_fvgs(h, l, a, 0.1)
    assert set(gi) <= set(idx)
    assert len(gi) > 20
    assert ((trig > gi) & (trig - gi <= 20)).all()
    lo, hi = np.minimum(o, c), np.maximum(o, c)
    shorts = tdir == -1
    assert (hi[trig[shorts]] < far[shorts] - 0.25 * a[trig[shorts]]).all()
    assert (lo[trig[~shorts]] > far[~shorts] + 0.25 * a[trig[~shorts]]).all()


def test_no_gaps_gives_empty_arrays():
    b = Bars([1, 1, 1], [1, 1, 1], [1, 1, 1], [1, 1, 1], [1, 1, 1])
    out = ifvg_core.find_inversions(b, 0.0, 5, 0.1)
    assert all(len(x) == 0 for x in out)


# ---- crypto IC exit walk ----------------------------------------------------------


def path(*bars):
    a = np.array(bars, float)
    return a[:, 0], a[:, 1], a[:, 2], a[:, 3]


def test_walk_stop_first_on_an_ambiguous_bar():
    o, h, l, c = path((100, 103, 97, 100))
    assert ics.walk_exit(o, h, l, c, 0, 0, 1, 100, 98, 102, 2, False) == (0, 98, "sl")


def test_walk_target_and_time_exit():
    o, h, l, c = path((100, 101, 99.5, 100.5), (100.5, 102.5, 100, 102), (102, 102, 101, 101.5))
    assert ics.walk_exit(o, h, l, c, 0, 2, 1, 100, 98, 102, 2, False) == (1, 102, "tp")
    assert ics.walk_exit(o, h, l, c, 0, 2, 1, 100, 98, 110, 2, False) == (2, 101.5, "time")


def test_breakeven_moves_from_the_next_bar_only():
    # Bar 0 touches +1R (102) and dips to 99.8 on the same bar: the stop is
    # still 98 there. Bar 1 falls back to 99.9: the breakeven stop at 100 fills.
    o, h, l, c = path((100, 102.2, 99.8, 101), (101, 101, 99.9, 100))
    assert ics.walk_exit(o, h, l, c, 0, 1, 1, 100, 98, 104, 2, True) == (1, 100, "be")
    assert ics.walk_exit(o, h, l, c, 0, 1, 1, 100, 98, 104, 2, False) == (1, 100, "time")


def test_short_walk_mirrors():
    o, h, l, c = path((100, 100.5, 97.5, 98))
    assert ics.walk_exit(o, h, l, c, 0, 0, -1, 100, 102, 98, 2, False) == (0, 98, "tp")


def test_cost_trade_and_stats():
    ts1 = pd.date_range("2024-01-01", periods=3, freq="1min").to_numpy()
    t = ics._cost_trade("BTC", 1, 100.0, 100.0 * 1.0002, 101.0, "tp", 2, ts1, 0.01, 4.0, 0.0002)
    qty = ics.NOTIONAL / (100 * 1.0002)
    exit_px = 101 * 0.9998
    assert t["exit"] == pytest.approx(exit_px)
    assert t["costs"] == pytest.approx((100 * 1.0002 + exit_px) * qty * 4e-4)
    assert t["exit_time"] == "2024-01-01 00:02:00"
    trades = [
        dict(t, entry_time="2024-03-01"),
        dict(t, entry_time="2025-02-01", net=-t["net"], net_bps=-t["net_bps"]),
    ]
    st = ics.stats(trades)
    assert st["n"] == 2 and st["wr"] == 50.0 and st["pf"] == 1.0
    is_t, oos_t = ics.split(trades)
    assert len(is_t) == len(oos_t) == 1
    assert ics.stats([]) == {"n": 0}
