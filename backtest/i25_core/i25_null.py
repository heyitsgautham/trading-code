"""N0 control: does the sweep signal beat a random long entry matched on it?

A long-only crypto book with a 7.5h hold in 2023-24 can make money by simply
being exposed. This draws the SAME number of long entries per coin, with the
same hold and the same exit machinery, at random bars, and reports the gap.
Two prior repo families (I20-g, I20-h) died exactly here.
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

# I26 locked candidate: regime-conditional side, both sides in scope.
CFG = dict(R.BASE, k=3, min_gap_atr=0.0, entry="market_sweep", mode="fade",
           sweep_buf=0.0, min_sweep_depth=2.0, min_atr_ratio=1.0, side="both",
           regime_n=960, target="time", stop_buf=5.0, max_hold=30,
           max_level_age=120)
TF, NDRAW = 15, 200


def _one(sym, start, end, seed):
    b = D.load("crypto", sym, tf=TF)
    b = b.slice(start, end)
    if b is None or len(b) < 500:
        return None
    real = E.run_symbol(b, CFG)
    if real is None or len(real["bps"]) < 5:
        return None
    n = len(real["bps"])
    cost = C.rt_bps("crypto", sym, float(np.median(real["ent"])))
    hold = CFG["max_hold"]
    rng = np.random.default_rng(seed)
    dirn = real["dirn"]          # preserve the real long/short mix exactly
    nulls = []
    for _ in range(NDRAW):
        ent = np.sort(rng.integers(1, len(b) - hold - 2, size=n))
        d = rng.permutation(dirn)
        # same exit machinery, same stop distance, same clock, same side mix
        sl = np.where(d == 1, b.o[ent] - CFG["stop_buf"] * b.atr[ent],
                      b.o[ent] + CFG["stop_buf"] * b.atr[ent])
        tp = np.where(d == 1, b.o[ent] * 1e6, -b.o[ent] * 1e6)
        xi, xp, _r = E.resolve(b, ent, b.o[ent], sl, tp, d, hold)
        nulls.append(float(np.mean(d * (xp - b.o[ent]) / b.o[ent] * 1e4) - cost))
    # keep every draw: the aggregate null band must be built from aggregate
    # draws, not from an average of per-coin percentiles (which is far wider).
    return dict(sym=sym, n=n, real=float(np.mean(real["bps"]) - cost),
                draws=np.asarray(nulls))


WINDOWS = {"2025": ("2025-01-01", "2026-01-01"),
           "2026": ("2026-01-01", "2027-01-01"),
           "2022": ("2022-01-01", "2023-01-01"),
           "2023": ("2023-01-01", "2024-01-01"),
           "2024": ("2024-01-01", "2025-01-01")}


def main(split="is"):
    start, end = WINDOWS.get(split, R.SPLITS.get(split, R.SPLITS["is"]))
    syms = D.symbols("crypto")
    res = [r for r in Parallel(n_jobs=6)(
        delayed(_one)(s, start, end, 1000 + i) for i, s in enumerate(syms)) if r]
    ns = np.array([r["n"] for r in res], float)
    w = ns / ns.sum()
    real = float(sum(w[i] * res[i]["real"] for i in range(len(res))))
    # one aggregate null per draw
    agg = np.vstack([r["draws"] for r in res])          # coins x draws
    agg_null = (agg * w[:, None]).sum(0)                # draws
    lo, hi = np.percentile(agg_null, [2.5, 97.5])
    z = (real - agg_null.mean()) / agg_null.std(ddof=1)
    print(f"\n=== N0 random-entry null, crypto {TF}m, {split} "
          f"({NDRAW} draws/coin, {len(res)} coins, n={int(ns.sum())}) ===")
    print(f"  REAL signal net       {real:+8.2f} bps/trade")
    print(f"  random-entry null     {agg_null.mean():+8.2f} bps/trade "
          f"[95% band {lo:+.2f} .. {hi:+.2f}]")
    print(f"  EDGE OVER NULL        {real - agg_null.mean():+8.2f} bps/trade  (z = {z:.2f})")
    print(f"  outside null 95% band: {real > hi}")
    return real, float(agg_null.mean())


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "is")
