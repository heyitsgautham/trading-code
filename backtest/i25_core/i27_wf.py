"""I27 -- walk-forward configuration switching on the sweep signal.

I25 and I26 both died the same way: the config that won in-sample lost
out-of-sample, and the family IS had REJECTED topped the OOS table. I read that
as "only identifiable in hindsight". That inference is wrong if regimes persist,
because then trailing data identifies the regime without any hindsight at all.

This trades that directly. Every REBAL days, score each candidate on the trailing
LOOKBACK days using ONLY trades that had already CLOSED by the decision instant,
pick the best, and trade it for the next block. No trade anywhere in the track
uses information from its own future.

Baselines printed alongside: always-fade and always-cont, the two fixed-config
strategies whose failure motivated this.
"""
import os
import sys

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))
import i25_costs as C      # noqa: E402
import i25_data as D       # noqa: E402
import i25_engine as E     # noqa: E402
import i25_run as R        # noqa: E402

TF = 15
FULL = ("2022-01-01", "2027-01-01")
BASE = dict(R.BASE, k=3, min_gap_atr=0.0, entry="market_sweep", sweep_buf=0.0,
            min_sweep_depth=2.0, min_atr_ratio=1.0, side="both",
            stop_buf=5.0, max_hold=30, max_level_age=120, target="time")
CANDIDATES = {"fade": dict(BASE, mode="fade"), "cont": dict(BASE, mode="cont")}


def _one(sym):
    b = D.load("crypto", sym, tf=TF)
    b = b.slice(*FULL)
    if b is None or len(b) < 500:
        return None
    out = []
    for name, cfg in CANDIDATES.items():
        t = E.run_symbol(b, cfg)
        if t is None or len(t["bps"]) == 0:
            continue
        cost = C.rt_bps("crypto", sym, float(np.median(t["ent"])))
        out.append(pd.DataFrame(dict(
            cand=name, sym=sym, ent=t["dt"], ex=b.dt[t["ex_i"]],
            net=t["bps"] - cost, dirn=t["dirn"])))
    return pd.concat(out, ignore_index=True) if out else None


def walk_forward(df, lookback, rebal, warmup_days=180):
    """Pick the candidate with the best trailing net, re-decided every `rebal` days."""
    t0 = df.ent.min() + pd.Timedelta(days=warmup_days)
    tend = df.ent.max()
    edges = pd.date_range(t0, tend + pd.Timedelta(days=rebal), freq=f"{rebal}D")
    picks, taken = [], []
    for a, bnd in zip(edges[:-1], edges[1:]):
        # decision uses only trades CLOSED strictly before the block opens
        hist = df[(df.ex < a) & (df.ent >= a - pd.Timedelta(days=lookback))]
        if len(hist) < 50:
            continue
        score = hist.groupby("cand").net.mean()
        pick = score.idxmax()
        blk = df[(df.cand == pick) & (df.ent >= a) & (df.ent < bnd)]
        picks.append((a, pick, round(float(score.max()), 1), len(blk)))
        taken.append(blk)
    return (pd.concat(taken, ignore_index=True) if taken else pd.DataFrame()), picks


def stats(x, label):
    if len(x) < 3:
        return f"{label:22s} n={len(x):6d}  (too few)"
    t = x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))
    up, dn = x[x > 0].sum(), -x[x < 0].sum()
    pf = up / dn if dn > 0 else np.inf
    return (f"{label:22s} n={len(x):6d}  net={x.mean():+7.2f} bps  t={t:6.2f}  "
            f"PF={pf:5.3f}  win={np.mean(x > 0):5.1%}")


def main():
    parts = [p for p in Parallel(n_jobs=6)(
        delayed(_one)(s) for s in D.symbols("crypto")) if p is not None]
    df = pd.concat(parts, ignore_index=True).sort_values("ent").reset_index(drop=True)
    df["ent"] = pd.to_datetime(df.ent)
    df["ex"] = pd.to_datetime(df.ex)
    print(f"loaded {len(df)} candidate-trades, {df.sym.nunique()} coins, "
          f"{df.ent.min().date()}..{df.ent.max().date()}\n")

    for cand in CANDIDATES:
        print(stats(df[df.cand == cand].net.to_numpy(), f"always-{cand}"))
    print()
    for lookback, rebal in ((90, 30), (180, 30), (180, 60), (365, 90)):
        wf, picks = walk_forward(df, lookback, rebal)
        if len(wf) == 0:
            continue
        print(stats(wf.net.to_numpy(), f"WF lb{lookback} rb{rebal}"))
        yr = pd.DatetimeIndex(wf.ent).year
        per = "  ".join(f"{y}:{wf.net.to_numpy()[yr == y].mean():+.0f}"
                        for y in sorted(set(yr)))
        flips = sum(1 for i in range(1, len(picks)) if picks[i][1] != picks[i - 1][1])
        print(f"{'':24s}per-year {per}   blocks={len(picks)} flips={flips}")
    return df


if __name__ == "__main__":
    main()
