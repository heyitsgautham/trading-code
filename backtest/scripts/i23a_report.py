#!/usr/bin/env python3.11
"""I23-a post-processing (PREREG-I23 §5 gates applied at selection).

Pools CALL+PUT leg runs into their BOTH cell where applicable, then reports
per cell: n, net Rs/lot, per-trade t (costs included, -0bp view), PF, win
rate, exit mix (SL/TP/EOD), per-year sign counts, and the -50bp-of-premium
RT haircut view (pct_prem - 0.50 per trade; post-hoc accounting only).
Gate: n>=100, t>=3.0, PF>=1.10, >=2/3 positive IS years, beats the random-
entry null by >= the null's own SE, survives -50bp with mean > 0.
Selection among passers: highest t on the -50bp view (tie-break higher n).
"""
import glob
import json
import os

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "..", "results", "runs")

CELLS = {  # cell -> leg run names
    **{f"cell{i:02d}": [f"i23a_cell{i:02d}ce", f"i23a_cell{i:02d}pe"] for i in range(1, 9)},
    **{f"cell{i:02d}": [f"i23a_cell{i:02d}"] for i in range(9, 13)},
    "null": ["i23a_null_ce", "i23a_null_pe"],
    "diag_nonexpiry": ["i23a_diag_ce", "i23a_diag_pe"],
}
YEARS = ["2022", "2023", "2024"]
HAIRCUT_PP = 0.50          # -50bps OF PREMIUM round trip


def load_trades(run_name):
    dirs = sorted(glob.glob(os.path.join(RUNS, f"{run_name}_*")))
    dirs = [d for d in dirs if os.path.exists(os.path.join(d, "trades.csv.gz"))]
    if not dirs:
        return None
    df = pd.read_csv(os.path.join(dirs[-1], "trades.csv.gz"))
    return df


def stats(df):
    if df is None or df.empty:
        return dict(n=0)
    prem = df["pct_prem"].to_numpy()                 # net % of premium RT, -0bp
    net_lot = (df["net"] / df["qty"])
    t0 = prem.mean() / prem.std(ddof=1) * len(prem) ** 0.5 if len(prem) > 1 else float("nan")
    hc = prem - HAIRCUT_PP
    t50 = hc.mean() / hc.std(ddof=1) * len(hc) ** 0.5 if len(hc) > 1 else float("nan")
    pos, neg = df.loc[df.net > 0, "net"].sum(), df.loc[df.net < 0, "net"].sum()
    pf = pos / abs(neg) if neg < 0 else float("inf")
    yr = df["entry_time"].str[:4]
    signs = "".join("+" if df.loc[yr == y, "pct_prem"].mean() > 0 else "-"
                    for y in YEARS)
    mix = df["exit_reason"].value_counts(normalize=True)
    return dict(n=len(df), net_lot=net_lot.mean(), t=t0, pf=pf,
                wr=100 * (df.net > 0).mean(),
                mix="/".join(f"{mix.get(k, 0) * 100:.0f}" for k in ("stop", "target", "squareoff")),
                signs=signs, t50=t50, mean50=hc.mean())


def main():
    res = {}
    for cell, legs in CELLS.items():
        frames = [load_trades(l) for l in legs]
        frames = [f for f in frames if f is not None and len(f)]
        df = pd.concat(frames, ignore_index=True) if frames else None
        res[cell] = stats(df)

    null = res["null"]
    null_se = None
    nulldf = [load_trades(l) for l in CELLS["null"]]
    nulldf = [f for f in nulldf if f is not None and len(f)]
    if nulldf:
        p = pd.concat(nulldf, ignore_index=True)["pct_prem"].to_numpy()
        null_se = p.std(ddof=1) / len(p) ** 0.5

    rows = []
    for cell in list(CELLS):
        s = res[cell]
        if s.get("n", 0) == 0:
            rows.append((cell, 0, "-", "-", "-", "-", "-", "-", "-", "-"))
            continue
        if cell in ("null", "diag_nonexpiry"):
            verdict = "null/diag"
        else:
            # beats null by >= null's own SE (on the -0bp premium-return mean)
            beats_null = (null_se is not None and null_se > 0 and
                          (_mean_prem(cell) - _mean_prem("null")) >= null_se)
            ok = (s["n"] >= 100 and s["t"] >= 3.0 and s["pf"] >= 1.10 and
                  s["signs"].count("+") >= 2 and beats_null and s["mean50"] > 0)
            verdict = "PASS" if ok else "fail"
        rows.append((cell, s["n"], f"{s['net_lot']:.0f}", f"{s['t']:.2f}",
                     f"{s['pf']:.2f}", f"{s['wr']:.0f}", s["mix"],
                     s["signs"], f"{s['t50']:.2f}", verdict))

    hdr = ("cell | n | net Rs/lot | t | PF | WR% | exit SL/TP/EOD% | yr signs "
           "| t@-50bp | verdict")
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        print(" | ".join(str(x) for x in r))
    print(f"\nnull SE (premium-return): {None if null_se is None else round(null_se, 3)} pp")
    passing = [(res[c]["t50"], res[c]["n"], c) for c in CELLS
               if c not in ("null", "diag_nonexpiry")
               and any(r[0] == c and r[-1] == "PASS" for r in rows)]
    if passing:
        passing.sort(reverse=True)
        print("selection ranking (highest t@-50bp):",
              [(c, round(t, 2), n) for t, n, c in passing])


def _mean_prem(cell):
    frames = [load_trades(l) for l in CELLS[cell]]
    frames = [f for f in frames if f is not None and len(f)]
    return pd.concat(frames, ignore_index=True)["pct_prem"].mean()


if __name__ == "__main__":
    main()
