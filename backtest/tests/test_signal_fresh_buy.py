"""I22-b fresh-BUY trigger and its thinned random null.

i22b_fresh_buy fires once per symbol-day, on the first 15m bar closing in
10:00-14:30 that clears the day's open by `thr` with volume at `rv` times the
trailing 20-session median for that time of day. i22b_null keeps the same
slots and fires a seeded subset of them.

Run from the repo root: `uv run pytest backtest/tests/test_signal_fresh_buy.py`
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

SIGNALS = Path(__file__).resolve().parents[1] / "strategies" / "signals"
DAYS = [d.date() for d in pd.bdate_range("2024-09-02", periods=24)]


@pytest.fixture
def fresh(load_module):
    return load_module("signal_i22b_fresh_buy", SIGNALS / "i22b_fresh_buy.py")


@pytest.fixture
def null(load_module):
    return load_module("signal_i22b_null", SIGNALS / "i22b_null.py")


@pytest.fixture
def make(synth):
    """Flat sessions; `shape` maps (day index, HH:MM) -> (close, volume)."""

    def build(shape=None):
        idx = synth.nse_minutes(DAYS, session=("09:15", "15:15"), freq="15min")
        df = pd.DataFrame({"datetime": idx, "open": 100.0, "high": 100.0, "low": 100.0})
        df["close"] = 100.0
        df["volume"] = 1000.0
        date = df["datetime"].dt.date
        hhmm = df["datetime"].dt.strftime("%H:%M")
        for (day, tod), (close, vol) in (shape or {}).items():
            row = (date == DAYS[day]) & (hhmm == tod)
            df.loc[row, "close"] = close
            df.loc[row, "volume"] = vol
        return df

    return build


def fired(df, out):
    return df.loc[out["esig"] == 1, "datetime"].dt.strftime("%m-%d %H:%M").tolist()


def at(day, tod):
    return f"{DAYS[day]:%m-%d} {tod}"


def test_fires_on_the_first_qualifying_bar_only(fresh, make):
    df = make({(22, "10:30"): (102.5, 3000.0), (22, "11:00"): (103.0, 4000.0)})
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == [at(22, "10:30")]


def test_once_per_day_but_every_day(fresh, make):
    df = make({(21, "13:00"): (102.5, 3000.0), (23, "10:00"): (102.5, 3000.0)})
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == [at(21, "13:00"), at(23, "10:00")]


def test_window_bounds_are_inclusive(fresh, make):
    df = make(
        {
            (21, "09:45"): (103.0, 3000.0),
            (21, "14:30"): (103.0, 3000.0),
            (22, "14:45"): (103.0, 3000.0),
        }
    )
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == [at(21, "14:30")]


def test_threshold_is_against_the_day_open(fresh, make):
    df = make({(22, "11:00"): (102.5, 3000.0)})
    day = df["datetime"].dt.date == DAYS[22]
    first = int(np.flatnonzero(day)[0])
    df.loc[first, "open"] = 101.0  # +1.5% from this open is not +2%
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == []
    assert fired(df, fresh.entries(df, {"thr": 0.01})) == [at(22, "11:00")]


def test_volume_gate_uses_the_same_time_of_day_median(fresh, make):
    df = make({(22, "11:00"): (102.5, 1400.0)})
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == []
    assert fired(df, fresh.entries(df, {"thr": 0.02, "rv": 1.3})) == [at(22, "11:00")]


def test_down_direction_is_the_put_leg(fresh, make):
    df = make({(22, "11:00"): (97.5, 3000.0), (22, "11:15"): (102.5, 3000.0)})
    params = {"thr": 0.02, "direction": "down"}
    assert fired(df, fresh.entries(df, params)) == [at(22, "11:00")]


def test_no_signal_before_twenty_sessions_of_history(fresh, make):
    df = make({(19, "11:00"): (102.5, 3000.0), (20, "11:00"): (102.5, 3000.0)})
    assert fired(df, fresh.entries(df, {"thr": 0.02})) == [at(20, "11:00")]


def test_null_with_fire_frac_one_reproduces_the_real_signal(fresh, null, make):
    df = make(
        {
            (20, "10:15"): (102.5, 3000.0),
            (21, "12:00"): (102.5, 3000.0),
            (22, "10:30"): (102.5, 3000.0),
            (22, "11:00"): (103.0, 3000.0),
        }
    )
    real = fresh.entries(df, {"thr": 0.02})["esig"]
    np.testing.assert_array_equal(null.entries(df, {"thr": 0.02, "fire_frac": 1.0})["esig"], real)


def test_null_keeps_a_seeded_subset_of_the_real_slots(fresh, null, make):
    shape = {(d, "10:15"): (102.5, 3000.0) for d in range(20, 24)}
    df = make(shape)
    real = fresh.entries(df, {"thr": 0.02})["esig"]
    out = null.entries(df, {"thr": 0.02})["esig"]
    assert not (out & ~real.astype(bool)).any()
    u = np.random.default_rng(7).random(len(df))
    np.testing.assert_array_equal(out, (real.astype(bool) & (u < 0.15)).astype(int))


def test_null_draw_is_read_at_the_first_candidate_bar(null, make):
    """A later candidate on the same day never replaces a rejected first one."""
    df = make({(22, "10:30"): (102.5, 3000.0), (22, "11:00"): (103.0, 3000.0)})
    hit = df["datetime"].dt.strftime("%m-%d %H:%M") == at(22, "10:30")
    i = int(np.flatnonzero(hit)[0])
    u = np.random.default_rng(7).random(len(df))
    out = null.entries(df, {"thr": 0.02, "fire_frac": float(u[i])})  # u[i] < frac fails
    assert fired(df, out) == []
    out = null.entries(df, {"thr": 0.02, "fire_frac": float(u[i]) + 1e-9})
    assert fired(df, out) == [at(22, "10:30")]
