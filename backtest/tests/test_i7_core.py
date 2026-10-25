"""I7, the SMC CHoCH port to Binance perps (i7_core.py): filters, trade pricing,
the flip and random nulls, stats and overlap counting.

The bars are built by hand: a 15m series whose bar j opens exactly on a 1m
bar, so the 1m exit walk and every cost can be checked.

Run from the repo root: `uv run pytest backtest/tests/test_i7_core.py`
"""

import i7_core as i7
import numpy as np
import pandas as pd
import pytest


def make_P(n15=8, px=100.0, path=None):
    ts1 = pd.date_range("2024-03-01", periods=n15 * 15, freq="1min").to_numpy()
    o1 = np.full(len(ts1), px)
    h1, l1, c1 = o1 + 0.05, o1 - 0.05, o1.copy()
    for k, (hi, lo) in (path or {}).items():
        h1[k], l1[k] = hi, lo
    ts15 = ts1[::15]
    return dict(
        sym="BTCUSDT",
        ts15=ts15,
        o=np.full(n15, px),
        h=np.full(n15, px + 1),
        l=np.full(n15, px - 1),
        c=np.full(n15, px),
        v=np.full(n15, 100.0),
        n15=n15,
        ts1=ts1,
        o1=o1,
        h1=h1,
        l1=l1,
        c1=c1,
        n1=len(ts1),
        vsma=np.full(n15, 50.0),
        adx=np.full(n15, 30.0),
        events=[],
    )


def event(i, tag="CHoCH", direc=1, opp=98.0):
    return {"i": i, "tag": tag, "dir": direc, "opp_level": opp}


def test_filter_keeps_choch_with_volume_and_adx_and_a_next_bar():
    P = make_P()
    P["events"] = [event(1), event(2, tag="BOS"), event(7), event(3), event(4)]
    P["vsma"][3] = 100.0  # volume ratio 1.0 < 1.5
    P["adx"][4] = 19.9
    assert [e["i"] for e in i7._filter_events(P)] == [1]


def test_long_target_fills_and_costs_are_charged():
    # Entry at 15m bar 2 = 1m bar 30, risk 2 so target 103; 1m bar 40 prints 103.5.
    P = make_P(path={40: (103.5, 99.9)})
    t = i7._price_trade(P, 2, 1, 98.0, "real", "sig", 24.0, 5.0, 3.0, 1.0)
    assert t["reason"] == "tp" and t["tp_raw"] == 103.0
    assert t["exit_time"] == str(pd.Timestamp(P["ts1"][40]))
    entry, exit_px = 100 * 1.0003, 103 * 0.9997
    qty = i7.NOTIONAL / entry
    assert t["gross"] == pytest.approx((exit_px - entry) * qty)
    assert t["fee_cost"] == pytest.approx((entry + exit_px) * qty * 5e-4)
    hold = 10 / 60
    assert t["hold_hours"] == pytest.approx(hold)
    assert t["funding_cost"] == pytest.approx(hold / 8 * 1e-4 * i7.NOTIONAL)
    assert t["net"] == pytest.approx(t["gross"] - t["fee_cost"] - t["funding_cost"])
    assert t["risk_bps"] == pytest.approx(200.0)


def test_stop_first_and_short_funding_credit():
    P = make_P(path={35: (103.5, 97.0)})  # both levels in one 1m bar
    t = i7._price_trade(P, 2, 1, 98.0, "real", None, 24.0, 5.0, 0.0, 1.0)
    assert t["reason"] == "sl" and t["exit"] == pytest.approx(98.0)
    s = i7._price_trade(make_P(), 2, -1, 102.0, "real", None, 1.0, 5.0, 0.0, 1.0)
    assert s["reason"] == "time" and s["funding_cost"] < 0  # shorts receive


def test_degenerate_or_unfillable_trades_are_skipped():
    P = make_P()
    assert i7._price_trade(P, 2, 1, 99.99, "real", None, 24, 5, 3, 1) is None  # 1 bp risk
    assert i7._price_trade(P, 2, 1, 101.0, "real", None, 24, 5, 3, 1) is None  # stop above a long
    assert i7._price_trade(P, 8, 1, 98.0, "real", None, 24, 5, 3, 1) is None  # no bar 8
    assert i7._price_trade(P, 2, 1, np.nan, "real", None, 24, 5, 3, 1) is None
    P["ts1"] = P["ts1"] + np.timedelta64(30, "s")  # 15m opens no longer on a 1m bar
    assert i7._price_trade(P, 2, 1, 98.0, "real", None, 24, 5, 3, 1) is None


def test_flip_null_mirrors_the_stop_about_the_entry():
    P = make_P()
    P["events"] = [event(1, opp=97.0)]
    (real,) = i7.simulate_real(P, 1.0, 5.0, 0.0, 0.0)
    (flip,) = i7.simulate_flip(P, 1.0, 5.0, 0.0, 0.0)
    assert (real["dir"], flip["dir"]) == (1, -1)
    assert flip["stop_raw"] == pytest.approx(103.0)
    assert flip["risk_bps"] == pytest.approx(real["risk_bps"])
    assert real["sig_time"] == flip["sig_time"] == str(pd.Timestamp(P["ts15"][1]))


def test_random_null_matches_count_direction_mix_and_risk_pool():
    P = make_P(n15=40)
    real = [
        {"dir": 1, "risk_bps": 50.0},
        {"dir": -1, "risk_bps": 80.0},
        {"dir": 1, "risk_bps": 50.0},
    ]
    out = i7.simulate_random(P, real, 1.0, 5.0, 0.0, 0.0, np.random.default_rng(7))
    assert len(out) == 3
    assert sorted(t["dir"] for t in out) == [-1, 1, 1]
    assert {round(t["risk_bps"]) for t in out} <= {50, 80}
    again = i7.simulate_random(P, real, 1.0, 5.0, 0.0, 0.0, np.random.default_rng(7))
    assert [t["entry_time"] for t in out] == [t["entry_time"] for t in again]
    assert i7.simulate_random(P, [], 1.0, 5.0, 0.0, 0.0, np.random.default_rng(7)) == []


def test_run_mode_dispatch():
    P = make_P()
    P["events"] = [event(1)]
    assert len(i7.run_mode(P, "real", 1.0)) == 1
    assert i7.run_mode(P, "null_flip", 1.0)[0]["dir"] == -1
    assert len(i7.run_mode(P, "null_random", 1.0)) == 1
    with pytest.raises(ValueError):
        i7.run_mode(P, "nope")


def trade(entry, exit_, net_bps, sym="A", reason="tp"):
    return {
        "sym": sym,
        "entry_time": entry,
        "exit_time": exit_,
        "net_bps": net_bps,
        "gross_bps": net_bps + 10,
        "gross": (net_bps + 10) * 10,
        "risk_bps": 100.0,
        "hold_hours": 2.0,
        "reason": reason,
    }


def test_split_stats_and_overlaps():
    tr = [
        trade("2022-01-03 00:00", "2022-01-03 05:00", 20.0),
        trade("2022-01-03 02:00", "2022-01-03 03:00", -10.0, reason="sl"),
        trade("2025-02-01 00:00", "2025-02-01 01:00", 5.0, sym="B", reason="time"),
        trade("2021-12-31 00:00", "2021-12-31 01:00", 1.0),
    ]
    is_t, oos_t = i7.split(tr)
    assert len(is_t) == 2 and len(oos_t) == 1  # 2021 is before IS_START
    s = i7.stats(tr[:3])
    assert s["n"] == 3 and s["pf"] == pytest.approx(2.5)
    assert s["exit_mix"] == {"tp": 33.3, "sl": 33.3, "time": 33.3}
    assert s["avg_R"] == pytest.approx(np.mean([300, 0, 150]) / 1000)
    assert i7.count_overlaps(tr[:3]) == (1, 3)
    assert i7.stats([]) == {"n": 0}
