"""Intraday momentum option-buy trigger (strategies/signals/ce_trigger.py).

The trigger is a port of opt_stage_b.py gen_trades(): at the 10:15 or 11:15
checkpoint, the move from the prior close must reach move_min % and the
cumulative day volume must run at rvol_min times its 20-day pace.

Each test builds 21 flat sessions of 15m bars (1,000 shares a bar, so the
20-day average day volume is 25,000) and then shapes day 22.

Run from the repo root: `uv run pytest backtest/tests/test_signal_ce_trigger.py`
"""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from engine.signals import load_signal

STRATEGIES = Path(__file__).resolve().parents[1] / "strategies"
DAYS = [d.date() for d in pd.bdate_range("2024-01-01", periods=22)]
BAR = {"10:15": 4, "11:15": 8}  # bar index within a 09:15..15:15 session


@pytest.fixture
def entries():
    return load_signal("signals/ce_trigger.py::entries", STRATEGIES)


@pytest.fixture
def make(synth):
    """Build the frame; `last` maps bar index -> (close, volume) on day 22."""

    def build(last=None, days=DAYS):
        idx = synth.nse_minutes(days, session=("09:15", "15:15"), freq="15min")
        df = pd.DataFrame({"datetime": idx, "open": 100.0, "high": 100.0, "low": 100.0})
        df["close"] = 100.0
        df["volume"] = 1000.0
        day = df["datetime"].dt.date == days[-1]
        first = int(np.flatnonzero(day)[0])
        for i, (close, vol) in (last or {}).items():
            df.loc[first + i :, "close"] = close  # the move persists to the close
            df.loc[first + i, "volume"] = vol
        return df, first

    return build


def fired(out):
    return {int(i): int(out["esig"][i]) for i in np.flatnonzero(out["esig"])}


def test_up_move_with_volume_fires_at_the_checkpoint(entries, make):
    # 5 bars to 10:15, 1000*4 + 6000 = 10,000 vs 25,000 * 5/25 = 5,000 -> rvol 2.0
    df, first = make({BAR["10:15"]: (103.0, 6000.0)})
    assert fired(entries(df, {})) == {first + BAR["10:15"]: 1}


def test_move_without_relative_volume_does_not_fire(entries, make):
    df, _ = make({BAR["10:15"]: (103.0, 2000.0)})  # rvol 1.2
    assert fired(entries(df, {})) == {}


def test_move_below_threshold_does_not_fire(entries, make):
    df, _ = make({BAR["10:15"]: (102.0, 6000.0)})  # +2.0% < 2.5%
    assert fired(entries(df, {})) == {}
    assert fired(entries(df, {"move_min": 2.0})) != {}


def test_long_direction_ignores_down_moves(entries, make):
    df, first = make({BAR["10:15"]: (97.0, 6000.0)})
    assert fired(entries(df, {})) == {}
    assert fired(entries(df, {"direction": "both"})) == {first + BAR["10:15"]: -1}


def test_only_the_first_passing_checkpoint_fires(entries, make):
    df, first = make({BAR["10:15"]: (103.0, 6000.0), BAR["11:15"]: (106.0, 20000.0)})
    assert fired(entries(df, {})) == {first + BAR["10:15"]: 1}


def test_later_checkpoint_fires_when_the_first_one_misses(entries, make):
    # 10:15 is flat; by 11:15 cumulative volume is 8,000 + 12,000 = 20,000
    # against a 9-bar pace of 9,000 -> rvol 2.2.
    df, first = make({BAR["11:15"]: (103.0, 12000.0)})
    assert fired(entries(df, {})) == {first + BAR["11:15"]: 1}


def test_no_room_before_square_off_skips_the_day(entries, make):
    df, first = make({BAR["10:15"]: (103.0, 6000.0)})
    # Square-off at 10:45 is bar 6; 4 + 2 < 6 fails, as in the old script.
    assert fired(entries(df, {"squareoff": "10:45"})) == {}
    assert fired(entries(df, {"squareoff": "11:00"})) == {first + BAR["10:15"]: 1}


def test_needs_twenty_prior_days_of_volume(entries, make):
    df, _ = make({BAR["10:15"]: (103.0, 6000.0)}, days=DAYS[-20:])
    assert fired(entries(df, {})) == {}


def test_move_is_measured_from_the_prior_close_not_the_open(entries, make):
    df, first = make({BAR["10:15"]: (103.0, 6000.0)})
    # Gap the whole of day 22 up to 103 from the open: no intraday move needed.
    df.loc[first:, ["open", "high", "low", "close"]] = 103.0
    assert fired(entries(df, {})) == {first + BAR["10:15"]: 1}
