"""SMC structure detection (smc_core.py), the LuxAlgo port behind I2, I4-I6 and I18.

Run from the repo root: `uv run pytest backtest/tests/test_smc_core.py`
"""

import numpy as np
import pytest
import smc_core as sc


@pytest.fixture
def walk():
    rng = np.random.default_rng(7)
    n = 3000
    c = 100 + rng.normal(0, 1, n).cumsum()
    o = np.r_[100.0, c[:-1]]
    h = np.maximum(o, c) + np.abs(rng.normal(0, 0.5, n))
    l = np.minimum(o, c) - np.abs(rng.normal(0, 0.5, n))
    return o, h, l, c


def test_self_check(capsys):
    sc._self_check()
    assert "self-check OK" in capsys.readouterr().out


def test_atr_is_wilder_seeded_with_a_simple_mean():
    rng = np.random.default_rng(1)
    c = 50 + rng.normal(0, 1, 40).cumsum()
    h, l = c + 1, c - 1
    a = sc.atr(h, l, c, 10)
    prev = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - prev), abs(l - prev)))
    assert np.isnan(a[:9]).all()
    assert a[9] == pytest.approx(tr[:10].mean())
    assert a[10] == pytest.approx((a[9] * 9 + tr[10]) / 10)
    assert np.isnan(sc.atr(h[:5], l[:5], c[:5], 10)).all()


@pytest.mark.parametrize("size", [5, 25])
def test_events_never_change_when_the_future_is_cut(walk, size):
    o, h, l, c = walk
    full, bias = sc.detect_structure(o, h, l, c, size)
    cut = 1700
    head, hbias = sc.detect_structure(o[:cut], h[:cut], l[:cut], c[:cut], size)
    assert head == [e for e in full if e["i"] < cut]
    np.testing.assert_array_equal(hbias, bias[:cut])


def test_bias_follows_the_last_break(walk):
    o, h, l, c = walk
    events, bias = sc.detect_structure(o, h, l, c, 10)
    assert (bias[: events[0]["i"]] == 0).all()
    for e, nxt in zip(events, events[1:] + [None]):
        stop = nxt["i"] if nxt else len(c)
        if nxt and nxt["i"] == e["i"]:
            continue  # two breaks on one bar: the later one wins
        assert (bias[e["i"] : stop] == e["dir"]).all()


def test_hand_built_bos_then_choch():
    # Rise to a pivot high at bar 3, dip to a pivot low at bar 6, break the high
    # (bullish BOS), then collapse through the new low (bearish CHoCH).
    c = np.array([10, 11, 12, 13, 12, 11, 10, 11, 12, 14, 15, 13, 11, 9, 8.0])
    o = np.r_[c[0], c[:-1]]
    h, l = np.maximum(o, c), np.minimum(o, c)
    events, bias = sc.detect_structure(o, h, l, c, 2)
    tags = [(e["i"], e["dir"], e["tag"], e["level"]) for e in events]
    assert tags[0][1:] == (sc.BULLISH, "BOS", 13.0)
    assert tags[0][0] == 9  # first close above 13
    assert tags[-1][1:3] == (sc.BEARISH, "CHoCH")
    assert bias[-1] == sc.BEARISH


def test_order_block_picks_the_extreme_bar_and_inverts_wide_bars():
    h = np.array([10.0, 11.0, 10.5, 12.0])
    l = np.array([9.0, 8.0, 9.5, 11.0])
    a = np.full(4, 5.0)  # no bar is 2x ATR wide
    top, bot, k = sc.order_block(None, h, l, None, a, 0, 3, sc.BULLISH)
    assert (top, bot, k) == (11.0, 8.0, 1)
    a = np.full(4, 1.0)  # bar 1 (range 3) is high-volatility: its high and low swap
    top, bot, k = sc.order_block(None, h, l, None, a, 0, 3, sc.BULLISH)
    assert (top, bot, k) == (10.0, 9.0, 0)
    top, bot, k = sc.order_block(None, h, l, None, np.full(4, 5.0), 0, 3, sc.BEARISH)
    assert (top, bot, k) == (11.0, 8.0, 1)


def test_order_block_with_an_empty_window_uses_the_pivot_bar():
    h = np.array([10.0, 11.0])
    l = np.array([9.0, 8.0])
    assert sc.order_block(None, h, l, None, np.full(2, 5.0), 1, 1, sc.BULLISH)[2] == 1


def test_fvg_events_need_a_gap_and_a_strong_middle_bar():
    o = np.array([100, 100, 100, 101, 104, 104.5])
    c = np.array([100, 100, 101, 104, 104.5, 105])
    h = np.array([100.2, 100.2, 101.1, 104.2, 104.8, 105.2])
    l = np.array([99.8, 99.8, 99.9, 100.9, 104.1, 104.4])
    out = sc.fvg_events(o, h, l, c)
    # bar 4: low 104.1 > high[2] 101.1 and bar 3 closed above it on a big body
    assert (4, sc.BULLISH, 104.1, 101.1) in out
    for _, _, top, bottom in out:
        assert top > bottom


def test_equal_highs_within_a_tenth_of_atr():
    h = np.array([1, 2, 5, 2, 1, 2, 5.05, 2, 1, 1, 1.0])
    l = h - 0.5
    a = np.full(len(h), 1.0)
    out = sc.equal_pivots(h, l, a, length=2, thr=0.1)
    eqh = [x for x in out if x[1] == "EQH"]
    assert eqh == [(8, "EQH", 5.05)]
    tight = sc.equal_pivots(h, l, a, length=2, thr=0.01)
    assert not [x for x in tight if x[1] == "EQH"]  # 0.05 apart > 0.01 * ATR
