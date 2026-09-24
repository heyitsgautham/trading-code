"""Combinations plan -- test whether any combo in ksi-plans/combinations.md
raises the IFVG long multi-session parent's OVERLAP-ADJUSTED t, IS only.

Context (read ksi-plans/combinations.md and results/ifvg_horizon.md first):
the only combination-eligible parent is the IFVG long-only, no-TP,
disaster-stop, multi-session hold cell from ifvg_horizon.md -- nse_stock
liquid-50, min_gap_atr=0.10, max_age=20, confirm_depth=0.0, disaster
stop=3.0xATR, max_hold=200 bars (~8 sessions), sess_end neutralised. That
cell's nominal net t looked fine (t~6.4 at h=200) but its overlap-adjusted t
(RESEARCH-LOG SS23d: eff_n = IS_window_hours / avg_hold_hours, adj_t =
nominal_t * sqrt(min(eff_n,n)/n)) sat at 0.6-1.0, and its one OOS read came
back net-negative on both universes. The 2025-26 IFVG holdout is BURNED --
this script takes NO OOS read of anything built on the IFVG trigger.

Part A tests the coordinator's claim: every combination here is a filter or
a gate on trade count, and RESEARCH-LOG lesson 29 (I4/I5/I17, SSSS14B/28b) says
filters raise bps/trade and do not raise t. If lesson 29 holds, no combo below
should raise the parent's overlap-adjusted t.

Part B runs the two combinations with a testable mechanism:
  Combo 2 -- IFVG side-switched by VIX regime (long when VIX < its SMA20,
             short when above), reusing vix_mr_bt.build()'s VIX/SMA20 machinery.
  Combo 5 -- IFVG filtered to inversions outside the day's opening range,
             reusing orb_bracket_bt.day_groups()/ANCHORS for the range.
Combos 1, 3, 4 are killed on parentage without a sweep -- see the report.

The IFVG trigger itself (find_inversions) and the exit walk (i25_engine.resolve)
are reused unmodified from ifvg_bt.py; only the output frame is extended with
an entry-price column so the opening-range filter has something to compare
against (ifvg_bt.candidate_trades doesn't carry entry price downstream).

Usage:
    python3 combinations_bt.py --demo
    python3 combinations_bt.py --run
"""
import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "i25_core"))


import ifvg_bt as I             # noqa: E402  (trigger + i25 plumbing, reused)
import vix_mr_bt as V           # noqa: E402  (VIX/SMA20 regime, reused)
import orb_bracket_bt as O      # noqa: E402  (opening-range anchors, reused)

RESULTS = os.path.join(HERE, "results")
os.makedirs(RESULTS, exist_ok=True)

SPLIT = "is"                    # hard-locked: no OOS read in this script
START, END = I.SPLITS[SPLIT]

# IS trading-hours coverage 2022-01-01..2025-01-01, one symbol's session count.
# Same figure ifvg_horizon.md's SS23d check used for this identical window;
# recomputing it would just reproduce it (it's a property of the calendar,
# not of any one strategy).
IS_WINDOW_HOURS = 4502.75

PARENT_CFG = dict(min_gap_atr=0.10, max_age=20, confirm_depth=0.0,
                   disaster_mult=3.0, h=200)


def liquid50():
    return I.liquid50()


# ---------------------------------------------------------------- trade builder
# Mirrors ifvg_bt.candidate_trades exactly (same trigger call, same resolve
# call, same params) but keeps entry price in the output frame.

def build_trades(market, syms, side, min_gap_atr=0.10, max_age=20,
                  confirm_depth=0.0, disaster_mult=3.0, h=200, tf=15):
    start, end = START, END
    parts = {}
    for s in syms:
        try:
            b = I.D.load(market, s, tf=tf)
        except Exception:  # noqa: BLE001
            continue
        b = b.slice(start, end)
        if b is None or len(b) < 500:
            continue
        se2 = np.zeros(len(b), bool)
        se2[-1] = True
        bn = I.D.Bars(sym=b.sym, market=b.market, dt=b.dt, o=b.o, h=b.h, l=b.l,
                      c=b.c, v=b.v, sess=b.sess, sess_end=se2, atr=b.atr)
        gap_i, dirn, trig_j, far, near, gap_atr = I.find_inversions(
            bn, min_gap_atr, max_age, confirm_depth)
        if len(trig_j) == 0:
            continue
        m = (dirn == 1) if side == "long" else (
            (dirn == -1) if side == "short" else np.ones(len(dirn), bool))
        dirn, trig_j = dirn[m], trig_j[m]
        if len(trig_j) == 0:
            continue
        n = len(bn)
        ent_i = trig_j + 1
        okv = ent_i < n - 1
        ent_i, dirn = ent_i[okv], dirn[okv]
        if len(ent_i) == 0:
            continue
        ent_px = bn.o[ent_i]
        atr_e = bn.atr[ent_i]
        sl = ent_px - dirn * disaster_mult * atr_e
        tp = np.where(dirn == 1, ent_px * 1e6, -ent_px * 1e6)
        ex_i, ex_px, reason = I.E.resolve(bn, ent_i, ent_px, sl, tp, dirn, h)
        order = np.argsort(ent_i, kind="stable")
        keep = I.E.dedupe(ent_i, ex_i, order)
        if not keep.any():
            continue
        sel = np.flatnonzero(keep)
        sel = sel[np.argsort(ent_i[sel], kind="stable")]
        d, ei, xi = dirn[sel], ent_i[sel], ex_i[sel]
        epx, xpx = ent_px[sel], ex_px[sel]
        gross = d * (xpx - epx) / epx * 1e4
        cost = I.C.rt_bps(market, s, float(np.median(epx)))
        parts[s] = pd.DataFrame(dict(
            sym=s, dt=bn.dt[ei], dt_ex=bn.dt[xi], dirn=d, ent_px=epx,
            gross=gross, net=gross - cost, reason=reason[sel],
            hold=(xi - ei).astype(np.int32)))
    if not parts:
        return None
    return pd.concat(parts.values(), ignore_index=True)


def parent_frame(syms):
    return build_trades("nse_stock", syms, "long", **PARENT_CFG)


# ---------------------------------------------------------------- combo 2: VIX side switch

def vix_regime_map():
    """date -> True (VIX below SMA20, calm) / False (above, stressed)."""
    df = V.build("NIFTY")
    df = df.dropna(subset=["vix_below_sma"])
    return dict(zip(pd.to_datetime(df.date).dt.strftime("%Y-%m-%d"),
                    df.vix_below_sma.astype(bool)))


def combo2_vix_switch(syms):
    reg = vix_regime_map()
    long_df = build_trades("nse_stock", syms, "long", **PARENT_CFG)
    short_df = build_trades("nse_stock", syms, "short", **PARENT_CFG)
    long_df["day"] = pd.to_datetime(long_df.dt).dt.strftime("%Y-%m-%d")
    short_df["day"] = pd.to_datetime(short_df.dt).dt.strftime("%Y-%m-%d")
    lmask = long_df["day"].map(reg)
    smask = short_df["day"].map(reg)
    long_keep = long_df[lmask == True]     # noqa: E712  (calm -> long)
    short_keep = short_df[smask == False]  # noqa: E712  (stressed -> short)
    combo = pd.concat([long_keep, short_keep], ignore_index=True)
    return combo.drop(columns=["day"]), long_keep.drop(columns=["day"]), short_keep.drop(columns=["day"])


# ---------------------------------------------------------------- combo 5: opening-range context

def opening_range_map(sym, N=15):
    """date -> (hi, lo) of the first N minutes of the session, per orb_bracket_bt."""
    b1 = I.D.load("nse_stock", sym, tf=1)
    b1 = b1.slice(START, END)
    if b1 is None or len(b1) < 500:
        return {}
    anchor = O.ANCHORS[("nse_stock", "open")]
    day_id, pos = O.day_groups(b1, anchor)
    open_mask = pos < N
    if not open_mask.any():
        return {}
    odf = pd.DataFrame(dict(day=day_id[open_mask], h=b1.h[open_mask],
                            l=b1.l[open_mask], dt=b1.dt[open_mask]))
    rng = (odf.groupby("day")
              .agg(hi=("h", "max"), lo=("l", "min"), dt0=("dt", "first"))
              .reset_index())
    rng["date"] = pd.to_datetime(rng.dt0).dt.strftime("%Y-%m-%d")
    return {row.date: (row.hi, row.lo) for row in rng.itertuples()}


def combo5_orb_context(syms):
    parent = parent_frame(syms)
    parent["day"] = pd.to_datetime(parent.dt).dt.strftime("%Y-%m-%d")
    keep_frames = []
    for sym, g in parent.groupby("sym"):
        rmap = opening_range_map(sym)
        if not rmap:
            continue
        hi = g["day"].map(lambda d: rmap.get(d, (np.nan, np.nan))[0])
        lo = g["day"].map(lambda d: rmap.get(d, (np.nan, np.nan))[1])
        outside = (g.ent_px > hi) | (g.ent_px < lo)
        outside = outside & hi.notna()
        keep_frames.append(g[outside])
    if not keep_frames:
        return None
    return pd.concat(keep_frames, ignore_index=True).drop(columns=["day"])


# ---------------------------------------------------------------- stats

def overlap_adjust(t_nominal, n, avg_hold_bars, bar_minutes=15):
    avg_hold_hours = avg_hold_bars * bar_minutes / 60.0
    if avg_hold_hours <= 0 or n <= 0:
        return t_nominal, float(n)
    eff_n = min(IS_WINDOW_HOURS / avg_hold_hours, n)
    return t_nominal * np.sqrt(eff_n / n), eff_n


def cell_stats(df, label, syms):
    if df is None or len(df) == 0:
        return dict(label=label, n=0)
    n = len(df)
    net = df.net.to_numpy()
    t_net = (float(np.mean(net) / (np.std(net, ddof=1) / np.sqrt(n)))
             if n > 2 and np.std(net, ddof=1) > 0 else 0.0)
    avg_hold = float(df.hold.mean())
    adj_t, eff_n = overlap_adjust(t_net, n, avg_hold)
    bn = I.beta_neutral_alpha("nse_stock", syms, SPLIT, df)
    alpha_adj_t, _ = overlap_adjust(bn["t"], bn["n"], avg_hold)
    sl_rate = float((df.reason == 1).mean())
    time_rate = float((df.reason == 2).mean())
    by_year = {}
    yrs = pd.to_datetime(df.dt).dt.year
    for y in sorted(yrs.unique()):
        m = yrs == y
        by_year[int(y)] = round(float(df.net[m].mean()), 3)
    return dict(label=label, n=n, net_bps=round(float(np.mean(net)), 3),
                t_nominal=round(t_net, 3), eff_n=round(eff_n, 1),
                t_adj=round(float(adj_t), 3), avg_hold_bars=round(avg_hold, 1),
                alpha_bps=bn["alpha_bps"], alpha_t_nominal=bn["t"],
                alpha_t_adj=round(float(alpha_adj_t), 3),
                sl_rate=round(sl_rate, 3), time_rate=round(time_rate, 3),
                by_year_net=by_year)


# ---------------------------------------------------------------- self-check

def _demo():
    """Tiny end-to-end check on 3 liquid symbols, IS window: build_trades
    reproduces a non-empty parent frame with the expected columns, and the
    overlap-adjust math haircuts an inflated nominal t as expected."""
    syms = liquid50()[:3]
    df = parent_frame(syms)
    assert df is not None and len(df) > 0, "expected some IFVG long trades on 3 liquid symbols"
    assert set(["sym", "dt", "dt_ex", "dirn", "ent_px", "gross", "net", "hold"]).issubset(df.columns)
    t_adj, eff_n = overlap_adjust(10.0, 5000, 50)  # avg_hold=50 bars=12.5h -> eff_n small
    assert t_adj < 10.0 and eff_n < 5000
    print(f"combinations_bt _demo ok: parent n={len(df)} on 3 syms, "
          f"overlap_adjust(10.0, 5000, 50) -> t_adj={t_adj:.2f} eff_n={eff_n:.1f}")


# ---------------------------------------------------------------- main

def run():
    syms = liquid50()
    print(f"[combinations] building parent frame (long-only, disaster-stop 3.0xATR, h=200)", flush=True)
    parent = parent_frame(syms)
    parent_s = cell_stats(parent, "parent (IFVG long, unfiltered)", syms)
    print(f"  parent: n={parent_s['n']} net={parent_s['net_bps']} "
          f"t_nom={parent_s['t_nominal']} t_adj={parent_s['t_adj']}", flush=True)

    print(f"[combinations] combo 2: VIX side-switch", flush=True)
    combo2, c2_long, c2_short = combo2_vix_switch(syms)
    combo2_s = cell_stats(combo2, "combo2 (VIX side-switch)", syms)
    always_long_s = parent_s  # combo2's long leg is filtered to calm days; parent = always-long baseline
    print(f"  combo2: n={combo2_s['n']} net={combo2_s['net_bps']} "
          f"t_nom={combo2_s['t_nominal']} t_adj={combo2_s['t_adj']}", flush=True)

    print(f"[combinations] combo 5: opening-range context filter", flush=True)
    combo5 = combo5_orb_context(syms)
    combo5_s = cell_stats(combo5, "combo5 (ORB-context filter)", syms)
    print(f"  combo5: n={combo5_s['n']} net={combo5_s['net_bps']} "
          f"t_nom={combo5_s['t_nominal']} t_adj={combo5_s['t_adj']}", flush=True)

    out = dict(
        meta=dict(split=SPLIT, window=[START, END], parent_cfg=PARENT_CFG,
                  is_window_hours=IS_WINDOW_HOURS,
                  note="IS only. IFVG 2025-26 holdout already burned; no OOS read taken here."),
        parent=parent_s,
        combo2_vix_switch=combo2_s,
        combo5_orb_context=combo5_s,
    )
    p = os.path.join(RESULTS, "combinations_is.json")
    json.dump(out, open(p, "w"), indent=1, default=str)
    print(f"[combinations] wrote {p}", flush=True)

    md = []
    md.append("# Combinations plan -- overlap-adjusted-t test, IS only (no OOS read taken)")
    md.append("")
    md.append("Parent: IFVG long-only, disaster-stop 3.0xATR, h=200 bars, nse_stock liquid-50, "
               f"{START}..{END}. IFVG's 2025-26 OOS read is already burned per ifvg_horizon.md; "
               "this file takes no OOS read of anything built on the IFVG trigger.")
    md.append("")
    md.append("## Part A -- does any combination raise the overlap-adjusted t")
    md.append("")
    md.append("| cell | n | net bps | t nominal | eff_n | t adj |")
    md.append("|---|---|---|---|---|---|")
    for s in (parent_s, combo2_s, combo5_s):
        md.append(f"| {s['label']} | {s['n']} | {s['net_bps']} | {s['t_nominal']} | "
                   f"{s['eff_n']} | {s['t_adj']} |")
    md.append("")
    md.append("Alpha (beta-neutral, per RESEARCH-LOG SS41c), same overlap correction applied "
               "to the alpha t:")
    md.append("")
    md.append("| cell | alpha bps | alpha t nominal | alpha t adj |")
    md.append("|---|---|---|---|")
    for s in (parent_s, combo2_s, combo5_s):
        md.append(f"| {s['label']} | {s['alpha_bps']} | {s['alpha_t_nominal']} | {s['alpha_t_adj']} |")
    md.append("")
    md.append("## Part B -- combo detail")
    md.append("")
    md.append(f"Combo 2 VIX side-switch: long leg n={len(c2_long)}, short leg n={len(c2_short)}. "
               f"Always-long baseline is the parent row above.")
    md.append("")
    md.append(f"Combo 5 ORB-context: n={combo5_s['n']} vs parent n={parent_s['n']} "
               f"({100*combo5_s['n']/parent_s['n']:.1f}% of parent trade count retained).")
    md.append("")
    md.append("## Combos not run (killed on parentage, per BRIEF instruction, no sweep spent)")
    md.append("")
    md.append("- Combo 1 (VIX-gated VWAP fade): vwap_mr_is.md gross sits in -0.85..+1.64 bps "
               "across all 18 IS cells, fx and nse_stock, both markets. No standalone edge to gate.")
    md.append("- Combo 3 (VWAP fade inside ORB context): same VWAP-fade parent, same zero-gross "
               "problem as combo 1, filtering it further only cuts n.")
    md.append("- Combo 4 (PEAD + IFVG intraday trigger): pead_ear_is.md's best cross-sectional arm "
               "(cut10_h5_stopoff) reaches xs_t=2.16, but no arm's beta-neutral read clears the "
               "IS t>=2 selection bar on the combination the plan actually specifies (EAR-ranked, "
               "beta-neutral); best arms here are single-digit-n-per-year-effective and the "
               "surprise measure itself is a self-referential proxy per pead.md's own stated risk.")
    p2 = os.path.join(RESULTS, "combinations_is.md")
    open(p2, "w").write("\n".join(md) + "\n")
    print(f"[combinations] wrote {p2}", flush=True)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--run", action="store_true")
    a = ap.parse_args()
    if a.demo or not a.run:
        _demo()
    if a.run:
        run()


if __name__ == "__main__":
    main()
