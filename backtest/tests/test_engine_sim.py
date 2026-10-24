"""Trade loops in backtest/engine/sim.py on hand-built bars.

Each test builds a few 15-minute bars with exact prices, so every fill,
exit reason and rupee amount can be checked by hand.
"""

from datetime import time

import numpy as np
import pandas as pd
import pytest

from engine.sim import simulate_flip_close, simulate_intraday, simulate_next_open

TIMES = ["09:15", "09:30", "09:45", "10:00", "10:15", "15:00", "15:15"]


def bars(days, opens=None, highs=None, lows=None, closes=None, times=TIMES):
    rows = []
    for d in days:
        for t in times:
            rows.append({"datetime": pd.Timestamp(f"{d} {t}")})
    df = pd.DataFrame(rows)
    n = len(df)
    df["open"] = opens if opens is not None else np.full(n, 100.0)
    df["high"] = highs if highs is not None else df["open"] + 0.5
    df["low"] = lows if lows is not None else df["open"] - 0.5
    df["close"] = closes if closes is not None else df["open"]
    df["volume"] = 1000.0
    df["signal"] = 0
    df["esig"] = 0
    return df


def no_costs(value, is_buy):
    return 0.0


def intraday_params(**over):
    p = {
        "exit_type": "eod",
        "estart": time(9, 15),
        "cutoff": time(14, 30),
        "sq_time": time(15, 15),
        "sl": 0.01,
        "tp": 0.02,
        "trail": 0.01,
        "slip": 0.0,
        "notional": 10_000,
        "max_per_day": 0,
        "fill_costs": no_costs,
    }
    p.update(over)
    return p


def test_eod_enters_next_open_and_squares_off():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = 1  # signal on the 09:30 close -> fill at 09:45 open
    df.loc[2, "open"] = 100.0
    df.loc[6, "open"] = 104.0  # 15:15 squareoff bar
    (t,) = simulate_intraday("X", df, intraday_params())
    assert "09:45:00" in t["entry_time"] and t["exit_reason"] == "squareoff"
    assert t["qty"] == 100 and t["gross"] == pytest.approx(400.0)


def test_sl_tp_stop_wins_when_both_levels_hit():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = 1
    df.loc[3, ["high", "low"]] = [110.0, 90.0]  # spans stop 99 and target 102
    (t,) = simulate_intraday("X", df, intraday_params(exit_type="sl_tp"))
    assert t["exit_reason"] == "stop" and t["exit_px"] == pytest.approx(99.0)


def test_sl_tp_target():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = 1
    df.loc[3, "high"] = 103.0
    (t,) = simulate_intraday("X", df, intraday_params(exit_type="sl_tp"))
    assert t["exit_reason"] == "target" and t["exit_px"] == pytest.approx(102.0)


def test_trail_follows_the_high():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = 1
    df.loc[3, ["high", "low"]] = [110.0, 109.5]  # best -> 110, stop -> 108.9
    df.loc[4, "low"] = 108.0
    (t,) = simulate_intraday("X", df, intraday_params(exit_type="trail"))
    assert t["exit_reason"] == "trail" and t["exit_px"] == pytest.approx(108.9)


def test_flip_exit_at_open_after_opposite_signal():
    df = bars(["2024-01-02"])
    df.loc[0, "esig"] = 1
    df.loc[2, "signal"] = -1
    df.loc[3, "open"] = 101.0
    (t,) = simulate_intraday("X", df, intraday_params(exit_type="flip"))
    assert t["exit_reason"] == "flip" and "10:00:00" in t["exit_time"]


def test_short_entry_and_slippage_are_adverse():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = -1
    (t,) = simulate_intraday("X", df, intraday_params(slip=0.01))
    assert t["dir"] == "SHORT"
    assert t["entry_px"] == pytest.approx(99.0)  # sells 1% lower
    assert t["exit_px"] == pytest.approx(101.0)  # buys back 1% higher
    assert t["gross"] < 0


def test_entry_window_and_max_per_day():
    df = bars(["2024-01-02"])
    df["esig"] = 1
    trades = simulate_intraday("X", df, intraday_params(exit_type="sl_tp", max_per_day=1))
    assert len(trades) == 1
    late = bars(["2024-01-02"])
    late.loc[5, "esig"] = 1  # 15:00 signal is after the 14:30 cutoff
    assert simulate_intraday("X", late, intraday_params()) == []


def test_costs_are_charged_on_both_fills():
    df = bars(["2024-01-02"])
    df.loc[1, "esig"] = 1
    (t,) = simulate_intraday("X", df, intraday_params(fill_costs=lambda v, is_buy: 7.0))
    assert t["costs"] == 14.0 and t["net"] == t["gross"] - 14.0


def flat_rt(bv, sv):
    return 10.0


def test_next_open_holds_overnight_once_per_day():
    df = bars(["2024-01-02", "2024-01-03"])
    df.loc[[1, 2], "esig"] = 1  # two signals the same day -> one trade
    df.loc[7, "open"] = 105.0  # next day's first bar
    p = {"slip": 0.0, "notional": 10_000, "rt_costs": flat_rt}
    (t,) = simulate_next_open("X", df, p)
    assert t["exit_time"] == "2024-01-03 09:15:00" and t["exit_reason"] == "next_open"
    assert t["net"] == pytest.approx(500.0 - 10.0)
    assert t["net_bps"] == pytest.approx(1e4 * 490 / 10_000)


def test_next_open_window_and_last_day():
    df = bars(["2024-01-02", "2024-01-03"])
    df.loc[1, "esig"] = 1
    df.loc[8, "esig"] = 1  # last day has no next session to exit into
    p = {
        "slip": 0.0,
        "notional": 10_000,
        "rt_costs": flat_rt,
        "entry_window": (time(10, 0), time(14, 30)),
    }
    assert simulate_next_open("X", df, p) == []  # 09:45 entry is outside the window
    p["entry_window"] = None
    assert len(simulate_next_open("X", df, p)) == 1


def test_flip_close_enters_and_exits_on_closes():
    df = bars(["2024-01-02"])
    df["signal"] = [1, 1, 1, 1, -1, -1, -1]
    df.loc[1, "esig"] = 1
    df.loc[1, "close"] = 100.0
    df.loc[4, "close"] = 103.0
    (t,) = simulate_flip_close("X", df, {"slip": 0.0, "notional": 10_000, "rt_costs": flat_rt})
    assert "09:30:00" in t["entry_time"] and "10:15:00" in t["exit_time"]
    assert t["gross"] == pytest.approx(300.0) and t["net"] == pytest.approx(290.0)


def test_flip_close_drops_position_open_at_end():
    df = bars(["2024-01-02"])
    df["signal"] = 1
    df.loc[1, "esig"] = 1
    assert (
        simulate_flip_close("X", df, {"slip": 0.0, "notional": 10_000, "rt_costs": flat_rt}) == []
    )
