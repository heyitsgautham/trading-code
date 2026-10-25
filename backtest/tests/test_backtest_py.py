"""backtest.py, the original 4-condition backtester: costs, resampling and
each exit variant of simulate_symbol().

The engine replaced it for new work, but the parity configs and RESEARCH-LOG
section 1 numbers still come from it, so its trade model stays pinned.

Run from the repo root: `uv run pytest backtest/tests/test_backtest_py.py`
"""

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]
P = {
    "notional": 100_000,
    "estart": time(9, 15),
    "cutoff": time(14, 30),
    "max_per_day": 0,
    "sl": 0.005,
    "tp": 0.010,
    "trail": 0.0075,
    "slip": 0.0,
}


@pytest.fixture
def bt(load_module):
    return load_module("legacy_backtest_py", BT / "backtest.py")


def day_bars(day="2024-03-04", n=25, px=100.0):
    idx = pd.date_range(f"{day} 09:15", periods=n, freq="15min")
    df = pd.DataFrame({"datetime": idx, "open": px, "high": px, "low": px, "close": px})
    df["signal"] = 0
    df["esig"] = 0
    return df


def set_bar(df, i, o=None, h=None, low=None, c=None):
    for col, v in (("open", o), ("high", h), ("low", low), ("close", c)):
        if v is not None:
            df.loc[i, col] = v


def test_fill_costs_buy_and_sell_legs(bt):
    v = 100_000.0
    txn = v * (bt.EXCH_TXN + bt.SEBI_FEE)
    buy = bt.BROKERAGE_FLAT + txn + v * bt.STAMP_BUY + 0.18 * (bt.BROKERAGE_FLAT + txn)
    sell = bt.BROKERAGE_FLAT + txn + v * bt.STT_SELL + 0.18 * (bt.BROKERAGE_FLAT + txn)
    assert bt.fill_costs(v, is_buy=True) == pytest.approx(buy)
    assert bt.fill_costs(v, is_buy=False) == pytest.approx(sell)
    assert bt.fill_costs(v, False) - bt.fill_costs(v, True) == pytest.approx(
        v * (bt.STT_SELL - bt.STAMP_BUY)
    )


def test_resample_labels_bars_by_their_start(bt, synth):
    idx = synth.nse_minutes(["2024-03-04"])
    one = synth.random_walk_ohlc(idx, seed=4)
    out = bt.resample(one, 15)
    assert out["datetime"].iloc[0] == pd.Timestamp("2024-03-04 09:15")
    first = one.iloc[:15]
    row = out.iloc[0]
    assert row["open"] == first["open"].iloc[0]
    assert row["high"] == first["high"].max()
    assert row["low"] == first["low"].min()
    assert row["close"] == first["close"].iloc[-1]
    assert row["volume"] == first["volume"].sum()
    assert len(out) == 25  # 09:15 .. 15:15, the last bar holding 15:15-15:29


def test_eod_enters_next_open_and_squares_off_at_1515(bt):
    df = day_bars()
    df.loc[3, "esig"] = 1
    set_bar(df, 4, o=101.0)
    set_bar(df, 24, o=103.0)  # 15:15 bar
    (t,) = bt.simulate_symbol("X", df, "eod", P)
    assert t["entry_time"].startswith("2024-03-04T10:15")
    assert t["exit_reason"] == "squareoff"
    assert t["exit_time"].startswith("2024-03-04T15:15")
    qty = int(100_000 // 101.0)
    assert t["qty"] == qty
    assert t["gross"] == pytest.approx(round(2.0 * qty, 2))
    costs = bt.fill_costs(101.0 * qty, True) + bt.fill_costs(103.0 * qty, False)
    assert t["costs"] == pytest.approx(round(costs, 2))
    assert t["net"] == pytest.approx(round(2.0 * qty - costs, 2))


def test_entries_outside_the_window_are_skipped(bt):
    df = day_bars()
    df.loc[22, "esig"] = 1  # 14:45 signal, 15:00 entry is past the 14:30 cutoff
    assert bt.simulate_symbol("X", df, "eod", P) == []
    df = day_bars()
    df.loc[0, "esig"] = 1  # 09:15 signal, 09:30 entry
    assert bt.simulate_symbol("X", df, "eod", {**P, "estart": time(9, 45)}) == []


def test_sl_tp_takes_the_stop_when_both_are_hit(bt):
    df = day_bars()
    df.loc[3, "esig"] = 1
    set_bar(df, 6, h=102.0, low=99.0)  # +2% and -1% in one bar
    (t,) = bt.simulate_symbol("X", df, "sl_tp", P)
    assert t["exit_reason"] == "stop"
    assert t["exit_px"] == pytest.approx(99.5)


def test_sl_tp_target_for_a_short(bt):
    df = day_bars()
    df.loc[3, "esig"] = -1
    set_bar(df, 6, low=98.9)
    (t,) = bt.simulate_symbol("X", df, "sl_tp", P)
    assert t["dir"] == "SHORT"
    assert t["exit_reason"] == "target"
    assert t["exit_px"] == pytest.approx(99.0)
    assert t["gross"] > 0


def test_trail_follows_the_best_high(bt):
    df = day_bars()
    df.loc[3, "esig"] = 1
    df.loc[5:, ["open", "high", "low", "close"]] = 104.0
    set_bar(df, 7, low=103.0)  # 104 * (1 - 0.0075) = 103.22
    (t,) = bt.simulate_symbol("X", df, "trail", P)
    assert t["exit_reason"] == "trail"
    assert t["exit_time"].startswith("2024-03-04T11:00")
    assert t["exit_px"] == pytest.approx(104.0 * (1 - 0.0075), abs=0.01)


def test_flip_exits_at_the_open_after_the_opposite_signal(bt):
    df = day_bars()
    df.loc[3, "esig"] = 1
    df.loc[3:7, "signal"] = 1
    df.loc[8, "signal"] = -1
    set_bar(df, 9, o=100.7)
    (t,) = bt.simulate_symbol("X", df, "flip", P)
    assert t["exit_reason"] == "flip"
    assert t["exit_time"].startswith("2024-03-04T11:30")
    assert t["exit_px"] == 100.7


def test_one_position_at_a_time_and_max_per_day(bt):
    df = day_bars()
    df.loc[[2, 3, 10, 11], "esig"] = 1
    set_bar(df, 8, low=99.0)  # stops the first trade
    trades = bt.simulate_symbol("X", df, "sl_tp", P)
    assert [t["entry_time"][11:16] for t in trades] == ["10:00", "12:00"]
    capped = bt.simulate_symbol("X", df, "sl_tp", {**P, "max_per_day": 1})
    assert len(capped) == 1


def test_slippage_is_adverse_on_both_fills(bt):
    df = day_bars()
    df.loc[3, "esig"] = -1
    (t,) = bt.simulate_symbol("X", df, "eod", {**P, "slip": 0.001})
    assert t["entry_px"] == pytest.approx(99.9)  # short sells lower
    assert t["exit_px"] == pytest.approx(100.1)  # and buys back higher
    assert t["gross"] < 0


def test_signal_on_the_last_bar_does_not_carry_overnight(bt):
    df = pd.concat([day_bars("2024-03-04"), day_bars("2024-03-05")], ignore_index=True)
    df.loc[24, "esig"] = 1  # 15:15 on day one
    assert bt.simulate_symbol("X", df, "eod", P) == []


def test_summarize_reports_pf_drawdown_and_years(bt):
    trades = pd.DataFrame(
        {
            "net": [100.0, -50.0, 30.0, -80.0],
            "gross": [120.0, -30.0, 50.0, -60.0],
            "costs": [20.0] * 4,
            "dir": ["LONG", "SHORT", "LONG", "LONG"],
            "exit_time": ["2024-01-02", "2024-01-03", "2025-01-02", "2025-01-03"],
        }
    )
    s = bt.summarize(trades, 100_000)
    assert s["trades"] == 4
    assert s["win_rate_pct"] == 50.0
    assert s["profit_factor"] == pytest.approx(round(130 / 130, 2))
    assert s["max_drawdown"] == -100  # peak 100, then -50 and later -80 from 80
    assert s["by_year_net"] == {"2024": 50, "2025": -50}
    assert (s["long_trades"], s["short_trades"]) == (3, 1)
    assert bt.summarize(None, 100_000) == {"trades": 0}


def test_prepare_symbol_trims_the_warmup_month(bt, synth, tmp_path, monkeypatch):
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-03-29")]
    df = synth.random_walk_ohlc(synth.nse_minutes(days), seed=9)
    synth.write_csv_gz(df, tmp_path / "ABC.csv.gz")
    monkeypatch.setattr(bt, "DATA_DIR", tmp_path)
    out = bt.prepare_symbol("ABC", 15)
    assert out["datetime"].min() >= pd.Timestamp("2024-01-31 09:15")
    assert {"signal", "esig", "vwap", "m"} <= set(out.columns)
    cut = bt.prepare_symbol("ABC", 15, date_from="2024-03-01", date_to="2024-03-15")
    assert cut["datetime"].min() >= pd.Timestamp("2024-03-01")
    assert cut["datetime"].max() < pd.Timestamp("2024-03-15")
    assert np.isin(out["esig"].unique(), [-1, 0, 1]).all()
