"""Overnight continuation study (overnight_bt.py) and the slot replay (portfolio.py).

RESEARCH-LOG section 2 calls the overnight up-drift the durable long-side edge,
so its trade rule and cost scenarios are pinned here on a synthetic archive.

Run from the repo root: `uv run pytest backtest/tests/test_overnight_bt.py`
"""

from datetime import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

BT = Path(__file__).resolve().parents[1]
ob = None


@pytest.fixture(autouse=True, scope="module")
def _load(legacy_module):
    global ob
    ob = legacy_module("overnight_bt_under_test", BT / "overnight_bt.py")


@pytest.fixture
def archive(tmp_path, monkeypatch, synth):
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-03-29")]
    df = synth.random_walk_ohlc(synth.nse_minutes(days), start=600.0, sigma=1.5e-3, seed=13)
    # An up-drift and volume bursts, so fresh BUY confluences actually occur.
    drift = np.exp(np.arange(len(df)) * 3e-5)
    for c in ("open", "high", "low", "close"):
        df[c] = df[c] * drift
    df["volume"] = df["volume"] * np.random.default_rng(1).choice([1, 1, 1, 4], len(df))
    synth.write_csv_gz(df, tmp_path / "OVN.csv.gz")
    monkeypatch.setitem(ob.load_1m.__globals__, "DATA_DIR", tmp_path)  # backtest.py's loader
    return tmp_path


def test_trades_enter_in_the_window_and_exit_at_the_next_sessions_open(archive):
    trades = ob.simulate_symbol("OVN")
    assert len(trades) > 5
    seen = set()
    for t in trades:
        entry, exit_ = pd.Timestamp(t["entry_time"]), pd.Timestamp(t["exit_time"])
        assert time(10, 0) <= entry.time() <= time(14, 30)
        assert exit_.time() == time(9, 15)
        assert exit_.date() > entry.date()
        assert entry.date() not in seen  # one overnight position per day
        seen.add(entry.date())
        assert t["qty"] == int(ob.NOTIONAL // t["epx"])
    first = pd.Timestamp(trades[0]["entry_time"])
    assert first >= pd.Timestamp("2024-01-01") + pd.Timedelta(30, unit="D")


def test_scenario_net_applies_slippage_then_route_costs():
    t = {"epx": 100.0, "xpx": 101.0, "qty": 1000}
    for name, (fn, slip) in ob.SCENARIOS.items():
        e, x = 100 * (1 + slip), 101 * (1 - slip)
        want = (x - e) * 1000 - fn(e * 1000, x * 1000)
        assert ob.scenario_net(t, fn, slip) == pytest.approx(want), name
    cash = ob.scenario_net(t, *ob.SCENARIOS["cash_btst"])
    fut = ob.scenario_net(t, *ob.SCENARIOS["futures"])
    assert cash < fut  # delivery STT on both legs costs more than futures


def test_cost_functions():
    b, s = 100_000.0, 101_000.0
    txn = (b + s) * (0.0000297 + 0.000001)
    assert ob.cash_costs(b, s) == pytest.approx(
        30 + txn + (b + s) * 0.001 + b * 0.00015 + 16 + 0.18 * (30 + txn)
    )
    txn = (b + s) * (0.0000173 + 0.000001)
    assert ob.fut_costs(b, s) == pytest.approx(
        30 + txn + s * 0.0005 + b * 0.00002 + 0.18 * (30 + txn)
    )


def test_block_line():
    df = pd.DataFrame({"x": [100.0, -50.0, 200.0]})
    line = ob.block("ALL", df, "x")
    assert "n=     3" in line and "win 66.7%" in line
    assert ob.block("ONE", df.iloc[:1], "x").strip() == "ONE            n=1"


def test_replay_takes_trades_first_come_while_slots_are_free():
    import portfolio

    tdf = pd.DataFrame(
        {
            "entry_time": [
                "2024-01-01 10:00",
                "2024-01-01 10:15",
                "2024-01-01 11:00",
                "2024-01-02 09:15",
            ],
            "exit_time": [
                "2024-01-02 09:15",
                "2024-01-02 09:15",
                "2024-01-02 09:15",
                "2024-01-03 09:15",
            ],
            "net": [1.0, 2.0, 3.0, 4.0],
        }
    )
    taken = portfolio.replay(tdf.iloc[::-1], 2)
    assert taken["net"].tolist() == [1.0, 2.0, 4.0]  # the third finds both slots busy
