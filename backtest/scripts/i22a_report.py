#!/usr/bin/env python3.11
"""I22-a IS aggregation (PREREG-I22 §5 gates) across results/runs/i22a_*.

Per cell: n, net ₹/lot, t (per-trade net-bps), PF, WR%, exit mix,
yearly net-mean signs (2022/23/24), t after flat −25bps / −50bps-of-premium
RT haircut, and the locked gate verdict:
  n>=100; t>=3.0; PF>=1.10; >=2/3 IS years positive;
  beats seed-7 random-null by >= null's own SE (exit-matched);
  net mean > 0 at −50bps.
BOTH rows are CE+PE pools of a cell pair (two yamls per lock).
"""
import glob
import json
import os
import re

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, "..", "results", "runs")
IS_YEARS = [2022, 2023, 2024]
HC = {"t-25": 25.0, "t-50": 50.0}


def load(name):
    ds = sorted(glob.glob(os.path.join(RUNS, f"{name}_*")))
    if not ds:
        return None, None
    d = ds[-1]                                   # latest hash per name
    rep = json.load(open(os.path.join(d, "report.json")))
    tf = os.path.join(d, "trades.csv.gz")
    tr = pd.read_csv(tf, parse_dates=["entry_time"]) if os.path.exists(tf) else pd.DataFrame()
    return rep, tr


def stats(tr):
    if tr.empty:
        return dict(n=0)
    bps = tr["net_bps"].to_numpy()
    sd = bps.std(ddof=1)
    n = len(bps)
    out = dict(
        n=n,
        rs=round(tr["net"].mean(), 0),           # ₹ per lot
        t=round(bps.mean() / (sd / np.sqrt(n)), 2),
        pf=round(tr.loc[tr.net > 0, "net"].sum() / max(1e-9, -tr.loc[tr.net <= 0, "net"].sum()), 2),
        wr=round(100 * (tr.net > 0).mean(), 1),
    )
    yr = tr.assign(y=tr.entry_time.dt.year).groupby("y")["net"].mean()
    signs = "".join("+" if yr.get(y, 0) > 0 else ("-" if yr.get(y, 0) < 0 else "0") for y in IS_YEARS)
    out["yrs"] = signs
    mix = tr.exit_reason.value_counts(normalize=True)
    out["mix"] = "/".join(f"{mix.get(k, 0)*100:.0f}" for k in ("stop", "target", "squareoff"))
    for k, bp in HC.items():                     # post-hoc premium-RT haircut
        hbps = bps - bp
        hrs = tr["net"] - bp / 1e4 * tr.entry_px * tr.qty
        out[k] = round(hbps.mean() / (hbps.std(ddof=1) / np.sqrt(n)), 2)
        out[k + "rs"] = round(hrs.mean(), 0)
    return out


def gate(s, null):
    if s.get("n", 0) == 0:
        return "-"
    c = [s["n"] >= 100, s["t"] >= 3.0, s["pf"] >= 1.10,
         s["yrs"].count("+") >= 2, s["t-50rs"] > 0]
    if null is not None and null.get("n"):
        se = null["bps_sd"] / np.sqrt(null["n"])
        c.append((s["_mu"] - null["_mu"]) >= se)
    return "PASS" if all(c) else "fail:" + ",".join(
        f for f, ok in zip(["n", "t", "PF", "yrs", "nullSE", "-50"], c) if not ok)


CELLS = [(f"i22a_cell{i:02d}{'ce' if i % 2 else 'pe'}") for i in range(1, 13)]
PAIRS = [("i22a_cell01ce", "i22a_cell02pe"), ("i22a_cell03ce", "i22a_cell04pe"),
         ("i22a_cell05ce", "i22a_cell06pe"), ("i22a_cell07ce", "i22a_cell08pe"),
         ("i22a_cell09ce", "i22a_cell10pe"), ("i22a_cell11ce", "i22a_cell12pe")]
COMBO = {0: ".02/1.5/A", 1: ".02/1.5/B", 2: ".02/2.0/A", 3: ".02/2.0/B",
         4: ".03/1.5/A", 5: ".03/1.5/B"}


def main():
    data = {}
    for name in set(CELLS) | {"i22a_null_a", "i22a_null_b", "i22a_diag_ce", "i22a_diag_pe"}:
        rep, tr = load(name)
        if tr is None or tr.empty:
            data[name] = (rep, pd.DataFrame())
            continue
        s = stats(tr)
        s["_mu"] = tr.net_bps.mean()
        s["bps_sd"] = tr.net_bps.std(ddof=1)
        data[name] = (rep, tr, s)

    print(f"{'cell':<16} {'thr/rv/sltp':<11} {'n':>5} {'netRs':>8} {'t':>6} {'PF':>5} "
          f"{'WR%':>5} {'S/T/EOD%':>9} {'22/23/24':>9} {'t-25':>6} {'t-50':>6} "
          f"{'net@-50':>8}  verdict")
    print("-" * 118)
    nulls = {k: v[2] for k, v in data.items() if k.startswith("i22a_null")}
    for pi, (a, b) in enumerate(PAIRS):
        nk = "i22a_null_a" if COMBO[pi].endswith("A") else "i22a_null_b"
        for name in (a, b):
            rep, tr, s = data[name]
            if s is None:
                print(f"{name:<16} {COMBO[pi]:<11} {'0':>5}  NO TRADES"); continue
            print(f"{name:<16} {COMBO[pi]:<11} {s['n']:>5} {s['rs']:>8.0f} {s['t']:>6} "
                  f"{s['pf']:>5} {s['wr']:>5} {s['mix']:>9} {s['yrs']:>9} {s['t-25']:>6} "
                  f"{s['t-50']:>6} {s['t-50rs']:>8.0f}  {gate(s, nulls.get(nk))}")
        _, tra, sa_ = data[a]; _, trb, sb_ = data[b]
        if sa_ and sb_:
            sp = stats(pd.concat([tra, trb], ignore_index=True))
            sp["_mu"] = pd.concat([tra, trb]).net_bps.mean()
            print(f"{'  BOTH pool':<16} {COMBO[pi]:<11} {sp['n']:>5} {sp['rs']:>8.0f} {sp['t']:>6} "
                  f"{sp['pf']:>5} {sp['wr']:>5} {sp['mix']:>9} {sp['yrs']:>9} {sp['t-25']:>6} "
                  f"{sp['t-50']:>6} {sp['t-50rs']:>8.0f}  {gate(sp, nulls.get(nk))}")
    print("-" * 118)
    for name in ["i22a_null_a", "i22a_null_b", "i22a_diag_ce", "i22a_diag_pe"]:
        rep, tr, s = data[name]
        if s is None:
            print(f"{name:<16} NO TRADES"); continue
        print(f"{name:<16} {'diag':<11} {s['n']:>5} {s['rs']:>8.0f} {s['t']:>6} "
              f"{s['pf']:>5} {s['wr']:>5} {s['mix']:>9} {s['yrs']:>9} {s['t-25']:>6} "
              f"{s['t-50']:>6} {s['t-50rs']:>8.0f}  non-gating")


if __name__ == "__main__":
    main()
