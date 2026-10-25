"""The engine's 4-condition signal must match backtest.py bar for bar.

strategies/signals/fourcond.py is a port of backtest.py components() and
build_signals(), the live scanner's signal family. The p1 parity configs
compare the two on the real archive. These tests hold the same promise on a
synthetic series, for every entry-filter knob, without the archive.

Run from the repo root: `uv run pytest backtest/tests/test_signal_fourcond.py`
"""

import itertools
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine.signals import load_signal

BT = Path(__file__).resolve().parents[1]
STRATEGIES = BT / "strategies"


@pytest.fixture
def legacy(load_module):
    return load_module("legacy_backtest", BT / "backtest.py")


@pytest.fixture
def entries():
    return load_signal("signals/fourcond.py::entries", STRATEGIES)


@pytest.fixture
def bars(synth):
    days = [d.date() for d in pd.bdate_range("2024-03-04", "2024-03-29")]
    idx = synth.nse_minutes(days, session=("09:15", "15:15"), freq="15min")
    df = synth.random_walk_ohlc(idx, start=800.0, sigma=4e-3, seed=11)
    # Volume bursts and droughts so both the buy (v > k*vref) and the sell
    # (v < vref/k) volume legs fire somewhere in the series.
    rng = np.random.default_rng(5)
    df["volume"] = df["volume"] * rng.choice([0.2, 1.0, 4.0], size=len(df))
    return df


def legacy_signals(legacy, df, cfg_kw, **filters):
    cfg = legacy.IndicatorConfig(**cfg_kw)
    return legacy.build_signals(legacy.components(df, cfg), **filters)


FILTERS = [
    dict(zip(("vol_mult", "hist_rising", "fresh_only", "fade", "direction"), combo))
    for combo in itertools.product(
        (1.0, 1.5), (False, True), (False, True), (False, True), ("both", "long", "short")
    )
]


@pytest.mark.parametrize("filters", FILTERS, ids=lambda f: "-".join(str(v) for v in f.values()))
def test_matches_backtest_py_for_every_filter(legacy, entries, bars, filters):
    want = legacy_signals(legacy, bars, {}, **filters)
    got = entries(bars, filters)
    np.testing.assert_array_equal(got["esig"], want["esig"].to_numpy())
    np.testing.assert_array_equal(got["sig"], want["signal"].to_numpy())


@pytest.mark.parametrize(
    "cfg_kw",
    [
        {"mac_length": 10},
        {"mac_mode": "mid"},
        {"vol_mode": "prev"},
        {"vol_length": 5, "mac_length": 30},
    ],
)
def test_matches_backtest_py_for_indicator_settings(legacy, entries, bars, cfg_kw):
    want = legacy_signals(legacy, bars, cfg_kw)
    got = entries(bars, cfg_kw)
    np.testing.assert_array_equal(got["sig"], want["signal"].to_numpy())


def test_series_produces_both_sides(entries, bars):
    """Guard the parity tests above against comparing two all-zero arrays."""
    sig = entries(bars, {})["sig"]
    assert (sig == 1).sum() > 5
    assert (sig == -1).sum() > 5


def test_fresh_only_enters_on_the_first_bar_of_a_run(entries, bars):
    raw = entries(bars, {})["sig"]
    fresh = entries(bars, {"fresh_only": True})["esig"]
    prev = np.r_[0, raw[:-1]]
    np.testing.assert_array_equal(fresh, np.where(raw != prev, raw, 0))
    assert np.abs(fresh).sum() < np.abs(raw).sum()


def test_fade_inverts_both_arrays(entries, bars):
    base = entries(bars, {})
    faded = entries(bars, {"fade": True})
    np.testing.assert_array_equal(faded["sig"], -base["sig"])
    np.testing.assert_array_equal(faded["esig"], -base["esig"])


def test_direction_masks_entries_but_not_the_flip_signal(entries, bars):
    base = entries(bars, {})
    longs = entries(bars, {"direction": "long"})
    shorts = entries(bars, {"direction": "short"})
    assert set(np.unique(longs["esig"])) <= {0, 1}
    assert set(np.unique(shorts["esig"])) <= {-1, 0}
    np.testing.assert_array_equal(longs["esig"] + shorts["esig"], base["esig"])
    np.testing.assert_array_equal(longs["sig"], base["sig"])


def test_no_signal_before_the_volume_baseline_exists(entries, bars):
    out = entries(bars, {"vol_length": 20})
    assert not out["sig"][:20].any()


def test_signal_on_a_bar_ignores_later_bars(entries, bars):
    """Closed-bar rule: truncating the future must not change past signals."""
    full = entries(bars, {"hist_rising": True})["sig"]
    cut = 300
    head = entries(bars.iloc[:cut].copy(), {"hist_rising": True})["sig"]
    np.testing.assert_array_equal(head, full[:cut])


def test_hand_built_breakout_buys(entries):
    """A quiet session then a high-volume rally above VWAP and the channel."""
    idx = pd.date_range("2024-03-04 09:15", periods=60, freq="5min")
    close = np.r_[np.full(40, 100.0), np.linspace(101, 120, 20)]
    df = pd.DataFrame(
        {
            "datetime": idx,
            "open": close,
            "high": close + 0.1,
            "low": close - 0.1,
            "close": close,
            "volume": np.r_[np.full(40, 1000.0), np.full(20, 5000.0)],
        }
    )
    out = entries(df, {"vol_mult": 1.5})
    assert out["esig"][40] == 1
    assert (out["esig"][:40] == 0).all()
    assert (out["sig"] >= 0).all()
