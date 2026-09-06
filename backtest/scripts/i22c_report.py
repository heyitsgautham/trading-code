#!/usr/bin/env python3.11
"""I22-c IS aggregation (PREREG-I22 §4b/§5 gates) across results/runs/i22c_*.

Per leg: n, net ₹/lot, t (per-trade net-bps), PF, WR%, exit mix,
yearly net-mean signs (2022/23/24), t after flat −25/−50bps-of-premium RT
haircut, locked gate verdict:
  n>=100; t>=3.0; PF>=1.10; >=2/3 IS years positive;
  beats seed-7 random-null by >= null's own SE (underlying-matched);
  net mean > 0 at −50bps.
BOTH = CE+PE pool of the leg pair. Diag rows: inverted non-expiry filter +
expiry-vs-non-expiry net-mean ratio (§6 prediction: expiry >= 2× diag).
"""
import glob
import json
import os

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "..", "results", "runs")
IS_YEARS = [2022, 2023, 2024]
LEGS = [("nf", "NIFTY"), ("bn", "BANKNIFTY")]


def load(name):
    ds = sorted(glob.glob(os.path.join(RUNS, f"{name}_*")))
    if not ds:
        return None, None
    rep = json.load(open(os.path.join(ds[-1], "report.json")))
    tf = os.path.join(ds[-1], "trades.csv.gz")
    tr = pd.read_csv(tf, parse_dates=["entry_time"]) if os.path.exists(tf) \
        else pd.DataFrame()
    return rep, tr


def stats(tr):
    if tr.empty:
        return None
    bps = tr["net_bps"].to_numpy()
    sd = bps.std(ddof=1)
    n = len(bps)
    out = dict(
        n=n,
        rs=round(tr["net"].mean(), 0),
        mu=bps.mean(), bps_sd=sd,
        t=round(bps.mean() / (sd / np.sqrt(n)), 2),
        pf=round(tr.loc[tr.net > 0, "net"].sum() / max(1e-9, -tr.loc[tr.net <= 0, "net"].sum()), 2),
        wr=round(100 * (tr.net > 0).mean(), 1),
    )
    yr = tr.assign(y=tr.entry_time.dt.year).groupby("y")["net"].mean()
    out["yrs"] = "".join("+" if yr.get(y, 0) > 0 else ("-" if yr.get(y, 0) < 0 else "0")
                         for y in IS_YEARS)
    mix = tr.exit_reason.value_counts(normalize=True)
    out["mix"] = "/".join(f"{mix.get(k, 0)*100:.0f}" for k in ("stop", "target", "squareoff"))
    for k, bp in (("t-25", 25.0), ("t-50", 50.0)):
        hbps = bps - bp
        hrs = tr["net"] - bp / 1e4 * tr.entry_px * tr.qty
        out[k] = round(hbps.mean() / (hbps.std(ddof=1) / np.sqrt(n)), 2)
        out[k + "rs"] = round(hrs.mean(), 0)
    return out


def gate(s, null):
    if s is None:
        return "-"
    c = [s["n"] >= 100, s["t"] >= 3.0, s["pf"] >= 1.10,
         s["yrs"].count("+") >= 2, s["t-50rs"] > 0]
    if null is not None:
        se = null["bps_sd"] / np.sqrt(null["n"])
        c.append((s["mu"] - null["mu"]) >= se)
    lbl = ["n", "t", "PF", "yrs", "nullSE", "-50"]
    return "PASS" if all(c) else "fail:" + ",".join(f for f, ok in zip(lbl, c) if not ok)


def row(name, label, s, ngate=None):
    if s is None:
        print(f"{label:<26} NO TRADES")
        return s
    v = gate(s, ngate) if ngate is not None or True else "-"
    print(f"{label:<26} {s['n']:>5} {s['rs']:>8.0f} {s['t']:>6} {s['pf']:>5} "
          f"{s['wr']:>5} {s['mix']:>9} {s['yrs']:>9} {s['t-25']:>6} {s['t-50']:>6} "
          f"{s['t-50rs']:>8.0f}  {v}")
    return s


HDR = (f"{'leg':<26} {'n':>5} {'netRs':>8} {'t':>6} {'PF':>5} {'WR%':>5} "
       f"{'S/T/EOD%':>9} {'22/23/24':>9} {'t-25':>6} {'t-50':>6} {'net@-50':>8}  verdict")


def main():
    D = {}
    for tag, _ in LEGS:
        names = ([f"i22c_{tag}_week_thr{tt}_{sd}" for tt in (40, 70)
                  for sd in ("call", "put")] +
                 [f"i22c_{tag}_null", f"i22c_{tag}_diag_ce", f"i22c_{tag}_diag_pe"])
        for nm in names:
            _, tr = load(nm)
            D[nm] = (tr, stats(tr))
    nulls = {tag: D[f"i22c_{tag}_null"][1] for tag, _ in LEGS}

    print(HDR)
    print("-" * 122)
    ratios = []
    for tag, sym in LEGS:
        for tt in (40, 70):
            pair = [f"i22c_{tag}_week_thr{tt}_{sd}" for sd in ("call", "put")]
            for nm, lab in zip(pair, (f"{sym} thr{tt} CE", f"{sym} thr{tt} PE")):
                row(nm, lab, D[nm][1], nulls[tag])
            trp = pd.concat([D[pair[0]][0], D[pair[1]][0]], ignore_index=True)
            sp = stats(trp)
            row(None, f"{sym} thr{tt} BOTH", sp, nulls[tag])
        # specificity ratio: expiry cell net-mean / inverted diag net-mean (per side)
        for tt, sd in ((40, "call"), (70, "put")):
            e = D[f"i22c_{tag}_week_thr{tt}_{sd}"][1]
            g = D[f"i22c_{tag}_diag_{'ce' if sd == 'call' else 'pe'}"][1]
            ratios.append((sym, tt, sd,
                           e["mu"] if e else float("nan"),
                           g["mu"] if g else float("nan")))
    print("-" * 122)
    for tag, sym in LEGS:
        for nm in (f"i22c_{tag}_null", f"i22c_{tag}_diag_ce", f"i22c_{tag}_diag_pe"):
            row(nm, nm.replace("i22c_", ""), D[nm][1])
    print("-" * 122)
    print("expiry-vs-nonexpiry net-mean ratio (§6: expiry must be >= 2x):")
    for sym, tt, sd, em, gm, r, gs in ratios:
        print(f"  {sym} thr{tt} {sd.upper()}: expiry {em:+.0f}bps vs diag {gm:+.0f}bps "
              f"-> ratio {'inf (diag<=0)' if np.isinf(r) or np.isnan(r) else f'{r:.2f}x'}")


if __name__ == "__main__":
    main()
