"""IFVG / POI confluence filters layered on top of I2 (the repo's best arm).

RESEARCH-LOG §10 flags FVG-in-leg as "tested once on the s10 family, never re-tested on
the eventual s25 winner" — a documented open gap. §12 then showed the Inversion-FVG
trigger is the one ICT primitive with standalone positive expectancy. This joins them.

Design: filter I2's EVENT LIST, never its internals. Every variant is therefore a strict
subset of the baseline's trades — a matched-pair test, the same design §10 used.

  ./ict_i2_bt.py --universe liquid50 --workers 11
"""
import argparse
import json
import os
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine.data import load_1m, resample, universe, RESULTS_DIR   # noqa: E402
from smc_bt import prep, build_events, simulate, stats, split      # noqa: E402
import ict_core as ic                                              # noqa: E402

# recovered programmatically from make_grid(3, "15") via arm_key() ==
# "s25_CHoCH_L_mkt_swing_rr1.5_o1_vr1.5_adx20"  (registry I2)
I2 = {"adx": 20, "align": False, "dir": 1, "entry": "mkt", "hor": "o1", "rr": 1.5,
      "size": 25, "stop": "swing", "tag": "CHoCH", "val": 16, "vr": 1.5,
      "win": (600, 870), "zone": None}

GAP_ATR = 0.10          # noise gate on FVG size, as in §12
IFVG_AGE = 30           # how long an un-inverted gap stays eligible


def trigger_masks(d, sym):
    """Per-15m-bar booleans: did an ICT condition fire at or before this bar.

    Returns dict of name -> (index array of bars where it fired). Non-repainting:
    every value at bar i uses only bars <= i.
    """
    o, h, l, c = d["o"], d["h"], d["l"], d["c"]
    a = d["a14"]
    out = {}

    # --- 15m inversion-FVG trigger
    tl, _, _, _, _, _, _, _ = ic.ifvg_triggers(o, h, l, c, a, GAP_ATR, False, IFVG_AGE)
    out["ifvg15"] = tl

    # --- 15m POI tap (untested FVG / rejection wick / CISD)
    pl, _, _, _, _, _ = ic.mtf_taps(o, h, l, c, a, ("fvg", "wick", "cisd"),
                                    GAP_ATR, 0.5, 2, 60)
    out["poi15"] = pl

    # --- 5m inversion-FVG trigger, mapped up onto the 15m grid
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    f5 = resample(raw, 5)
    if len(f5) > 50:
        o5, h5, l5, c5 = (f5["open"].to_numpy(), f5["high"].to_numpy(),
                          f5["low"].to_numpy(), f5["close"].to_numpy())
        a5 = ic.atr(h5, l5, c5)
        t5, *_ = ic.ifvg_triggers(o5, h5, l5, c5, a5, GAP_ATR, False, IFVG_AGE)
        lbl5 = f5["datetime"].to_numpy()
        ts15 = d["ts"].astype("datetime64[ns]")
        # a 5m bar belongs to 15m bar i if its label lies in [ts15[i], ts15[i]+15m)
        fired5 = np.zeros(len(c), bool)
        hits = lbl5[t5]
        if len(hits):
            j = np.searchsorted(ts15, hits, side="right") - 1
            j = j[(j >= 0) & (hits < ts15[np.minimum(j, len(ts15) - 1)]
                              + np.timedelta64(15, "m"))]
            fired5[j] = True
        out["ifvg5"] = fired5
    else:
        out["ifvg5"] = np.zeros(len(c), bool)
    return out


MIN_DOL_ATR = 0.5
POI_TYPES = ("fvg", "wick", "cisd")


def tf_masks(d, sym, mtf_min=60):
    """The three conditions on their PROPER timeframes, all mapped onto the 15m grid.

    C1 HTF = Daily bias (previous day only, no lookahead)
    C2 MTF = 60m POI tap, flagged at the first 15m bar where the 60m bar has closed
    C3 LTF = 15m IFVG trigger (already in trigger_masks)
    """
    raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    n = d["n"]
    ts15 = d["ts"].astype("datetime64[ns]")
    close15 = ts15 + np.timedelta64(15, "m")

    # --- C1: daily HTF bias, lagged one day (same pattern as smc_bt's dbias)
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.normalize()
    dd = raw.groupby("date").agg(open=("open", "first"), high=("high", "max"),
                                 low=("low", "min"), close=("close", "last"))
    do, dh, dl, dc = (dd[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    z = np.zeros(n, bool)
    if len(dc) < 60:
        return dict(htf_fvg=z, htf_dol=z, htf_bull=z, tap60=z.copy())
    fvg_up, dol_up, _, _, _, _ = ic.htf_components(
        do, dh, dl, dc, ic.atr(dh, dl, dc), 3, GAP_ATR, 40, MIN_DOL_ATR)
    bias, _, _ = ic.htf_bias(do, dh, dl, dc, ic.atr(dh, dl, dc), 3, GAP_ATR,
                             40, 1, MIN_DOL_ATR)          # adds ambiguity exclusion
    lag = lambda v: np.concatenate([[False], v[:-1]])[  # yesterday's value only
        np.minimum(d["day_id"], len(v) - 1)]
    htf_fvg, htf_dol = lag(fvg_up), lag(dol_up)
    htf_strict = lag(bias == 1)

    # --- C2: MTF POI tap
    f60 = resample(raw, mtf_min)
    tap60 = np.zeros(n, bool)
    if len(f60) > 50:
        o6, h6, l6, c6 = (f60["open"].to_numpy(), f60["high"].to_numpy(),
                          f60["low"].to_numpy(), f60["close"].to_numpy())
        t6, _, _, _, _, _ = ic.mtf_taps(o6, h6, l6, c6, ic.atr(h6, l6, c6),
                                        POI_TYPES, GAP_ATR, 0.5, 2, 60)
        known = f60["datetime"].to_numpy()[t6] + np.timedelta64(mtf_min, "m")
        j = np.searchsorted(close15, known, side="left")
        tap60[j[j < n]] = True
    return dict(htf_fvg=htf_fvg, htf_dol=htf_dol, htf_strict=htf_strict,
                htf_bull=htf_fvg & htf_dol, tap60=tap60)


def _any_in(mask, lo, hi):
    lo = max(0, lo)
    return bool(mask[lo:hi + 1].any()) if hi >= lo else False


def variants(masks, w):
    """name -> predicate(event) -> keep?  w = lookback window in 15m bars."""
    def win(e):
        return (e["i"] - w + 1, e["i"])

    def seq(e):
        """POI tap, then an IFVG inversion strictly after it — the user's spec order."""
        lo, hi = win(e)
        lo = max(0, lo)
        taps = np.flatnonzero(masks["poi15"][lo:hi + 1])
        if not len(taps):
            return False
        first = lo + taps[0]
        return _any_in(masks["ifvg15"], first + 1, hi)

    return {
        f"ifvg15_w{w}": lambda e: _any_in(masks["ifvg15"], *win(e)),
        f"ifvg5_w{w}": lambda e: _any_in(masks["ifvg5"], *win(e)),
        f"poi15_w{w}": lambda e: _any_in(masks["poi15"], *win(e)),
        f"seq_w{w}": seq,
    }


def three_cond(masks, tfm, w_trig, w_mtf):
    """The spec as three ALIGNED conditions, each on its own timeframe."""
    def c3(e):                       # LTF 15m inversion-FVG trigger
        return _any_in(masks["ifvg15"], e["i"] - w_trig + 1, e["i"])

    def c2(e):                       # MTF 60m POI tap
        return _any_in(tfm["tap60"], e["i"] - w_mtf + 1, e["i"])

    def c1(e):                       # HTF daily bias: gaps respected AND DOL ahead
        return bool(tfm["htf_bull"][e["i"]])

    def c1f(e):                      # HTF, "respecting gaps" half only
        return bool(tfm["htf_fvg"][e["i"]])

    def c1d(e):                      # HTF, "heading toward a swing high" half only
        return bool(tfm["htf_dol"][e["i"]])

    def c123_seq(e):
        """C2 tap, then C3 inversion strictly after it — 'within the move that
        just tapped the Mid TF level'."""
        if not c1(e):
            return False
        lo = max(0, e["i"] - w_mtf + 1)
        taps = np.flatnonzero(tfm["tap60"][lo:e["i"] + 1])
        if not len(taps):
            return False
        return _any_in(masks["ifvg15"], lo + taps[0] + 1, e["i"])

    return {
        f"C3only_t{w_trig}": c3,
        f"C2+C3_t{w_trig}m{w_mtf}": lambda e: c2(e) and c3(e),
        f"C1+C3_t{w_trig}": lambda e: c1(e) and c3(e),
        f"C1+C2+C3_t{w_trig}m{w_mtf}": lambda e: c1(e) and c2(e) and c3(e),
        f"C1+C2+C3seq_t{w_trig}m{w_mtf}": c123_seq,
        f"C1fvg+C2+C3_t{w_trig}m{w_mtf}": lambda e: c1f(e) and c2(e) and c3(e),
        f"C1dol+C2+C3_t{w_trig}m{w_mtf}": lambda e: c1d(e) and c2(e) and c3(e),
        f"C1fvg+C3_t{w_trig}": lambda e: c1f(e) and c3(e),
        f"C1dol+C3_t{w_trig}": lambda e: c1d(e) and c3(e),
        f"C1s+C2+C3_t{w_trig}m{w_mtf}": lambda e: bool(tfm["htf_strict"][e["i"]]) and c2(e) and c3(e),
        f"C1s+C3_t{w_trig}": lambda e: bool(tfm["htf_strict"][e["i"]]) and c3(e),
        f"C1strictonly": lambda e: bool(tfm["htf_strict"][e["i"]]),
        f"C1only": c1,
        f"C1fvgonly": c1f,
        f"C1dolonly": c1d,
        f"C2only_m{w_mtf}": c2,
    }


def run_symbol(job):
    sym, windows, slip, mode, w_mtfs, mtf_min = job
    try:
        d = prep(sym, "15")
        if d is None:
            return {}
        evs, biases, opp_next = build_events(d, [I2["size"]])
        masks = trigger_masks(d, sym)
        out = {"baseline": simulate(d, evs, biases, opp_next, I2, slip)}
        sz = I2["size"]
        if mode == "three":
            tfm = tf_masks(d, sym, mtf_min)
            for w in windows:
                for wm in w_mtfs:
                    for name, pred in three_cond(masks, tfm, w, wm).items():
                        if name in out:
                            continue
                        sub = dict(evs)
                        sub[sz] = [e for e in evs[sz] if pred(e)]
                        out[name] = simulate(d, sub, biases, opp_next, I2, slip)
            return out
        for w in windows:
            for name, pred in variants(masks, w).items():
                # evs is keyed by pivot size; keep that shape, filter only our size
                sub = dict(evs)
                sub[sz] = [e for e in evs[sz] if pred(e)]
                out[name] = simulate(d, sub, biases, opp_next, I2, slip)
        return out
    except Exception as e:
        return {"__err__": f"{sym}: {type(e).__name__}: {e}"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--universe", default="liquid50")
    ap.add_argument("--slip-bp", type=float, default=3.0)
    ap.add_argument("--windows", default="4,8,16")
    ap.add_argument("--workers", type=int, default=11)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out", default="")
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--mode", default="filter", choices=["filter", "three"])
    ap.add_argument("--wmtf", default="8,16,24")
    ap.add_argument("--mtf", type=int, default=60)
    a = ap.parse_args()

    syms = universe(a.universe)
    if a.limit:
        syms = syms[:a.limit]
    windows = [int(x) for x in a.windows.split(",")]
    wmtfs = [int(x) for x in a.wmtf.split(",")]
    slip = a.slip_bp / 1e4
    print(f"[i2x] {len(syms)} syms, windows={windows}, slip={a.slip_bp}bp", flush=True)

    bag, errs = {}, []
    with Pool(a.workers) as pool:
        for res in pool.imap_unordered(run_symbol, [(s, windows, slip, a.mode, wmtfs, a.mtf) for s in syms],
                                       chunksize=1):
            if "__err__" in res:
                errs.append(res["__err__"])
                continue
            for k, v in res.items():
                bag.setdefault(k, []).extend(v)

    base_is, base_oos = split(bag["baseline"])
    rows = []
    for k, tr in bag.items():
        i_t, o_t = split(tr)
        si, so = stats(i_t), stats(o_t)
        rows.append(dict(arm=k, IS=si, OOS=so,
                         keep_pct=round(100 * len(i_t) / max(1, len(base_is)), 1)))
    order = {"baseline": -1}
    rows.sort(key=lambda r: (order.get(r["arm"], 0), -(r["OOS"].get("net_bps") or -1e9)))

    print(f"\n{'arm':<14} {'keepIS%':>7} | {'IS n':>5} {'net':>7} {'pf':>6} {'t':>6} "
          f"| {'OOS n':>5} {'net':>7} {'pf':>6} {'t':>6} {'WR':>5}")
    for r in rows:
        i, o = r["IS"], r["OOS"]
        print(f"{r['arm']:<14} {r['keep_pct']:>7} | {i.get('n',0):>5} "
              f"{i.get('net_bps','-'):>7} {i.get('pf','-'):>6} {i.get('tstat','-'):>6} "
              f"| {o.get('n',0):>5} {o.get('net_bps','-'):>7} {o.get('pf','-'):>6} "
              f"{o.get('tstat','-'):>6} {o.get('wr','-'):>5}")
    if errs:
        print(f"[i2x] {len(errs)} errors, first 3: {errs[:3]}")

    if a.dump:
        import gzip
        dp = (a.out or f"{RESULTS_DIR}/ict_i2_confluence_{a.universe}.json") \
            .replace(".json", "_trades.json.gz")
        with gzip.open(dp, "wt") as f:
            json.dump(bag, f, default=str)
        print(f"[i2x] trades -> {dp}")
    out = a.out or f"{RESULTS_DIR}/ict_i2_confluence_{a.universe}.json"
    with open(out, "w") as f:
        json.dump(dict(meta=dict(universe=a.universe, slip_bp=a.slip_bp,
                                 windows=windows, arm=I2, n_syms=len(syms)),
                       rows=rows), f, indent=1, default=str)
    print(f"[i2x] -> {out}")


if __name__ == "__main__":
    main()
