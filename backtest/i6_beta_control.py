"""I6 beta control -- is the +16..18bps/trade edge just NSE overnight drift?

I6 buys stock futures on a 15m structure signal during 10:00-14:30 and exits
at the NEXT DAY'S OPEN, long only. RESEARCH-LOG s2/s5e both found a generic
overnight-continuation edge on this universe, so I6's edge could just be
"long overnight, on liquid names" repackaged as a signal. Four control arms,
same data/cost/slip machinery as the strategy itself, isolate the entry
TIMING as the only free variable:

  1. NAIVE-ALL      every pit-top-100 (sym, day), buy the day's LAST 15m bar
                     close, sell next session's open. Raw universe drift.
  2. NAIVE-MATCHED  same, but only on the (sym, date) pairs I6 actually
                     traded -- identical day/symbol mix, only entry timing
                     (15:15 close vs I6's 10:00-14:30 signal bar) differs.
  3. I6 ITSELF       net_bps read straight out of the trade dump, unmodified.
  4. NAIVE-RANDOM-DAY  NAIVE-MATCHED with each trade's date swapped for a
                     random OTHER session of the SAME symbol (same count per
                     symbol) -- tests whether the drift is concentrated on
                     I6's actual signal days or is symbol-generic.

Costs/slip: engine.costs.futures_rt (same route smc_bt/ict_capital use) +
i6_costs.slip_bps on the same PIT liquidity rank/tier table i6_bt itself was
priced with. NOTIONAL=100_000, exactly smc_bt's convention, so net_bps here
is directly comparable to the dumped I6 net_bps.

  ./i6_beta_control.py            # full report
  ./i6_beta_control.py --demo     # self-check only, no data load
"""
import argparse
import gzip
import json
import os
import sys
from collections import Counter
from datetime import date as ddate
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import load_1m, resample                      # noqa: E402
from engine.costs import route                                  # noqa: E402
from i6_costs import slip_bps, pit_ranks, TIERS, TIERS_CASH     # noqa: E402
from smc_bt import OOS_START, NOTIONAL, stats, split            # noqa: E402

FUT = route("futures")["fn"]
RESULTS = Path(__file__).resolve().parent / "results"
I6_TRADES_FILE = RESULTS / "i6_pit100_trades.json.gz"
I6_ARM = "baseline"

TOP_N = 100
YEARS = ["2022", "2023", "2024", "2025", "2026"]
DATE_LO = ddate(2022, 1, 1)
DATE_HI = ddate(2026, 7, 31)
SEED = 42            # fixed seed for NAIVE-RANDOM-DAY resampling
N_RESAMPLES = 20


# ---------------------------------------------------------------- pricing
def price_trade(raw_entry, raw_exit, rank, tiers=TIERS):
    """Long-only entry/exit slip + futures_rt costs, exactly smc_bt.simulate's
    convention (entry = raw*(1+s), exit = raw*(1-s), qty = NOTIONAL/entry,
    net_bps = net/NOTIONAL*1e4) so results are bp-for-bp comparable to the I6
    dump. `rank` selects the per-side slip tier the same way i6_costs.reprice
    does for the real strategy."""
    bps = slip_bps(rank, raw_entry, tiers)
    s = bps * 1e-4
    entry_px = raw_entry * (1 + s)
    exit_px = raw_exit * (1 - s)
    qty = NOTIONAL / entry_px
    gross = (exit_px - entry_px) * qty
    costs = FUT(entry_px * qty, exit_px * qty)
    net = gross - costs
    return dict(entry=entry_px, exit=exit_px, gross=gross, costs=costs, net=net,
                net_bps=net / NOTIONAL * 1e4, gross_bps=gross / NOTIONAL * 1e4,
                rank=rank, slip_bp=round(bps, 2))


# ---------------------------------------------------------------- data plumbing
def build_day_table(df):
    """15m, session-filtered (09:15-15:25 keep) resample -> {date: rec}.
    rec['last_close']/['last_ts'] is the LAST complete 15m bar of the day
    (labeled 15:15, covers 15:15:00-15:29:59 -- the final regular bucket
    before the 15:30 close); rec['first_open']/['first_ts'] is the day's
    09:15 bar open."""
    r = resample(df, 15, session_filter=True)
    if r.empty:
        return {}
    r = r.assign(date=r["datetime"].dt.date)
    out = {}
    for d, g in r.groupby("date"):
        out[d] = dict(last_close=float(g["close"].iloc[-1]), last_ts=g["datetime"].iloc[-1],
                      first_open=float(g["open"].iloc[0]), first_ts=g["datetime"].iloc[0])
    return out


def next_day_map(day_table, lo=DATE_LO, hi=DATE_HI):
    """{date: trade-rec} for every date in day_table with lo<=date<=hi AND a
    NEXT session present in this symbol's OWN data (no lookahead: if the
    symbol has no later session in its archive, or that session falls after
    the loaded window, the observation is dropped, never skipped-ahead)."""
    dates = sorted(day_table)
    out = {}
    for i, d in enumerate(dates):
        if not (lo <= d <= hi) or i + 1 >= len(dates):
            continue
        nd = dates[i + 1]
        cur, nxt = day_table[d], day_table[nd]
        out[d] = dict(entry_ts=cur["last_ts"], entry_px=cur["last_close"],
                      exit_date=nd, exit_ts=nxt["first_ts"], exit_px=nxt["first_open"])
    return out


def load_day_tables(symbols):
    day_raw, day_next = {}, {}
    for s in sorted(symbols):
        df = load_1m(s, ca_adjust=True, muhurat_filter=True, cache=True)
        dt = build_day_table(df)
        day_raw[s] = {d: rec for d, rec in dt.items() if DATE_LO <= d <= DATE_HI}
        day_next[s] = next_day_map(dt)
    return day_raw, day_next


# ---------------------------------------------------------------- arm builders
def build_naive_all(ranks, day_raw, day_next):
    trades, dropped = [], 0
    for year in YEARS:
        top = {s for s, rk in ranks.get(year, {}).items() if rk < TOP_N}
        for s in sorted(top):
            if s not in day_raw:
                continue
            nd = day_next.get(s, {})
            for d, rec in day_raw[s].items():
                if str(d.year) != year:
                    continue
                if d not in nd:
                    dropped += 1          # last session in this symbol's archive: no next open
                    continue
                t = nd[d]
                pr = price_trade(t["entry_px"], t["exit_px"], ranks[year][s])
                trades.append(dict(sym=s, dir=1, entry_time=str(t["entry_ts"]),
                                   exit_time=str(t["exit_ts"]), **pr))
    return trades, dropped


def build_naive_matched(i6_trades, ranks, day_raw, day_next):
    matched, matched_i6, reasons = [], [], Counter()
    for t in i6_trades:
        s = t["sym"]
        d = pd.Timestamp(t["entry_time"]).date()
        year = t["entry_time"][:4]
        if s not in day_raw:
            reasons["no_symbol_data"] += 1
            continue
        if d not in day_raw[s]:
            reasons["no_entry_session"] += 1
            continue
        nd = day_next.get(s, {})
        if d not in nd:
            reasons["no_next_session"] += 1
            continue
        rk = ranks.get(year, {}).get(s)
        if rk is None:
            reasons["no_pit_rank"] += 1
            continue
        rec = nd[d]
        pr = price_trade(rec["entry_px"], rec["exit_px"], rk)
        matched.append(dict(sym=s, dir=1, entry_time=str(rec["entry_ts"]),
                            exit_time=str(rec["exit_ts"]), **pr))
        matched_i6.append(t)
    return matched, matched_i6, reasons


def build_naive_random_day(matched, day_next, seed=SEED, n_resamples=N_RESAMPLES):
    """Same (symbol, count) mix as `matched`, each trade's date swapped for a
    random OTHER session of the same symbol. The sampling pool for symbol s
    is day_next[s]'s own keys, i.e. only dates that (like every other arm
    here) already have a verified next session in that symbol's own archive
    -- so this stays no-lookahead-safe by construction, no retry loop needed.
    Cost/slip is held at the ORIGINAL matched trade's rank/tier: this arm
    isolates whether the CALENDAR DAY matters, not liquidity drift across
    years, so only the raw entry/exit price pair is randomized."""
    pools = {m["sym"]: sorted(day_next[m["sym"]].keys()) for m in matched}
    rng = np.random.default_rng(seed)
    resamples = []
    for _ in range(n_resamples):
        run = []
        for m in matched:
            s, orig = m["sym"], pd.Timestamp(m["entry_time"]).date()
            pool = [d for d in pools[s] if d != orig] or pools[s]
            d = pool[rng.integers(len(pool))]
            t = day_next[s][d]
            pr = price_trade(t["entry_px"], t["exit_px"], m["rank"])
            run.append(dict(sym=s, dir=1, entry_time=str(t["entry_ts"]),
                            exit_time=str(t["exit_ts"]), **pr))
        resamples.append(run)
    return resamples


# ---------------------------------------------------------------- reporting
def report_arm(name, trades):
    is_t, oos_t = split(trades)
    return dict(name=name, ALL=stats(trades), IS=stats(is_t), OOS=stats(oos_t))


def print_report(rep):
    print(f"\n=== {rep['name']} ===")
    a = rep["ALL"]
    print(f"  ALL: n={a.get('n')} net_bps={a.get('net_bps')} t={a.get('tstat')}")
    for split_name in ("IS", "OOS"):
        s = rep[split_name]
        print(f"  {split_name}: n={s.get('n')} net_bps={s.get('net_bps')} t={s.get('tstat')}")
        for y, py in s.get("per_year", {}).items():
            print(f"      {y}: n={py['n']:4d} net_bps={py['net']:+7.1f}")


def paired_ttest(diffs):
    arr = np.array(diffs, dtype=float)
    n = len(arr)
    if n < 2:
        return dict(n=n, mean=float(arr.mean()) if n else None, t=None)
    t = arr.mean() / (arr.std(ddof=1) / np.sqrt(n))
    return dict(n=n, mean=float(arr.mean()), t=float(t))


# ---------------------------------------------------------------- self-check
def _self_check():
    # (a) hand-built 2-day synthetic 1m series -> exact expected gross bps.
    #     Day 1: flat at 100 all day, last (15:15) bar close = 100.
    #     Day 2: opens at 102 -> naive gross return = 102/100 - 1 = 2.0%.
    ts1 = pd.date_range("2026-01-05 09:15", "2026-01-05 15:29", freq="1min")
    ts2 = pd.date_range("2026-01-06 09:15", "2026-01-06 15:29", freq="1min")
    df = pd.DataFrame({
        "datetime": list(ts1) + list(ts2),
        "open": [100.0] * len(ts1) + [102.0] + [102.5] * (len(ts2) - 1),
        "high": [100.0] * len(ts1) + [102.5] * len(ts2),
        "low": [100.0] * len(ts1) + [102.0] * len(ts2),
        "close": [100.0] * len(ts1) + [102.5] * len(ts2),
        "volume": [1000] * (len(ts1) + len(ts2)),
    })
    dt = build_day_table(df)
    d1, d2 = ddate(2026, 1, 5), ddate(2026, 1, 6)
    assert set(dt) == {d1, d2}
    assert dt[d1]["last_close"] == 100.0 and dt[d1]["last_ts"].time() == pd.Timestamp("15:15").time()
    assert dt[d2]["first_open"] == 102.0
    nd = next_day_map(dt, ddate(2026, 1, 1), ddate(2026, 12, 31))
    assert set(nd) == {d1}, "day 2 has no successor in this 2-day series -- must be absent, not d1 pointing past it"
    assert nd[d1]["exit_date"] == d2 and nd[d1]["exit_date"] > d1     # (b) next-day never <= entry day
    pr = price_trade(dt[d1]["last_close"], dt[d2]["first_open"], rank=0)
    raw_move_bps = (dt[d2]["first_open"] / dt[d1]["last_close"] - 1) * 1e4
    assert abs(raw_move_bps - 200.0) < 1e-9                         # 100 -> 102 is exactly 200bps raw
    s0 = slip_bps(0, dt[d1]["last_close"]) * 1e-4                   # rank 0 -> best (4bp) tier, both sides
    exp_entry = dt[d1]["last_close"] * (1 + s0)
    exp_exit = dt[d2]["first_open"] * (1 - s0)
    expected_gross_bps = (exp_exit / exp_entry - 1) * 1e4
    assert abs(pr["gross_bps"] - expected_gross_bps) < 1e-6, (pr["gross_bps"], expected_gross_bps)
    assert pr["gross_bps"] < raw_move_bps, "per-side slip must shave the raw price move"
    assert pr["net_bps"] < pr["gross_bps"], "costs on top of slip must eat further into gross"

    # (b) next-day-open lookup, general property: on a longer random-ish
    # synthetic archive with a gap (simulated holiday), next-session date is
    # always strictly after the entry date, and skips the gap correctly
    # rather than inventing a date.
    days = [ddate(2026, 2, 2), ddate(2026, 2, 3), ddate(2026, 2, 6),  # 4,5 = weekend gap
            ddate(2026, 2, 9)]                                         # 7,8 = another gap
    day_table2 = {d: dict(last_close=100.0 + i, last_ts=pd.Timestamp(d) + pd.Timedelta("15h15min"),
                          first_open=100.0 + i, first_ts=pd.Timestamp(d) + pd.Timedelta("9h15min"))
                 for i, d in enumerate(days)}
    nd2 = next_day_map(day_table2, days[0], days[-1])
    assert nd2[days[0]]["exit_date"] == days[1]
    assert nd2[days[1]]["exit_date"] == days[2]          # jumps the weekend gap, doesn't invent Feb 4/5
    assert days[2] not in nd2 or nd2[days[2]]["exit_date"] == days[3]
    assert days[-1] not in nd2, "last day in range must be dropped (no next session), not looked ahead"
    for d, rec in nd2.items():
        assert rec["exit_date"] > d

    # slip_bps sanity (reuses i6_costs's own contract -- futures TIERS)
    assert slip_bps(0, 1000.0) == 4.0 and slip_bps(120, 1000.0) == 11.0
    print("i6_beta_control self-check OK")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="self-check only, no data load")
    a = ap.parse_args()
    _self_check()
    if a.demo:
        return

    print("loading I6 trade dump + PIT ranks...")
    i6_trades = json.load(gzip.open(I6_TRADES_FILE, "rt"))[I6_ARM]
    ranks = pit_ranks()

    universe_syms = {s for y in YEARS for s, rk in ranks.get(y, {}).items() if rk < TOP_N}
    universe_syms |= {t["sym"] for t in i6_trades}
    print(f"loading 1m data + building day tables for {len(universe_syms)} symbols...")
    day_raw, day_next = load_day_tables(universe_syms)
    for d in day_next.values():
        for d0, rec in d.items():
            assert rec["exit_date"] > d0     # self-check (b), repeated on real data

    naive_all, naive_all_dropped = build_naive_all(ranks, day_raw, day_next)
    matched, matched_i6, drop_reasons = build_naive_matched(i6_trades, ranks, day_raw, day_next)
    resamples = build_naive_random_day(matched, day_next)

    print("\n" + "=" * 70)
    print("ARM 1/2/3 REPORTS")
    print_report(report_arm("NAIVE-ALL", naive_all))
    print_report(report_arm("NAIVE-MATCHED", matched))
    print_report(report_arm("I6 (as dumped, full pit100 population)", i6_trades))
    print_report(report_arm("I6 (subset paired with NAIVE-MATCHED)", matched_i6))

    print(f"\n=== NAIVE-RANDOM-DAY (seed={SEED}, {N_RESAMPLES} resamples) ===")
    means = [float(np.mean([t["net_bps"] for t in r])) if r else float("nan") for r in resamples]
    means = [m for m in means if m == m]
    lo5, hi95 = np.percentile(means, [5, 95])
    print(f"  mean of {len(means)} resample-means: {np.mean(means):+.2f} bps "
         f"(5th={lo5:+.2f}, 95th={hi95:+.2f})")
    pooled = [t for r in resamples for t in r]
    print_report(report_arm("NAIVE-RANDOM-DAY (pooled across resamples)", pooled))

    print("\n" + "=" * 70)
    print("PAIRED I6-minus-NAIVE-MATCHED (same sym+date pairs)")
    is_pairs, oos_pairs = [], []
    for i6t, nmt in zip(matched_i6, matched):
        diff = i6t["net_bps"] - nmt["net_bps"]
        (is_pairs if i6t["entry_time"] < OOS_START else oos_pairs).append(diff)
    for label, diffs in (("IS", is_pairs), ("OOS", oos_pairs)):
        r = paired_ttest(diffs)
        print(f"  {label}: n={r['n']} mean_diff={r['mean']:+.2f} bps t={r['t']}")

    print("\n" + "=" * 70)
    print("DROPS")
    print(f"  NAIVE-ALL: {naive_all_dropped} (sym,date) candidates dropped -- no next "
         f"session in that symbol's own archive within [{DATE_LO}, {DATE_HI}]")
    print(f"  NAIVE-MATCHED: {sum(drop_reasons.values())} of {len(i6_trades)} I6 trades dropped: "
         f"{dict(drop_reasons)}")
    print(f"\nEntry bar used for naive arms: the LAST complete 15m session bar each day "
         f"(resample(df,15,session_filter=True) label 'left' -> 15:15-15:29:59, i.e. the "
         f"final regular bucket before the 15:30 close), its CLOSE price. Exit: the next "
         f"session's first 15m bar (09:15) OPEN, in that symbol's own archive.")


if __name__ == "__main__":
    main()
