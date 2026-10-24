"""Inverse fair value gap (IFVG), standalone, both sides, TP/SL exit.

Plan: ksi-plans/ifvg.md. Same 3-bar imbalance as an ordinary FVG, but traded
in the OPPOSITE direction once a later closed bar's BODY closes fully through
the gap's far edge (the gap "fails"). No CHoCH filter, no MTF tap.

RESEARCH-LOG §12's `ab001` found this trigger has standalone positive
expectancy under a fixed next-day-open clock exit, long only. This script
tests it fresh: both sides, and both a clock exit and the plan's TP/SL exit,
so the §15 "does TP/SL kill the clock-exit edge" question gets a number.

Stages
------
--stage cheapest   Reproduce ab001 directly: gross forward return + a
                    market-relative cross-sectional check, IS-only, liquid-50
                    nse_stock, long/short separate, no cost model. Kill-check.
--stage is         Full IS sweep, every market, both exit styles, using the
                    shared i25 scoring/gate harness.
--stage oos        ONE read of the IS-selected winning cell(s) on OOS.

    python3 ifvg_bt.py --stage cheapest
    python3 ifvg_bt.py --stage is --market nse_stock
    python3 ifvg_bt.py --stage oos --market nse_stock --cell <key>
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))
import i25_costs as C  # noqa: E402, F401  (combinations_bt reads ifvg.C)
import i25_data as D  # noqa: E402
import i25_engine as E  # noqa: E402, F401  (combinations_bt reads ifvg.E)
import i25_run as R  # noqa: E402

from ifvg_core import (  # noqa: F401  (moved out, re-exported for importers)
    RESULTS,
    SPLITS,
    _fwd_signal,
    _one,
    _universe_index,
    find_inversions,
    liquid50,
    run_symbol_ifvg,
)
from ifvg_studies import (  # noqa: F401  (moved out, re-exported for importers)
    beta_neutral_alpha,
    candidate_trades,
    cheapest_first_test,
    disaster_stop_curve,
    horizon_curve,
)

# ---------------------------------------------------------------- IS / OOS sweep

BASE = dict(min_gap_atr=0.10, max_age=20, confirm_depth=0.0, stop_buf=0.20, max_hold=120)

CLOCK_HOLD = {"nse_stock": 26, "nse_index": 26, "crypto": 96, "fx": 96}  # bars, ~1 session/day

def build_grid(market):
    ch = CLOCK_HOLD[market]
    cells = {}
    for mg in (0.10, 0.25):
        for ma in (10, 20):
            for cd in (0.0, 0.25):
                for sb in (0.15, 0.30):
                    base = dict(min_gap_atr=mg, max_age=ma, confirm_depth=cd, stop_buf=sb)
                    # (a) clock/time exit -- same stop, no TP, forced flatten at CLOCK_HOLD
                    cells[f"clock|g{mg}|a{ma}|c{cd}|s{sb}"] = dict(
                        base, target="time", max_hold=ch)
                    # (b) TP/SL exit -- the plan's proposal, R in {1,2}
                    for rr in (1.0, 2.0):
                        cells[f"tpsl_rr{rr}|g{mg}|a{ma}|c{cd}|s{sb}"] = dict(
                            base, target=str(rr), max_hold=max(ch, 240))
    return cells


def run_sweep(market, split, syms=None, cells=None, tf=15, out_name=None):
    start, end = SPLITS[split]
    syms = syms or D.symbols(market)
    cells = cells if cells is not None else build_grid(market)
    print(f"[sweep] {market} {split} tf={tf}m {start}..{end} syms={len(syms)} "
          f"cells={len(cells)}", flush=True)
    res = Parallel(n_jobs=8, verbose=5)(
        delayed(_one)(market, s, cells, start, end, tf) for s in syms)
    errs = [r["__err__"] for r in res if "__err__" in r]
    if errs:
        print(f"[sweep] {len(errs)} load failures, first 3: {errs[:3]}", flush=True)
    out_cells = {}
    for k in cells:
        parts = [r[k] for r in res if k in r]
        if not parts:
            continue
        df = pd.concat(parts, ignore_index=True)
        s = R.score(df, market)
        ok, g = R.gate(s, market)
        s["gate"], s["gate_passed"] = g, ok
        out_cells[k] = s
    rank = sorted(out_cells.items(), key=lambda kv: -kv[1]["t"])
    print(f"\n{'cell':40s} {'n':>7s} {'net':>8s} {'t':>6s} {'gross':>8s} "
          f"{'stress':>8s} {'PF':>6s} {'win':>6s} tp/sl/tm    gate")
    for k, s in rank[:25]:
        m = s["exit_mix"]
        print(f"{k:40s} {s['n']:7d} {s['net_bps']:8.2f} {s['t']:6.2f} "
              f"{s['gross_bps']:8.2f} {s['net_stress_bps']:8.2f} {s['pf']:6.2f} "
              f"{s['win']:6.2%} {m['tp']:.2f}/{m['sl']:.2f}/{m['time']:.2f}  "
              f"{'PASS' if s['gate_passed'] else ''}")
    p = os.path.join(RESULTS, f"ifvg_{out_name or (market + '_' + split)}.json")
    json.dump(dict(meta=dict(market=market, split=split, tf=tf, start=start, end=end,
                             n_syms=len(syms), n_cells=len(cells), load_errors=errs[:20]),
                   cells=out_cells), open(p, "w"), indent=1, default=str)
    print(f"[sweep] wrote {p}", flush=True)
    return out_cells


# ---------------------------------------------------------------- beta-neutral check

def beta_neutral_check(market, split, syms, cfg, tf=15):
    """Net each trade of the equal-weight universe move over ITS OWN hold window."""
    start, end = SPLITS[split]
    idx = _universe_index(market, syms, start, end, tf)
    parts = []
    for s in syms:
        b = D.load(market, s, tf=tf)
        b = b.slice(start, end)
        if b is None or len(b) < 500:
            continue
        t = run_symbol_ifvg(b, cfg)
        if t is None or len(t["bps"]) == 0:
            continue
        dt_ent = pd.DatetimeIndex(b.dt[t["ent_i"]])
        dt_exi = pd.DatetimeIndex(b.dt[t["ex_i"]])
        lvl_e = idx.reindex(dt_ent, method="ffill").to_numpy()
        lvl_x = idx.reindex(dt_exi, method="ffill").to_numpy()
        mkt_ret_bps = (lvl_x / lvl_e - 1.0) * 1e4
        alpha = t["bps"] - t["dirn"] * mkt_ret_bps
        parts.append(pd.DataFrame(dict(sym=s, alpha=alpha, gross=t["bps"])))
    if not parts:
        return None
    df = pd.concat(parts, ignore_index=True)
    a = df.alpha.to_numpy()
    a = a[np.isfinite(a)]
    t = float(np.mean(a) / (np.std(a, ddof=1) / np.sqrt(len(a)))) if len(a) > 2 else 0.0
    return dict(n=len(a), alpha_bps=round(float(np.mean(a)), 3), t=round(t, 2))


# ---------------------------------------------------------------- self-check

def _demo():
    """Minimal assert-based self-check on synthetic bars: a manufactured
    bullish gap that gets inverted downward must be detected with trade_dir=-1."""
    n = 40
    dt = np.datetime64("2022-01-01") + np.arange(n).astype("timedelta64[m]")
    o = np.full(n, 100.0)
    h = np.full(n, 100.5)
    l = np.full(n, 99.5)
    c = np.full(n, 100.0)
    # bar 5: low jumps up (start of bullish gap): bar5.low(107) > bar3.high(101)
    h[3], l[3], c[3], o[3] = 101.0, 100.5, 100.8, 100.6
    h[5], l[5], c[5], o[5] = 108.0, 107.0, 107.5, 107.2
    # bars 6..9 drift, then bar 10's body closes fully below far edge (bot=101.0)
    for i in range(6, 10):
        h[i], l[i], o[i], c[i] = 104.0, 102.0, 103.5, 102.5
    h[10], l[10], o[10], c[10] = 100.5, 98.0, 100.0, 98.5   # body [98.5,100.0] < 101.0
    atr = np.full(n, 1.0)

    class B:
        def __len__(self):
            return len(self.c)
    b = B()
    b.h, b.l, b.o, b.c, b.atr, b.dt = h, l, o, c, atr, dt
    b.sym = "TEST"
    b.sess = np.zeros(n, np.int64)
    b.sess_end = np.zeros(n, bool)
    b.sess_end[-1] = True

    gap_i, trade_dir, trig_j, far, near, gap_atr = find_inversions(b, 0.5, 10, 0.0)
    assert len(gap_i) >= 1, "expected at least one bullish gap"
    assert trade_dir[0] == -1, f"bullish gap inversion must trade short, got {trade_dir[0]}"
    assert trig_j[0] == 10, f"expected trigger at bar 10, got {trig_j[0]}"
    print("ifvg_bt _demo ok:", dict(gap_i=int(gap_i[0]), trade_dir=int(trade_dir[0]),
                                    trig_j=int(trig_j[0])))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", default="demo",
                    choices=("demo", "cheapest", "is", "oos"))
    ap.add_argument("--market", default="nse_stock")
    ap.add_argument("--universe", default="liquid50", choices=("liquid50", "full"))
    ap.add_argument("--tf", type=int, default=15)
    ap.add_argument("--out", default="")
    ap.add_argument("--cell", default="", help="JSON dict of one cfg for --stage oos")
    a = ap.parse_args()

    if a.stage == "demo":
        _demo()
        return
    if a.stage == "cheapest":
        cheapest_first_test(tf=a.tf)
        return
    if a.stage == "is":
        syms = liquid50() if (a.universe == "liquid50" and a.market == "nse_stock") else None
        run_sweep(a.market, "is", syms=syms, tf=a.tf, out_name=a.out or f"{a.market}_is")
        return
    if a.stage == "oos":
        if not a.cell:
            raise SystemExit("--stage oos requires --cell '<json cfg>'")
        cfg = json.loads(a.cell)
        syms = liquid50() if (a.universe == "liquid50" and a.market == "nse_stock") else None
        run_sweep(a.market, "oos", syms=syms, cells={"winner": cfg}, tf=a.tf,
                  out_name=a.out or f"{a.market}_oos")


if __name__ == "__main__":
    main()
