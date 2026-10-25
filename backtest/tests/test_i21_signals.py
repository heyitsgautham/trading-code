"""I21 stock-futures event families (i21_signals.py): A (price + OI build-up),
B (delivery spike), C (momentum ranking), the eligibility gate and the null.

Run from the repo root: `uv run pytest backtest/tests/test_i21_signals.py`
"""

import i21_signals as sig
import numpy as np
import pandas as pd
import pytest


def dailies(n=30, syms=("AAA", "BBB"), listed="2024-01-01"):
    dates = pd.bdate_range("2024-01-01", periods=n)
    rows = []
    for j, s in enumerate(syms):
        for k, d in enumerate(dates):
            rows.append(
                {
                    "date": d,
                    "sym": s,
                    "c": 100.0 + j,
                    "oi": 1000.0,
                    "chg_oi": 10.0 + k % 3,
                    "deliv": 40.0 + (k % 5),
                    "first_fut": pd.Timestamp(listed),
                }
            )
    return pd.DataFrame(rows)


def keys(events, k):
    return [(str(d.date()), s) for d, s in zip(events[k]["sig_date"], events[k]["sym"])]


def test_family_a_needs_the_price_jump_and_the_oi_build_up():
    df = dailies()
    day = df["date"] == df["date"].iloc[25]
    aaa = day & (df["sym"] == "AAA")
    df.loc[aaa, "c"] = 102.5  # +2.5%
    df.loc[aaa, "chg_oi"] = 120.0  # +12% of yesterday's OI
    bbb = day & (df["sym"] == "BBB")
    df.loc[bbb, "c"] = 103.5  # price jump without OI
    ev = sig.gen_events_a(df)
    hit = [(str(df["date"].iloc[25].date()), "AAA")]
    assert keys(ev, "A_ret2_oi10") == hit
    assert keys(ev, "A_ret2_oi5") == hit
    assert keys(ev, "A_ret3_oi10") == []  # 2.5% < 3%
    assert keys(ev, "A_ret2_oi20") == []  # 12% < 20%
    assert keys(ev, "A_ret2_z20") == hit  # 12% is far above the ~1% baseline


def test_family_a_respects_the_futures_listing_date():
    df = dailies(listed="2024-03-01")
    day = df["date"] == df["date"].iloc[25]
    df.loc[day, "c"] = 104.0
    df.loc[day, "chg_oi"] = 300.0
    assert all(len(v) == 0 for v in sig.gen_events_a(df).values())


def test_family_b_fires_on_a_delivery_spike_above_the_floor():
    df = dailies()
    day = df["date"] == df["date"].iloc[25]
    df.loc[day & (df["sym"] == "AAA"), "deliv"] = 75.0
    df.loc[day & (df["sym"] == "AAA"), "c"] = 99.0  # down day
    df.loc[day & (df["sym"] == "BBB"), "deliv"] = 58.0  # spike, but under the 60 floor
    df.loc[day & (df["sym"] == "BBB"), "c"] = 102.0
    ev = sig.gen_events_b(df)
    d = str(df["date"].iloc[25].date())
    assert keys(ev, "B_w40_f70") == [(d, "AAA")]
    assert keys(ev, "B_w40_f55") == [(d, "AAA"), (d, "BBB")]
    assert keys(ev, "B_w40_f55_r0") == [(d, "BBB")]  # the return gate drops the down day


def test_eligibility_needs_a_pit_rank_and_a_futures_listing():
    df = dailies(n=3)
    df.loc[df["sym"] == "BBB", "first_fut"] = pd.Timestamp("2024-01-02")
    pit = {"2024": {"AAA": 3, "BBB": 10}}
    el = sig.eligible_by_date(df, pit)
    d0, d1 = df["date"].iloc[0], df["date"].iloc[1]
    assert el[d0] == ["AAA"]
    assert el[d1] == ["AAA", "BBB"]
    assert sig.eligible_by_date(df, {"2024": {"AAA": sig.MAXRANK}}) == {}


def test_family_c_ranks_skip_a_week_momentum_and_fires_on_entry():
    dates = pd.bdate_range("2024-01-01", periods=90)
    rows = []
    for j, s in enumerate([f"S{i:02d}" for i in range(12)]):
        px = 100 * np.exp(np.linspace(0, 0.01 * (j + 1), len(dates)))
        for d, p in zip(dates, px):
            rows.append({"date": d, "sym": s, "c": p, "first_fut": dates[0]})
    df = pd.DataFrame(rows)
    pit = {"2024": {f"S{i:02d}": i for i in range(12)}}
    ev = sig.gen_events_c(df, pit)
    top = ev[f"C_L21_t10_H{sig.C_H[0]}_month"]
    assert set(top["sym"]) == {f"S{i:02d}" for i in range(2, 12)}  # the ten strongest
    dec = ev[f"C_L21_dec_H{sig.C_H[0]}_set"]
    assert set(dec["sym"]) == {"S10", "S11"}  # ceil(10% of 12) = 2 names
    assert len(dec) == 2  # each fires once, on entering the set


def test_random_null_keeps_dates_and_redraws_symbols():
    ev = pd.DataFrame({"sig_date": [1, 1, 2, 3], "sym": ["A", "A", "B", "C"]})
    elig = {1: ["A", "B", "C"], 2: ["B"], 3: []}
    out = sig.random_null_events(ev, elig, "cellX")
    assert out["sig_date"].tolist() == [1, 1, 2]  # date 3 has no eligible names
    assert out.loc[out["sig_date"] == 2, "sym"].tolist() == ["B"]
    again = sig.random_null_events(ev, elig, "cellX")
    pd.testing.assert_frame_equal(out, again)


def test_exit_keys_and_c_exits():
    assert sig.ex_key("o1") == "o1"
    assert sig.ex_key(("brk", 2, 3, 10)) == "brk23"
    assert sig.ex_key(("hold", 5)) == "h5"
    with pytest.raises(ValueError):
        sig.ex_key(("chl", 1))
    assert sig.c_exits(21) == [("hold", 21), ("brk", 2, 3, 21)]


def test_wilder_atr_seeds_from_the_first_true_range():
    h = np.array([10.0, 11.0, 12.0])
    l = np.array([9.0, 10.0, 10.5])
    c = np.array([9.5, 10.8, 11.0])
    a = sig._wilder_atr(h, l, c, 2)
    assert a[0] == 1.0
    assert a[1] == pytest.approx(0.5 * 1.0 + 0.5 * 1.5)
