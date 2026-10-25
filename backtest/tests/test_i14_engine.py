"""I14 NIFTY weekly short premium (i14_engine.py): the SL/TP/square-off scan,
naked and iron-fly pricing, and the cell metrics.

Each test builds one session of 1m ATM call and put bars, plus the wings, in
the shape i14_data.load_series() returns.

Run from the repo root: `uv run pytest backtest/tests/test_i14_engine.py`
"""

from datetime import date, time
from types import SimpleNamespace

import i14_data as dat
import i14_engine as eng
import pandas as pd
import pytest

from engine.costs import options_premium_rt

DAY = date(2024, 6, 6)


def series(px, strike=22500.0, spot=22510.0, moves=None):
    ts = pd.date_range(f"{DAY} 09:15", f"{DAY} 15:29", freq="1min")
    df = pd.DataFrame({"ist": ts, "open": px, "high": px, "low": px, "close": px})
    for t, (h, lo, c) in (moves or {}).items():
        k = df["ist"].dt.strftime("%H:%M") == t
        df.loc[k, ["high", "low", "close"]] = (h, lo, c)
    df["ts"] = [dat.ist_to_ts(DAY, t.time()) for t in ts]
    df["day"] = DAY
    df["tod"] = ts.time
    df["strike"] = strike
    df["spot"] = spot
    return df


def scan(call, put, sl=1.6, tp=0.35, entry=time(10, 15)):
    bars = dat.build_day_bars(call, put)
    return eng.find_exits_for_combo(
        entry, 0, sl, tp, dat.to_ts_dict(call), dat.to_ts_dict(put), bars, {0: [DAY]}
    )


def test_stop_when_the_combined_high_reaches_sl_times_premium():
    call = series(100.0, moves={"11:00": (230.0, 99.0, 150.0)})  # 230 + 100 >= 320
    put = series(100.0)
    (tr,), no_entry, no_exit = scan(call, put)
    assert (no_entry, no_exit) == (0, 0)
    assert tr["premium_collected"] == 200.0
    assert tr["reason"] == "sl"
    assert tr["exit_ts"] == dat.ist_to_ts(DAY, time(11, 0))
    # The stop exits at the bar closes (250 here), not at the 320 trigger level.
    assert (tr["exit_call_px"], tr["exit_put_px"]) == (150.0, 100.0)


def test_target_when_the_combined_low_reaches_the_capture_level():
    call = series(100.0, moves={"12:00": (100.0, 30.0, 40.0)})
    put = series(100.0, moves={"12:00": (100.0, 90.0, 95.0)})
    (tr,), _, _ = scan(call, put)
    assert tr["reason"] == "tp"  # 30 + 90 = 120 <= 0.65 * 200 = 130


def test_square_off_at_1515_and_no_target_arm():
    (tr,), _, _ = scan(series(100.0), series(100.0), tp=None)
    assert tr["reason"] == "eod"
    assert tr["exit_ts"] == dat.ist_to_ts(DAY, time(15, 15))


def test_the_entry_bar_itself_is_never_an_exit():
    call = series(100.0, moves={"10:15": (500.0, 99.0, 100.0)})
    (tr,), _, _ = scan(call, series(100.0))
    assert tr["reason"] == "eod"


def test_mismatched_strikes_or_missing_bars_skip_the_day():
    trades, no_entry, _ = scan(series(100.0), series(100.0, strike=22550.0))
    assert trades == [] and no_entry == 1
    trades, no_entry, _ = scan(series(100.0), series(100.0), entry=time(16, 0))
    assert trades == [] and no_entry == 1


def raw_trade():
    return {
        "day": DAY,
        "entry_ts": 1,
        "exit_ts": 2,
        "entry_call_px": 100.0,
        "entry_put_px": 90.0,
        "exit_call_px": 60.0,
        "exit_put_px": 110.0,
        "spot_entry": 25000.0,
        "reason": "eod",
    }


def test_naked_pricing():
    p = eng.price_naked(raw_trade(), 75)
    assert p["gross"] == pytest.approx((40 - 20) * 75)
    cost = options_premium_rt(60 * 75, 100 * 75) + options_premium_rt(110 * 75, 90 * 75)
    assert p["cost"] == pytest.approx(cost)
    assert p["net"] == pytest.approx(p["gross"] - cost)
    assert p["margin"] == pytest.approx(dat.MARGIN_BASE_NAKED)


def test_iron_fly_adds_long_wings_and_their_costs():
    w = lambda px: SimpleNamespace(close=px)  # noqa: E731
    wc = {1: w(20.0), 2: w(10.0)}
    wp = {1: w(15.0), 2: w(25.0)}
    p = eng.price_ironfly(raw_trade(), 75, wc, wp)
    assert p["gross"] == pytest.approx((40 - 20 - 10 + 10) * 75)
    wings = options_premium_rt(20 * 75, 10 * 75) + options_premium_rt(15 * 75, 25 * 75)
    naked = eng.price_naked(raw_trade(), 75)
    assert p["cost"] == pytest.approx(naked["cost"] + wings)
    assert p["n_legs_open"] == 4
    assert eng.price_ironfly(raw_trade(), 75, {}, wp) is None  # wing data gap


def test_price_rows_uses_the_dated_lot_size():
    ctx = SimpleNamespace(wingcall_dict={}, wingput_dict={})
    rows, gaps = eng.price_rows(
        [raw_trade(), dict(raw_trade(), day=date(2024, 1, 4))], "naked", ctx
    )
    assert [r["lot"] for r in rows] == [50, 50]
    assert gaps == 0
    rows, gaps = eng.price_rows([raw_trade()], "ironfly", ctx)
    assert rows == [] and gaps == 1
    assert dat.lot_size("2024-11-01") == 75


def test_cell_metrics_gates_and_tail():
    days = [date(2022, 3, 1), date(2023, 3, 1), date(2024, 3, 1), date(2024, 4, 1)]
    rows = [
        {"day": d, "reason": r, "net": n, "margin": 100_000.0}
        for d, r, n in zip(days, ["eod", "sl", "tp", "eod"], [1000.0, -400.0, 800.0, 200.0])
    ]
    m = eng.cell_metrics(rows, {}, "10:15", 0, 1.6, 0.35, "naked")
    assert m["n"] == 4 and m["pf"] == pytest.approx(round(2000 / 400, 3))
    assert m["per_year_pnl"] == {2022: 1000.0, 2023: -400.0, 2024: 1000.0}
    assert m["passes_p5_all3years"] is False
    assert m["passes_n50"] is False
    assert m["exit_mix_pct"]["eod"] == 50.0
    assert m["total_return_pct"] == pytest.approx(1600 / dat.CAP * 100, abs=1e-3)
    empty = eng.cell_metrics([], {}, "10:15", 0, 1.6, None, "naked")
    assert empty["n"] == 0 and empty["tp"] == "none"
