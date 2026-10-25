"""ICT primitives (ict_core.py): swings, gaps, wicks, CISD, the HTF map, bias and taps.

The module promises that every value at bar i uses only bars <= i, with
swings known k bars late. These tests check each primitive on hand-built
bars and check that promise by truncating a random walk.

Run from the repo root: `uv run pytest backtest/tests/test_ict_core.py`
"""

import ict_core as ic
import numpy as np
import pandas as pd
import pytest


@pytest.fixture
def walk():
    rng = np.random.default_rng(12)
    n = 1500
    c = 100 + rng.normal(0, 1, n).cumsum()
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) + np.abs(rng.normal(0, 0.6, n))
    l = np.minimum(o, c) - np.abs(rng.normal(0, 0.6, n))
    return o, h, l, c, ic.atr(h, l, c, 14)


def test_atr_is_the_rolling_mean_of_true_range():
    h = np.array([10.0, 12.0, 11.0, 13.0])
    l = np.array([9.0, 10.0, 9.5, 11.0])
    c = np.array([9.5, 11.5, 10.0, 12.5])
    tr = np.array([1.0, 2.5, 2.0, 3.0])  # second bar: h - prev close = 2.5
    np.testing.assert_allclose(ic.atr(h, l, c, 2), [1.0, 1.75, 2.25, 2.5])
    np.testing.assert_allclose(ic.atr(h, l, c, 1), tr)


def test_swings_mark_centre_window_extremes():
    h = np.array([1, 2, 5, 2, 1, 3, 1, 4, 1.0])
    l = h - 0.5
    sh_idx, sh_px, sl_idx, sl_px = ic.swings(h, l, 1)
    assert sh_idx.tolist() == [2, 5, 7]
    assert sh_px.tolist() == [5, 3, 4]
    assert sl_idx.tolist() == [4, 6]


def test_swings_count_every_bar_tied_with_the_extreme():
    h = np.array([1, 2, 3, 3, 2, 1.0])
    sh_idx, *_ = ic.swings(h, h - 1, 1)
    assert sh_idx.tolist() == [2, 3]


def test_swings_on_a_short_series_are_empty():
    sh, _, sl, _ = ic.swings(np.ones(4), np.ones(4), 3)
    assert len(sh) == len(sl) == 0


def test_find_fvgs_both_directions_and_atr_filter():
    h = np.array([10, 11, 13, 14, 12, 9, 8.0])
    l = np.array([9, 10, 11.5, 12.5, 10, 7, 6.0])
    a = np.full(7, 1.0)
    idx, dirn, bot, top = ic.find_fvgs(h, l, a)
    # bull at 2: low 11.5 > high[0] 10; bull at 3: 12.5 > 11; bear at 5: 9 < 12.5;
    # bear at 6: 8 < 10
    assert idx.tolist() == [2, 3, 5, 6]
    assert dirn.tolist() == [1, 1, -1, -1]
    assert bot.tolist() == [10, 11, 9, 8]
    assert top.tolist() == [11.5, 12.5, 12.5, 10]
    idx, *_ = ic.find_fvgs(h, l, a, min_atr_mult=2.0)
    assert idx.tolist() == [5, 6]


def test_rejection_wicks():
    o = np.array([10.0, 10.0, 10.0])
    c = np.array([10.5, 9.0, 10.2])
    h = np.array([10.6, 12.0, 10.3])
    l = np.array([8.0, 8.9, 9.9])
    bi, bb, bt, si, sb, st = ic.rejection_wicks(o, h, l, c, 0.5)
    assert bi.tolist() == [0]  # 2.0 of 2.6 range below the body
    assert (bb[0], bt[0]) == (8.0, 10.0)
    assert si.tolist() == [1]  # 2.0 of 3.1 range above the body
    assert (sb[0], st[0]) == (10.0, 12.0)


def test_cisd_needs_a_run_and_a_close_through_its_first_open():
    o = np.array([10.0, 9.8, 9.5, 9.2, 9.0, 10.2])
    c = np.array([9.8, 9.5, 9.2, 9.0, 10.2, 10.5])
    bi, bl, si, sl = ic.cisd_levels(o, c, min_run=2)
    # Down run 0..3 starts at open 10.0 and bar 4 closes 10.2 above it.
    assert bi.tolist() == [4]
    assert bl.tolist() == [10.0]
    assert len(si) == 0  # the up run 4..5 has no bar after it
    # The same close one bar late misses: the run must end on the bar before.
    c2 = np.array([9.8, 9.5, 9.2, 9.0, 9.4, 10.1])
    o2 = np.array([10.0, 9.8, 9.5, 9.2, 9.0, 9.4])
    assert ic.cisd_levels(o2, c2, min_run=2)[0].tolist() == []


def test_closed_tf_index_only_maps_completed_htf_bars():
    ltf = pd.date_range("2024-01-01 09:15", periods=8, freq="15min").to_numpy()
    htf = pd.date_range("2024-01-01 09:15", periods=2, freq="60min").to_numpy()
    got = ic.closed_tf_index(ltf, 15, htf, 60)
    # the 09:15 hour closes at 10:15, which is the close of the 10:00 LTF bar
    assert got.tolist() == [-1, -1, -1, 0, 0, 0, 0, 1]


def test_htf_bias_is_the_clean_join_of_its_components(walk):
    o, h, l, c, a = walk
    fu, du, pu, fd, dd, pd_ = ic.htf_components(o, h, l, c, a)
    bias, dol, dol_dn = ic.htf_bias(o, h, l, c, a)
    long_ok, short_ok = fu & du, fd & dd
    np.testing.assert_array_equal(bias == 1, long_ok & ~short_ok)
    np.testing.assert_array_equal(bias == -1, short_ok & ~long_ok)
    np.testing.assert_array_equal(dol, pu)
    np.testing.assert_array_equal(dol_dn, pd_)
    assert (bias == 1).any() and (bias == -1).any()


def test_dol_target_is_always_above_price_and_unswept(walk):
    o, h, l, c, a = walk
    _, dol, dol_dn = ic.htf_bias(o, h, l, c, a)
    up = ~np.isnan(dol)
    assert (dol[up] > h[up]).all()
    dn = ~np.isnan(dol_dn)
    assert (dol_dn[dn] < l[dn]).all()


@pytest.mark.parametrize("cut", [400, 777, 1200])
def test_bias_taps_and_triggers_never_read_later_bars(walk, cut):
    o, h, l, c, a = walk
    full = (
        ic.htf_bias(o, h, l, c, a)[0],
        ic.mtf_taps(o, h, l, c, a)[0],
        ic.mtf_taps(o, h, l, c, a)[1],
        ic.ifvg_triggers(o, h, l, c, a)[0],
        ic.ifvg_triggers(o, h, l, c, a)[1],
    )
    s = slice(0, cut)
    head = (
        ic.htf_bias(o[s], h[s], l[s], c[s], a[s])[0],
        ic.mtf_taps(o[s], h[s], l[s], c[s], a[s])[0],
        ic.mtf_taps(o[s], h[s], l[s], c[s], a[s])[1],
        ic.ifvg_triggers(o[s], h[s], l[s], c[s], a[s])[0],
        ic.ifvg_triggers(o[s], h[s], l[s], c[s], a[s])[1],
    )
    for f, hd in zip(full, head):
        np.testing.assert_array_equal(hd, f[:cut])


def test_a_tapped_poi_fires_once(walk):
    o, h, l, c, a = walk
    tl, ts, zbl, ztl, zbs, zts = ic.mtf_taps(o, h, l, c, a)
    assert tl.any() and ts.any()
    assert (l[tl] <= ztl[tl]).all()  # price traded into the demand zone
    assert (h[ts] >= zbs[ts]).all()
    assert np.isnan(zbl[~tl]).all()


def test_ifvg_trigger_closes_through_the_inverted_gap(walk):
    o, h, l, c, a = walk
    tl, ts, sil, zbl, ztl, sis, zbs, zts = ic.ifvg_triggers(o, h, l, c, a)
    assert tl.any() and ts.any()
    assert (c[tl] > ztl[tl]).all()
    assert (sil[tl] < np.flatnonzero(tl)).all()
    assert (np.flatnonzero(tl) - sil[tl] <= 30).all()
    assert (c[ts] < zbs[ts]).all()
    body = ic.ifvg_triggers(o, h, l, c, a, full_body=True)[0]
    assert body.sum() <= tl.sum()


def test_demo_self_check(capsys):
    ic._demo()
