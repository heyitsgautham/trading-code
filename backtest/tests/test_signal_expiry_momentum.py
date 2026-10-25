"""Expiry-day momentum triggers (I22-a, I22-c, I23-a) and their random nulls.

All three triggers share one rule from PREREG-I22 and PREREG-I23: on an
expiry day, a 15m bar closing in 12:30-14:00 fires when its close clears the
prior session's close by `thr` and its volume beats `rv` times the median
volume of the same time-of-day bar over the trailing 20 sessions.

Each test builds 25 flat sessions (close 100, 1,000 shares a bar) and shapes
the last one, so the trailing median is exactly 1,000.

Run from the repo root: `uv run pytest backtest/tests/test_signal_expiry_momentum.py`
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

SIGNALS = Path(__file__).resolve().parents[1] / "strategies" / "signals"
DAYS = [d.date() for d in pd.bdate_range("2024-07-01", periods=25)]
TRIGGERS = ["i22a_expiry_momentum", "i23a_expiry_momentum", "i22c_expiry_momentum"]


@pytest.fixture(params=TRIGGERS)
def trigger(request, load_module):
    return load_module(f"signal_{request.param}", SIGNALS / f"{request.param}.py")


@pytest.fixture
def expiry_csv(tmp_path):
    """The last session is a NIFTY weekly and a stock-monthly expiry."""
    path = tmp_path / "expiries.csv"
    pd.DataFrame(
        {
            "date": [DAYS[-1], DAYS[-6], DAYS[-1]],
            "sym": ["NIFTY", "NIFTY", "BANKNIFTY"],
            "cycle": ["week", "week", "month"],
        }
    ).to_csv(path, index=False)
    return str(path)


@pytest.fixture
def make(synth):
    def build(shape=None, days=DAYS):
        idx = synth.nse_minutes(days, session=("09:15", "15:15"), freq="15min")
        df = pd.DataFrame({"datetime": idx, "open": 100.0, "high": 100.0, "low": 100.0})
        df["close"] = 100.0
        df["volume"] = 1000.0
        hhmm = df["datetime"].dt.strftime("%H:%M")
        last = df["datetime"].dt.date == days[-1]
        for tod, (close, vol) in (shape or {}).items():
            row = last & (hhmm == tod)
            df.loc[row, "close"] = close
            df.loc[row, "volume"] = vol
        return df

    return build


def fired_times(df, out):
    return df.loc[out["esig"] == 1, "datetime"].dt.strftime("%m-%d %H:%M").tolist()


def last(tod):
    return f"{DAYS[-1]:%m-%d} {tod}"


def test_fires_inside_the_window_on_an_expiry_day(trigger, make, expiry_csv):
    df = make({"12:30": (101.5, 3000.0), "13:45": (101.5, 3000.0)})
    out = trigger.entries(df, {"thr": 0.01, "rv": 1.5, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == [last("12:30"), last("13:45")]
    assert out["esig"].dtype.kind == "i"
    np.testing.assert_array_equal(out["sig"], out["esig"])


def test_window_is_half_open(trigger, make, expiry_csv):
    df = make({"12:15": (102.0, 3000.0), "14:00": (102.0, 3000.0)})
    out = trigger.entries(df, {"thr": 0.01, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == []


def test_needs_both_the_move_and_the_volume(trigger, make, expiry_csv):
    df = make({"12:30": (100.5, 3000.0), "12:45": (102.0, 1400.0), "13:00": (101.0, 1500.0)})
    out = trigger.entries(df, {"thr": 0.01, "rv": 1.5, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == [last("13:00")]


def test_down_direction_mirrors_the_threshold(trigger, make, expiry_csv):
    df = make({"12:30": (98.5, 3000.0), "13:00": (101.5, 3000.0)})
    params = {"thr": 0.01, "direction": "down", "expiry_csv": expiry_csv}
    assert fired_times(df, trigger.entries(df, params)) == [last("12:30")]


def test_move_is_against_the_prior_session_close(trigger, make, expiry_csv):
    df = make({"12:30": (101.5, 3000.0)})
    prior = df["datetime"].dt.date == DAYS[-2]
    df.loc[prior, "close"] = 101.0  # yesterday closed at 101, so +0.5% today
    out = trigger.entries(df, {"thr": 0.01, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == []


def test_invert_day_filter_moves_to_non_expiry_days(trigger, make, tmp_path):
    other = tmp_path / "other.csv"
    pd.DataFrame({"date": [DAYS[-6]], "sym": ["NIFTY"], "cycle": ["week"]}).to_csv(
        other, index=False
    )
    df = make({"12:30": (101.5, 3000.0)})
    params = {"thr": 0.01, "expiry_csv": str(other)}
    assert fired_times(df, trigger.entries(df, params)) == []
    inverted = trigger.entries(df, {**params, "invert_day_filter": True})
    assert fired_times(df, inverted) == [last("12:30")]


def test_needs_twenty_sessions_of_volume_history(trigger, make, expiry_csv):
    df = make({"12:30": (101.5, 3000.0)}, days=DAYS[-20:])
    out = trigger.entries(df, {"thr": 0.01, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == []
    df = make({"12:30": (101.5, 3000.0)}, days=DAYS[-21:])
    out = trigger.entries(df, {"thr": 0.01, "expiry_csv": expiry_csv})
    assert fired_times(df, out) == [last("12:30")]


def test_expiry_csv_is_required(trigger, make):
    with pytest.raises(ValueError, match="expiry_csv"):
        trigger.entries(make(), {"thr": 0.01})


def test_relative_expiry_csv_resolves_against_backtest_dir(trigger, make, tmp_path, monkeypatch):
    results = tmp_path / "results"
    results.mkdir()
    pd.DataFrame({"date": [DAYS[-1]], "sym": ["NIFTY"], "cycle": ["week"]}).to_csv(
        results / "cal.csv", index=False
    )
    monkeypatch.setattr(trigger, "_BACKTEST_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path.parent)
    df = make({"12:30": (101.5, 3000.0)})
    out = trigger.entries(df, {"thr": 0.01, "expiry_csv": "results/cal.csv"})
    assert fired_times(df, out) == [last("12:30")]


def test_index_trigger_filters_the_calendar_by_sym_and_cycle(make, expiry_csv, load_module):
    i22c = load_module("signal_i22c_sym", SIGNALS / "i22c_expiry_momentum.py")
    df = make({"12:30": (101.5, 3000.0)})
    base = {"thr": 0.01, "expiry_csv": expiry_csv}
    assert fired_times(df, i22c.entries(df, {**base, "sym": "NIFTY", "cycle": "week"}))
    assert fired_times(df, i22c.entries(df, {**base, "sym": "BANKNIFTY", "cycle": "month"}))
    assert not fired_times(df, i22c.entries(df, {**base, "sym": "BANKNIFTY", "cycle": "week"}))
    assert not fired_times(df, i22c.entries(df, {**base, "sym": "FINNIFTY"}))


# ---- random-entry nulls ----------------------------------------------------

NULLS = ["i22a_null", "i23a_null", "i22c_null"]


@pytest.fixture(params=NULLS)
def null(request, load_module):
    return load_module(f"signal_{request.param}", SIGNALS / f"{request.param}.py")


def eligible(df, expiry_days):
    tod = df["datetime"].dt.strftime("%H:%M")
    on_day = df["datetime"].dt.date.isin(expiry_days)
    return (on_day & (tod >= "12:30") & (tod < "14:00")).to_numpy()


def test_null_fires_only_on_eligible_slots(null, make, expiry_csv):
    df = make()
    out = null.entries(df, {"expiry_csv": expiry_csv, "fire_frac": 0.5})
    ok = eligible(df, {DAYS[-1], DAYS[-6]})
    assert out["esig"].sum() > 0
    assert not out["esig"][~ok].any()


def test_null_with_fire_frac_one_takes_every_slot(null, make, expiry_csv):
    df = make()
    out = null.entries(df, {"expiry_csv": expiry_csv, "fire_frac": 1.0})
    want = eligible(df, {DAYS[-1], DAYS[-6]})
    np.testing.assert_array_equal(out["esig"], want.astype(int))


def test_index_null_uses_the_same_sym_and_cycle_calendar(make, expiry_csv, load_module):
    i22c_null = load_module("signal_i22c_null_sym", SIGNALS / "i22c_null.py")
    df = make()
    params = {"expiry_csv": expiry_csv, "fire_frac": 1.0, "sym": "BANKNIFTY"}
    out = i22c_null.entries(df, params)
    np.testing.assert_array_equal(out["esig"], eligible(df, {DAYS[-1]}).astype(int))


def test_null_is_deterministic_per_seed(null, make, expiry_csv):
    df = make()
    params = {"expiry_csv": expiry_csv, "fire_frac": 0.5}
    a = null.entries(df, params)["esig"]
    b = null.entries(df, params)["esig"]
    np.testing.assert_array_equal(a, b)
    draws = {tuple(null.entries(df, {**params, "seed": s})["esig"]) for s in range(5)}
    assert len(draws) > 1


def test_null_draws_match_the_preregistered_seed(make, expiry_csv, load_module):
    """seed=7 and one uniform per bar, so a slot fires iff u[i] < fire_frac."""
    i22a_null = load_module("signal_i22a_null_seed", SIGNALS / "i22a_null.py")
    df = make()
    u = np.random.default_rng(7).random(len(df))
    want = eligible(df, {DAYS[-1], DAYS[-6]}) & (u < 0.15)
    out = i22a_null.entries(df, {"expiry_csv": expiry_csv})
    np.testing.assert_array_equal(out["esig"], want.astype(int))
