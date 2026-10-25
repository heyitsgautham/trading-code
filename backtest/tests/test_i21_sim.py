"""I21 stock-futures event study (i21_sim.py): exit walks, the trade stream and stats.

The walks read a SymData; these tests use a stand-in with four bars a day
(09:15, 09:16, 15:28, 15:29) so every fill and label can be checked by hand.

Run from the repo root: `uv run pytest backtest/tests/test_i21_sim.py`
"""

from types import SimpleNamespace

import i21_sim as sim
import numpy as np
import pandas as pd
import pytest
from i21_signals import SLIP

TIMES = ("09:15", "09:16", "15:28", "15:29")


def symdata(days):
    """days: list of 4-tuples of (o, h, l, c) bars, one tuple per session."""
    dates = pd.bdate_range("2024-03-04", periods=len(days))
    rows, ts = [], []
    for d, bars in zip(dates, days):
        for t, bar in zip(TIMES, bars):
            rows.append(bar)
            ts.append(f"{d.date()} {t}:00")
    a = np.array(rows, float)
    first = np.arange(len(days)) * 4
    sd = SimpleNamespace(
        sym="X",
        o=a[:, 0],
        h=a[:, 1],
        l=a[:, 2],
        c=a[:, 3],
        ts=np.array(ts),
        day_first=first,
        day_last=first + 3,
        dates=dates,
        n_days=len(days),
    )
    sd.dh = np.array([a[i : i + 4, 1].max() for i in first])
    sd.dl = np.array([a[i : i + 4, 2].min() for i in first])
    sd.dc = a[first + 3, 3]
    sd.atr = np.full(len(days), 2.0)
    return sd


FLAT = ((100, 100.5, 99.5, 100),) * 4


def day(*bars):
    return tuple(bars) + (FLAT[0],) * (4 - len(bars))


def test_bracket_stop_fills_at_the_level_inside_a_bar():
    sd = symdata([FLAT, day((100, 100.5, 96, 97)), FLAT])
    assert sim._walk_bracket(sd, 1, 1, 97.0, 105.0, 5) == (1, 4, 97.0, "sl")


def test_bracket_gap_through_the_stop_fills_at_the_open():
    sd = symdata([FLAT, day((95, 95.5, 94, 95))])
    assert sim._walk_bracket(sd, 1, 1, 97.0, 105.0, 5) == (1, 4, 95.0, "sl")


def test_bracket_stop_wins_a_same_bar_tie():
    sd = symdata([day((100, 106, 96, 100))])
    assert sim._walk_bracket(sd, 0, 1, 97.0, 105.0, 5)[3] == "sl"


def test_bracket_takes_the_target_on_a_later_day():
    sd = symdata([FLAT, FLAT, day(FLAT[0], (100, 105.5, 99.8, 105))])
    assert sim._walk_bracket(sd, 0, 1, 97.0, 105.0, 5) == (2, 9, 105.0, "tp")


def test_bracket_short_mirror():
    sd = symdata([day((100, 100.2, 94, 95))])
    assert sim._walk_bracket(sd, 0, -1, 103.0, 95.0, 5) == (0, 0, 95.0, "tp")


def test_bracket_timeout_exits_at_the_last_minute_close():
    days = [FLAT] * 3
    days[2] = day(FLAT[0], FLAT[0], FLAT[0], (100, 100.4, 99.6, 100.3))
    sd = symdata(days)
    xday, xb, px, reason = sim._walk_bracket(sd, 0, 1, 90.0, 110.0, 2)
    assert (xday, px, reason) == (2, 100.3, "eod")
    assert sd.ts[xb].endswith("15:29:00")  # labelled at the bar it filled on


def test_timed_out_trade_reports_the_close_as_its_exit_time():
    sd = symdata([FLAT] * 6)
    (t,) = sim.run_stream(sd, [0], ("brk", 20.0, 20.0, 2), 1)
    assert t[6] == "eod"
    assert t[3] == f"{sd.dates[3].date()} 15:29:00"


def test_chandelier_timeout_is_labelled_at_the_close_too():
    sd = symdata([FLAT] * 3)
    xday, xb, px, reason = sim._walk_chandelier(sd, 0, 1, 2)
    assert reason == "eod"
    assert sd.ts[xb].endswith("15:29:00")


def test_chandelier_anchors_on_the_entry_open_and_ratchets_up():
    days = [FLAT, FLAT, day((104, 110, 104, 109)), day((109, 109.5, 103.9, 104))]
    sd = symdata(days)
    # Entry day 1: level 100 - 3*2 = 94. Day 3 uses the high through day 2,
    # 110, so the level is 104 and the 103.9 low trips it.
    assert sim._walk_chandelier(sd, 1, 1, 5) == (3, 12, 104.0, "trail")


def test_chandelier_is_inactive_while_atr_is_undefined():
    sd = symdata([FLAT, day((100, 100.5, 50, 60)), FLAT])
    sd.atr = np.full(3, np.nan)
    assert sim._walk_chandelier(sd, 1, 1, 1)[3] == "eod"


def test_run_stream_fixed_holds_and_one_position_at_a_time():
    sd = symdata([FLAT] * 8)
    sd.o[sd.day_first[2]] = 101.0  # o1 exit after the day-0 signal
    trades = sim.run_stream(sd, [0, 1, 2, 4], "o1", 1)
    entries = [t[2][:10] for t in trades]
    exits = [t[3][:10] for t in trades]
    assert entries == [str(sd.dates[1].date()), str(sd.dates[3].date()), str(sd.dates[5].date())]
    assert exits[0] == str(sd.dates[2].date())
    sym, d, _, _, entry, exit_px, reason, gross0, hold, gross, costs = trades[0]
    assert reason == "o1" and hold == 1
    assert entry == pytest.approx(100 * (1 + SLIP))
    assert exit_px == pytest.approx(101 * (1 - SLIP))
    assert gross0 == pytest.approx(100.0)  # +1% raw move in bps
    assert gross == pytest.approx((exit_px - entry) * sim.NOTIONAL / entry)
    assert costs > 0


@pytest.mark.parametrize(("spec", "hold"), [("o3", 3), (("hold", 2), 2)])
def test_run_stream_hold_lengths(spec, hold):
    sd = symdata([FLAT] * 8)
    (t, *_) = sim.run_stream(sd, [0], spec, 1)
    assert t[8] == hold


def test_run_stream_skips_signals_without_room():
    sd = symdata([FLAT] * 3)
    assert sim.run_stream(sd, [2], "o1", 1) == []
    assert sim.run_stream(sd, [1], "o3", 1) == []


def test_run_stream_bracket_and_unknown_spec():
    sd = symdata([FLAT, FLAT, day((100, 100.5, 97, 97.5))])
    (t,) = sim.run_stream(sd, [0], ("brk", 2.0, 4.0, 5), 1)
    assert t[6] == "sl" and t[5] == pytest.approx(98.0 * (1 - SLIP))
    with pytest.raises(ValueError):
        sim.run_stream(sd, [0], "nope", 1)


def rows(*spec):
    out = []
    for sym, when, nb in spec:
        out.append(
            {
                "sym": sym,
                "entry_time": when,
                "net_bps": nb,
                "gross0_bps": nb + 10,
                "reason": "o1",
                "hold_days": 1,
            }
        )
    return out


def test_stats_gates_and_drop_top_ten():
    r = rows(
        ("A", "2022-01-03", 50.0),
        ("B", "2022-02-03", -10.0),
        ("C", "2023-01-03", 30.0),
        ("D", "2024-01-03", 20.0),
    ) + rows(*[(f"S{i}", "2024-06-03", 1.0) for i in range(10)])
    st = sim.stats(r, nw_lag=1)
    assert st["n"] == 14
    assert st["pf"] == pytest.approx(round(110 / 10, 2))
    assert st["per_year"]["2022"]["net"] == 20.0
    assert st["gate_every_is_year_pos"] is True
    assert len(st["drop_top10_syms"]) == 10
    assert st["drop_top10_net"] is not None
    assert st["exit_mix"] == {"o1": 100.0}
    assert "nw_t_lagH_on_date_means" in st
    assert sim.stats([]) == {"n": 0}


def test_stats_fails_the_gate_on_a_losing_year():
    st = sim.stats(rows(("A", "2022-01-03", 5.0), ("B", "2023-01-03", -5.0)))
    assert st["n_pos_is_years"] == 1
    assert st["gate_pass"] is False
