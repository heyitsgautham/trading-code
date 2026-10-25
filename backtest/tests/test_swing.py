"""Daily swing simulator (swing.py): entries, every exit variant and delivery costs.

Run from the repo root: `uv run pytest backtest/tests/test_swing.py`
"""

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]


def _load_swing():
    """swing.py does `from backtest import ...`, meaning backtest.py beside it.

    Under pytest the repo root is on sys.path, where `backtest` is the folder,
    so the legacy module is put in place for the duration of the import.
    """
    saved = sys.modules.get("backtest")
    spec = importlib.util.spec_from_file_location("backtest", BT / "backtest.py")
    legacy = importlib.util.module_from_spec(spec)
    sys.modules["backtest"] = legacy
    try:
        spec.loader.exec_module(legacy)
        spec = importlib.util.spec_from_file_location("swing_under_test", BT / "swing.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if saved is None:
            sys.modules.pop("backtest", None)
        else:
            sys.modules["backtest"] = saved
    return mod


swing = _load_swing()

P = {"entry": "open", "max_hold": 20, "sl": 0.02, "tp": 0.04, "trail": 0.03}


def bars(n=12, px=100.0):
    df = pd.DataFrame({"datetime": pd.bdate_range("2024-03-04", periods=n)})
    for c in ("open", "high", "low", "close"):
        df[c] = px
    df["signal"] = 0
    df["esig"] = 0
    return df


def run(df, variant, **p):
    return swing.simulate_swing("X", df, variant, {**P, **p})


def test_delivery_costs_charge_stt_on_both_sides_and_dp_on_the_sell():
    v = 100_000.0
    txn = v * (swing.EXCH_TXN + swing.SEBI_FEE)
    buy = 15 + txn + v * 0.001 + v * 0.00015 + 0.18 * (15 + txn)
    sell = 15 + txn + v * 0.001 + 16 + 0.18 * (15 + txn)
    assert swing.dlv_costs(v, True) == pytest.approx(buy)
    assert swing.dlv_costs(v, False) == pytest.approx(sell)


def test_resample_daily(synth):
    one = synth.random_walk_ohlc(synth.nse_minutes(["2024-03-04", "2024-03-05"]), seed=2)
    d = swing.resample_daily(one)
    assert len(d) == 2
    assert d["close"].iloc[0] == one["close"].iloc[374]
    assert d["volume"].iloc[1] == one["volume"].iloc[375:].sum()


def test_enters_at_the_next_open_with_slippage():
    df = bars()
    df.loc[2, "esig"] = 1
    df.loc[3, "open"] = 101.0
    (t, *_) = run(df, "nday3")
    assert t["entry_time"] == "2024-03-07"
    assert t["entry_px"] == pytest.approx(round(101 * 1.0002, 2))
    assert t["exit_reason"] == "nday3" and t["days_held"] == 3


def test_close_entry_mode_uses_the_signal_bars_close():
    df = bars()
    df.loc[2, "esig"] = 1
    df.loc[2, "close"] = 99.0
    (t, *_) = run(df, "nday1", entry="close")
    assert t["entry_time"] == "2024-03-06"
    assert t["entry_px"] == pytest.approx(round(99 * 1.0002, 2))


def test_flip_exit_at_the_open_after_the_opposite_signal():
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[5, "signal"] = -1
    df.loc[6, "open"] = 104.0
    (t, *_) = run(df, "flip")
    assert t["exit_reason"] == "flip" and t["exit_time"] == "2024-03-12"
    assert t["exit_px"] == pytest.approx(round(104 * 0.9998, 2))


def test_stop_inside_the_day_fills_at_the_stop():
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[4, "low"] = 97.0
    (t, *_) = run(df, "sl_tp")
    stop = 100 * 1.0002 * 0.98
    assert t["exit_reason"] == "stop"
    assert t["exit_px"] == pytest.approx(round(stop * 0.9998, 2))


def test_gap_below_the_stop_fills_at_the_open():
    """A daily bar that opens under the stop cannot be sold at the stop."""
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[4, ["open", "high", "low", "close"]] = [94.0, 95.0, 93.0, 94.5]
    (t, *_) = run(df, "sl_tp")
    assert t["exit_reason"] == "stop"
    assert t["exit_px"] == pytest.approx(round(94 * 0.9998, 2))


def test_gap_above_the_target_fills_at_the_open():
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[4, ["open", "high", "low", "close"]] = [106.0, 107.0, 105.5, 106.5]
    (t, *_) = run(df, "sl_tp")
    assert t["exit_reason"] == "target"
    assert t["exit_px"] == pytest.approx(round(106 * 0.9998, 2))


def test_trailing_stop_follows_the_high_and_respects_gaps():
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[3:, ["open", "high", "low", "close"]] = 110.0
    df.loc[6, ["open", "high", "low", "close"]] = [104.0, 104.5, 103.0, 104.0]
    (t, *_) = run(df, "trail")
    assert t["exit_reason"] == "trail"
    assert t["exit_px"] == pytest.approx(round(104 * 0.9998, 2))  # opened under 110 * 0.97


def test_max_hold_and_data_end():
    df = bars(n=30)
    df.loc[1, "esig"] = 1
    (t, *_) = run(df, "flip", max_hold=5)
    assert t["exit_reason"] == "max_hold" and t["days_held"] == 5
    df = bars(n=6)
    df.loc[1, "esig"] = 1
    (t,) = run(df, "flip")
    assert t["exit_reason"] == "data_end"


def test_delivery_round_trip_net():
    df = bars()
    df.loc[1, "esig"] = 1
    df.loc[3:, "close"] = 103.0
    (t, *_) = run(df, "nday1")
    qty = t["qty"]
    entry = 100 * 1.0002
    exit_ = 103 * 0.9998
    costs = swing.dlv_costs(entry * qty, True) + swing.dlv_costs(exit_ * qty, False)
    assert t["costs"] == pytest.approx(round(costs, 2))
    assert t["net"] == pytest.approx(round((exit_ - entry) * qty - costs, 2))
    assert np.isclose(t["gross"], round((exit_ - entry) * qty, 2))
