"""Supertrend BUY-flip signal: flip detection and each arm gate.

strategies/signals/st_flip.py ports the flip rule of st_overnight_bt.py and
the ADX and confirmation gates of st_clean_bt.py. These tests check each
gate on its own against the study scripts' own definitions.

Run from the repo root: `uv run pytest backtest/tests/test_signal_st_flip.py`
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine.signals import load_signal

BT = Path(__file__).resolve().parents[1]
STRATEGIES = BT / "strategies"


@pytest.fixture
def entries():
    return load_signal("signals/st_flip.py::entries", STRATEGIES)


@pytest.fixture
def st_flip(load_module):
    return load_module("signal_st_flip", STRATEGIES / "signals" / "st_flip.py")


@pytest.fixture
def bars(synth):
    days = [d.date() for d in pd.bdate_range("2024-05-06", "2024-06-14")]
    idx = synth.nse_minutes(days, session=("09:15", "15:15"), freq="15min")
    return synth.random_walk_ohlc(idx, start=1500.0, sigma=3e-3, seed=21)


@pytest.fixture
def direction(bars):
    from indicators import supertrend

    return supertrend(bars, 10, 3.0, "hl2")[1].to_numpy()


def buy_flips(d):
    flip = np.zeros(len(d), dtype=bool)
    flip[1:] = (d[1:] == -1) & (d[:-1] == 1)
    return flip


def test_raw_entries_are_exactly_the_buy_flips(entries, bars, direction):
    out = entries(bars, {})
    flips = buy_flips(direction)
    assert flips.sum() >= 10
    np.testing.assert_array_equal(out["esig"], flips.astype(int))


def test_sig_is_long_while_supertrend_is_up(entries, bars, direction):
    sig = entries(bars, {})["sig"]
    np.testing.assert_array_equal(sig, np.where(direction == -1, 1, -1))


def test_window_keeps_only_flips_inside_the_time_gate(entries, bars, direction):
    out = entries(bars, {"window": ["10:00", "14:30"]})
    t = bars["datetime"].dt.time
    inside = ((t >= pd.Timestamp("10:00").time()) & (t <= pd.Timestamp("14:30").time())).to_numpy()
    np.testing.assert_array_equal(out["esig"], (buy_flips(direction) & inside).astype(int))
    assert 0 < out["esig"].sum() < buy_flips(direction).sum()


def test_volume_gate_matches_st_overnight_bt(entries, bars, direction):
    """Arm C: flip-bar volume >= 1.5x the prior 20-bar mean."""
    out = entries(bars, {"vol_mult": 1.5})
    vol = bars["volume"].to_numpy(float)
    avg = bars["volume"].rolling(20).mean().shift(1).to_numpy()
    with np.errstate(invalid="ignore"):
        vol_ok = ~np.isnan(avg) & (vol >= 1.5 * avg)
    np.testing.assert_array_equal(out["esig"], (buy_flips(direction) & vol_ok).astype(int))


def test_adx_port_is_identical_to_st_clean_bt(st_flip, bars, load_module):
    st_clean = load_module("legacy_st_clean_bt", BT / "st_clean_bt.py")
    pd.testing.assert_series_equal(st_flip.adx_stclean(bars), st_clean.adx(bars))


def test_adx_gate_drops_flips_in_weak_trends(entries, st_flip, bars, direction):
    adx = st_flip.adx_stclean(bars).to_numpy()
    out = entries(bars, {"adx_thr": 25})
    np.testing.assert_array_equal(out["esig"], (buy_flips(direction) & (adx >= 25)).astype(int))


def test_warmup_masks_flip_bars_not_entry_bars(entries, bars, direction):
    flips = np.flatnonzero(buy_flips(direction))
    wb = int(flips[2]) + 1  # the first three flips fall inside warmup
    out = entries(bars, {"warmup_bars": wb})
    assert not out["esig"][:wb].any()
    assert out["esig"].sum() == len(flips) - 3


def test_confirm_bars_moves_entry_and_requires_persistence(entries, bars, direction):
    """st_clean_bt confirmN: enter N bars after the flip if the trend held."""
    cf = 2
    out = entries(bars, {"confirm_bars": cf})
    want = np.zeros(len(bars), dtype=int)
    for i in np.flatnonzero(buy_flips(direction)):
        if i + cf < len(bars) and (direction[i : i + cf + 1] == -1).all():
            want[i + cf] = 1
    np.testing.assert_array_equal(out["esig"], want)
    assert out["esig"].sum() > 0


def test_confirm_bars_drops_a_flip_that_reverses(st_flip, monkeypatch):
    """Flip at bar 2 reverses at bar 3 and is dropped; flip at bar 5 holds."""
    d = np.array([1, 1, -1, 1, 1, -1, -1, -1, 1, 1])
    idx = pd.date_range("2024-05-06 09:15", periods=len(d), freq="15min")
    df = pd.DataFrame({"datetime": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0})
    df["volume"] = 100.0
    monkeypatch.setattr(st_flip, "supertrend", lambda *a: (None, pd.Series(d)))
    assert np.flatnonzero(st_flip.entries(df, {})["esig"]).tolist() == [2, 5]
    assert np.flatnonzero(st_flip.entries(df, {"confirm_bars": 2})["esig"]).tolist() == [7]
    assert np.flatnonzero(st_flip.entries(df, {"confirm_bars": 4})["esig"]).tolist() == []


def test_flip_signals_ignore_later_bars(entries, bars):
    full = entries(bars, {"vol_mult": 1.5, "adx_thr": 20})["esig"]
    cut = 400
    head = entries(bars.iloc[:cut].copy(), {"vol_mult": 1.5, "adx_thr": 20})["esig"]
    np.testing.assert_array_equal(head, full[:cut])
