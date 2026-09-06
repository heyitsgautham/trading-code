"""I25 signal probe -- what conditioning actually lifts the sweep-fade edge?

Runs ONE permissive config so every sweep survives, dumps per-trade entry-time
features plus raw forward returns, then reports mean forward edge per feature
decile. A grid search asks "which of my 24 guesses wins"; this asks "which
condition carries the edge at all", which is the cheaper question.

    python3.11 backtest/i25_core/i25_probe.py --market fx --split is
"""
import argparse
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

SPLITS = {"is": ("2022-01-01", "2025-01-01"), "oos": ("2025-01-01", "2027-01-01")}

WIDE = dict(sweep_buf=0.0, stop_buf=1.0, W=10, X=10, stop_atr_n=14,
            min_risk_bps=0.0, max_risk_bps=0.0, max_level_age=120,
            max_hold=240, side="both", k=3, min_gap_atr=0.0, target="rr2",
            entry="limit_gap", mode="fade")

FEATS = ["gap_atr", "sweep_depth", "level_age", "disp_bars", "entry_delay",
         "atr_bps", "atr_ratio", "risk_bps"]
COLS = FEATS + ["fwd5", "fwd15", "fwd60", "fwd240", "fwd480", "fwd1440",
                "bps", "tod", "dirn",
                "reason", "hold"]


def _one(mkt, sym, start, end, cfg, sample=0.0, tf=1):
    try:
        b = D.load(mkt, sym, tf=tf)
    except Exception:                          # noqa: BLE001
        return None
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return None
    t = E.run_symbol(b, cfg)
    if t is None:
        return None
    df = pd.DataFrame({c: t[c] for c in COLS})
    df["sym"] = sym
    df["dt"] = t["dt"]
    df["cost"] = C.rt_bps(mkt, sym, float(np.median(t["ent"])))
    if sample and len(df) > 1000:
        # every symbol keeps the same fraction, so cross-symbol weighting is
        # unchanged; this only bounds peak memory on the 2.4M-bar series.
        df = df.iloc[:: max(1, int(1 / sample))].reset_index(drop=True)
    return df


def decile_table(df, feat, ycol, nb=10):
    q = pd.qcut(df[feat], nb, duplicates="drop")
    g = df.groupby(q, observed=True).agg(n=(ycol, "size"), lo=(feat, "min"),
                                         hi=(feat, "max"), y=(ycol, "mean"),
                                         sd=(ycol, "std"))
    g["t"] = g.y / (g.sd / np.sqrt(g.n))
    return g[["n", "lo", "hi", "y", "t"]].round(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--market", required=True, choices=list(D.MARKETS))
    ap.add_argument("--split", default="is", choices=list(SPLITS))
    ap.add_argument("--syms", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--y", default="fwd15")
    ap.add_argument("--mode", default="fade", choices=("fade", "cont"))
    ap.add_argument("--entry", default="limit_gap",
                    choices=("limit_gap", "market_gap", "market_sweep"))
    ap.add_argument("--tf", type=int, default=1, help="bar timeframe in minutes")
    ap.add_argument("--sample", type=float, default=0.0,
                    help="keep this fraction of trades per symbol (memory guard)")
    ap.add_argument("--save", default="")
    a = ap.parse_args()

    syms = a.syms.split(",") if a.syms else D.symbols(a.market)
    if a.limit:
        syms = syms[: a.limit]
    start, end = SPLITS[a.split]
    parts = Parallel(n_jobs=a.jobs, verbose=1)(
        delayed(_one)(a.market, s, start, end, dict(WIDE, mode=a.mode, entry=a.entry),
                      a.sample, a.tf) for s in syms)
    df = pd.concat([p for p in parts if p is not None], ignore_index=True)
    cost = df.cost.mean()

    atr_med = df.atr_bps.median()
    print(f"\n=== {a.market} {a.split} tf={a.tf}m mode={a.mode} entry={a.entry} "
          f"n={len(df)} syms={df.sym.nunique()} cost_rt={cost:.2f}bps "
          f"medATR={atr_med:.2f}bps cost/ATR={cost / atr_med:.2f} ===")
    print("\nUNCONDITIONAL forward edge (bps, gross):")
    for h in ("fwd5", "fwd15", "fwd60", "fwd240", "fwd480", "fwd1440"):
        x = df[h].to_numpy()
        print(f"  {h:7s} mean={x.mean():8.3f}  t={x.mean()/(x.std(ddof=1)/np.sqrt(len(x))):7.2f}"
              f"  vs cost {cost:.2f}")
    print("\nCONDITIONED (deep sweep >p70 AND vol-expansion >p50):")
    m = (df.sweep_depth > df.sweep_depth.quantile(0.70)) & \
        (df.atr_ratio > df.atr_ratio.quantile(0.50))
    sub = df[m]
    for h in ("fwd15", "fwd60", "fwd240", "fwd480", "fwd1440"):
        x = sub[h].to_numpy()
        if len(x) < 10:
            continue
        print(f"  {h:7s} n={len(x):8d} mean={x.mean():8.3f}  "
              f"t={x.mean()/(x.std(ddof=1)/np.sqrt(len(x))):7.2f}  vs cost {cost:.2f}")

    print(f"\nby side: long n={(df.dirn==1).sum()} {df[df.dirn==1][a.y].mean():.3f} | "
          f"short n={(df.dirn==-1).sum()} {df[df.dirn==-1][a.y].mean():.3f}")

    for f in FEATS:
        if df[f].nunique() < 3:
            continue
        print(f"\n--- {a.y} by {f} decile ---")
        print(decile_table(df, f, a.y).to_string())

    print(f"\n--- {a.y} by hour-of-day ---")
    g = df.groupby("tod").agg(n=(a.y, "size"), y=(a.y, "mean"), sd=(a.y, "std"))
    g["t"] = (g.y / (g.sd / np.sqrt(g.n))).round(2)
    print(g[["n", "y", "t"]].round(3).to_string())

    if a.save:
        df.to_parquet(a.save, index=False)
        print(f"\nsaved {a.save}")


if __name__ == "__main__":
    main()
