"""I1, the RSI-F4 dip-buy (mr_rsi2_final_bt.py): indicators, arms and the day loop.

I1 is the registry's longest-lived long strategy, so its fill rules are pinned
on hand-built daily bars: limit entry at the prior close -0.5% (gap-through at
the open), exits from the next day on, stop before target on the same day,
the 8-day time stop and the futures-listing gate.

Run from the repo root: `uv run pytest backtest/tests/test_mr_rsi2_final_bt.py`
"""

import mr_rsi2_final_bt as mr
import numpy as np
import pandas as pd
import pytest

from engine.costs import futures_rt

F4 = mr.ARMS["F4_refined_alt"]
F1 = mr.ARMS["F1_base"]


def sym_data(n=12, close=100.0, atr=2.0, signal_day=1):
    """Flat bars at `close`; the F4 signal fires on the close of `signal_day`."""
    dates = np.array([d.date() for d in pd.bdate_range("2024-06-03", periods=n)])
    sd = {
        "dates": dates,
        "open": np.full(n, close),
        "high": np.full(n, close),
        "low": np.full(n, close),
        "close": np.full(n, close),
        "atr": np.full(n, atr),
        "rsi2": np.full(n, 50.0),
        "rsi3": np.full(n, 50.0),
        "stock_above": np.ones(n, bool),
        "vix_above": np.ones(n, bool),
        "min_entry_date": None,
    }
    sd["rsi3"][signal_day] = 5.0
    sd["rsi2"][signal_day] = 3.0
    sd["open0930"], sd["low0930"] = sd["open"].copy(), sd["low"].copy()
    return sd


def run(sd, spec=F4, slip=0.0, **kw):
    return mr.simulate("X", sd, spec, slip=slip, **kw)


def test_rsi_is_wilder_smoothed():
    close = pd.Series([10, 11, 10.5, 11.5, 12, 11, 11.8])
    d = close.diff()
    au = ad = 0.0
    want = [np.nan]
    for i in range(1, len(close)):
        up, dn = max(d[i], 0), max(-d[i], 0)
        au = up if i == 1 else au + (up - au) / 3
        ad = dn if i == 1 else ad + (dn - ad) / 3
        want.append(100 - 100 / (1 + au / ad) if ad else 100.0)
    got = mr.rsi(close, 3)
    np.testing.assert_allclose(got[2:], want[2:])


def test_atr14_seeds_from_the_first_true_range():
    h = np.array([10.0, 11.0, 12.0])
    l = np.array([9.0, 9.5, 11.0])
    c = np.array([9.5, 10.5, 11.5])
    got = mr.atr14(h, l, c)
    assert got[0] == 1.0
    assert got[1] == pytest.approx(1.0 + (1.5 - 1.0) / 14)


def test_align_forward_fills_the_regime_onto_trading_days():
    s = pd.Series([True, False], index=pd.to_datetime(["2024-06-03", "2024-06-05"]).date)
    days = pd.to_datetime(["2024-06-02", "2024-06-03", "2024-06-04", "2024-06-05"]).date
    assert mr.align(s, days).tolist() == [False, True, True, False]


@pytest.mark.parametrize(
    ("name", "fields", "fires"),
    [
        ("F1_base", {"rsi2": 4.9}, True),
        ("F1_base", {"rsi2": 5.0}, False),
        ("F3_refined", {"rsi2": 4.0, "vix_above": False}, False),
        ("F4_refined_alt", {"rsi3": 9.9}, True),
        ("F4_refined_alt", {"rsi3": 9.9, "stock_above": False}, False),
        ("F4_refined_alt", {"rsi2": 1.0}, False),
    ],
)
def test_arm_signal_definitions(name, fields, fires):
    sd = {
        "rsi2": np.array([50.0]),
        "rsi3": np.array([50.0]),
        "stock_above": np.array([True]),
        "vix_above": np.array([True]),
    }
    for k, v in fields.items():
        sd[k] = np.array([v])
    assert bool(mr.ARMS[name]["sig"](sd)[0]) is fires


def test_limit_entry_needs_a_touch_of_prior_close_minus_half_percent():
    sd = sym_data()
    assert run(sd) == []  # day 2 never trades down to 99.5
    sd["low"][2] = 99.5
    (t,) = run(sd)
    assert t["entry_time"] == str(sd["dates"][2])
    assert t["entry_px"] == pytest.approx(99.5)


def test_gap_below_the_limit_fills_at_the_open():
    sd = sym_data()
    sd["open"][2:] = 98.0
    sd["low"][2:] = 97.5
    sd["high"][2:] = 98.2
    sd["close"][2:] = 98.0
    (t,) = run(sd)
    assert t["entry_px"] == pytest.approx(98.0)


def test_target_is_entry_plus_three_quarters_of_signal_day_atr():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["high"][4] = 99.5 + 0.75 * 2.0
    (t,) = run(sd)
    assert t["exit_time"] == str(sd["dates"][4])
    assert t["exit_px"] == pytest.approx(101.0)


def test_exits_are_not_checked_on_the_entry_day():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["high"][2] = 105.0  # would hit the target on the entry day itself
    (t,) = run(sd)
    assert t["exit_time"] != str(sd["dates"][2])


def test_stop_wins_when_both_levels_print_on_one_day():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["high"][3], sd["low"][3] = 110.0, 90.0
    (t,) = run(sd)
    assert t["exit_px"] == pytest.approx(99.5 * 0.95)
    assert t["net"] < 0


def test_gap_through_the_stop_fills_at_the_open():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["open"][3], sd["low"][3] = 90.0, 89.0
    (t,) = run(sd)
    assert t["exit_px"] == pytest.approx(90.0)


def test_time_stop_exits_at_the_close_of_the_eighth_day():
    sd = sym_data(n=15)
    sd["low"][2] = 99.5
    sd["close"][9] = 100.4
    (t,) = run(sd)
    assert t["exit_time"] == str(sd["dates"][9])  # entry day 2 counts as day 1
    assert t["exit_px"] == pytest.approx(100.4)


def test_open_style_enters_at_the_next_open_with_pct_levels():
    sd = sym_data()
    sd["open"][2] = 100.2
    sd["high"][3] = 100.2 * 1.01
    (t,) = run(sd, spec=F1)
    assert t["entry_px"] == pytest.approx(100.2)
    assert t["exit_px"] == pytest.approx(100.2 * 1.01)


def test_slippage_and_futures_costs():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["high"][4] = 102.0
    (t,) = run(sd, slip=0.0003)
    entry = 99.5 * 1.0003
    assert t["entry_px"] == pytest.approx(entry)
    qty = int(mr.NOTIONAL // entry)
    assert t["qty"] == qty
    target = entry + 0.75 * 2.0
    assert t["exit_px"] == pytest.approx(target * 0.9997)
    assert t["costs"] == pytest.approx(futures_rt(entry * qty, t["exit_px"] * qty))
    assert t["net"] == pytest.approx(t["gross"] - t["costs"])


def test_listing_gate_blocks_entries_before_futures_listed():
    sd = sym_data()
    sd["low"][2] = 99.5
    sd["min_entry_date"] = str(sd["dates"][5])
    assert run(sd) == []
    assert len(run(sd, gate=False)) == 1


def test_position_open_at_the_end_closes_at_the_last_close():
    sd = sym_data(n=5)
    sd["low"][2] = 99.5
    (t,) = run(sd)
    assert t["exit_time"] == str(sd["dates"][-1])


def test_one_position_at_a_time():
    sd = sym_data(n=15)
    sd["low"][2:] = 99.0
    sd["rsi3"][:] = 5.0  # signal every day
    trades = run(sd)
    for a, b in zip(trades, trades[1:]):
        assert b["entry_time"] > a["exit_time"]


def test_concurrency_counts_overlapping_holds():
    cal = [d.date() for d in pd.bdate_range("2024-06-03", periods=6)]
    trades = pd.DataFrame(
        {
            "entry_time": [str(cal[0]), str(cal[1]), str(cal[4])],
            "exit_time": [str(cal[2]), str(cal[3]), str(cal[5])],
        }
    )
    s = mr.concurrency_stats(trades, cal)
    assert s["max"] == 2
    assert mr.concurrency_stats(trades.iloc[:0], cal) == {}


def test_add_bps():
    t = pd.DataFrame({"net": [50.0], "entry_px": [100.0], "qty": [1000]})
    assert mr.add_bps(t)["net_bps"].iloc[0] == pytest.approx(5.0)
