"""Vehicle comparison for the I6 stream (vehicle_bt.py): the 15:15 square-off
transform, pricing per vehicle and the capped-concurrency replay.

Run from the repo root: `uv run pytest backtest/tests/test_vehicle_bt.py`
"""

import pytest
import vehicle_bt as vb

from engine.costs import delivery_btst_rt, futures_rt, intraday_equity_fill


def trade(entry_time, exit_time, entry=100.0, exit_=101.0, d=1, sym="AAA", reason="time"):
    return {
        "sym": sym,
        "dir": d,
        "entry_time": entry_time,
        "exit_time": exit_time,
        "entry": entry,
        "exit": exit_,
        "reason": reason,
    }


def test_intraday_round_trip_is_the_two_per_fill_legs():
    assert vb.intraday_rt(1e5, 1.01e5) == pytest.approx(
        intraday_equity_fill(1e5, True) + intraday_equity_fill(1.01e5, False)
    )


def test_square_off_moves_time_exits_to_the_entry_days_1515_open(monkeypatch):
    monkeypatch.setitem(vb._bar1515_cache, "AAA", {"2024-03-04": 102.0})
    monkeypatch.setitem(vb._bar1515_cache, "BBB", {})
    tr = [
        trade("2024-03-04 10:15:00", "2024-03-05 09:15:00"),
        trade("2024-03-04 11:00:00", "2024-03-04 12:00:00", reason="sl"),
        trade("2024-03-04 10:15:00", "2024-03-05 09:15:00", sym="BBB"),
        trade("2024-03-04 10:15:00", "2024-03-05 09:15:00", d=-1),
    ]
    out, dropped = vb.squareoff_1515(tr)
    assert dropped == 1  # BBB has no 15:15 bar that day
    assert out[0]["exit"] == pytest.approx(102.0 * (1 - 3e-4))
    assert (out[0]["exit_time"], out[0]["reason"]) == ("2024-03-04 15:15:00", "sqoff1515")
    assert out[1] is tr[1]  # intraday stop exits pass through untouched
    assert out[2]["exit"] == pytest.approx(102.0 * (1 + 3e-4))  # short buys back higher


def test_priced_sizes_each_trade_and_charges_the_vehicle():
    long_ = trade("2024-03-04 10:15:00", "2024-03-05 09:15:00", 100.0, 101.0)
    short = trade("2025-03-04 10:15:00", "2025-03-05 09:15:00", 100.0, 99.0, d=-1)
    rows = vb.priced([long_, short], futures_rt, lambda t: 100_000)
    qty = 1000.0
    assert rows[0] == (pytest.approx((1000 - futures_rt(100 * qty, 101 * qty)) / 10.0), "2024")
    assert rows[1] == (pytest.approx((1000 - futures_rt(99 * qty, 100 * qty)) / 10.0), "2025")
    dlv = vb.priced([long_], delivery_btst_rt, lambda t: 100_000)
    assert dlv[0][0] < rows[0][0]  # delivery STT costs more than futures
    assert vb.priced([long_], futures_rt, lambda t: None) == []


def test_stats_and_split():
    assert vb.stats([1.0]) is None
    n, m, t = vb.stats([1.0, 3.0])
    assert (n, m) == (2, 2.0) and t == pytest.approx(2.0)
    is_, oos = vb.split([(1.0, "2023"), (3.0, "2024"), (5.0, "2025"), (7.0, "2026")])
    assert is_[1] == 2.0 and oos[1] == 6.0


def test_capped_replay_skips_entries_while_k_positions_are_open():
    tr = [
        trade("2024-03-04 10:00:00", "2024-03-05 09:15:00"),
        trade("2024-03-04 11:00:00", "2024-03-05 09:15:00", sym="BBB"),
        trade("2024-03-04 12:00:00", "2024-03-05 09:15:00", sym="CCC"),
        trade("2024-03-06 10:00:00", "2024-03-07 09:15:00", sym="DDD"),
        trade("2025-01-06 10:00:00", "2025-01-07 09:15:00"),
    ]
    taken, skipped, ret_pct, dd_pct, peak_gross = vb._sim(
        tr, futures_rt, lambda t: 100_000, 2, 1_000_000, oos=False
    )
    assert (taken, skipped) == (3, 1)  # CCC finds both slots full; the 2025 trade is OOS
    assert peak_gross == pytest.approx(0.2)
    per_trade = 1000 - futures_rt(100_000, 101_000)
    assert ret_pct == pytest.approx(3 * per_trade / 1_000_000 * 100)
    taken, *_ = vb._sim(tr, futures_rt, lambda t: 100_000, 2, 1_000_000, oos=True)
    assert taken == 1
