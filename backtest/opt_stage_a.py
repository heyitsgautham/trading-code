#!/usr/bin/env python3
"""Options strategy - Stage A: find spot triggers with BIG same-day continuation.

Option buying needs the underlying to keep moving hard the same day (theta +
spread + charges cost ~1.5-2.5% of premium daily). This stage measures, on
IN-SAMPLE data only (< 2025-01-01), the continuation-to-15:15 after:

  T1 momentum-by-time: |move from prev close| >= X% at checkpoint (10:15 /
     11:15 / 12:15) with relative volume >= R
  T2 opening-range breakout: price crosses first-30-min high/low between
     10:00-12:00 with rvol filter

Universe: top-60 F&O stocks by median daily turnover (options are only
tradeable there). Output: bucket table (n, mean/median continuation in bps in
trigger direction, win%) -> pick triggers for the option simulator.
"""
import json

import numpy as np
import pandas as pd

from backtest import DATA_DIR, RESULTS_DIR, load_1m, resample

IS_END = "2025-01-01"
CHECKPOINTS = ("10:15", "11:15", "12:15")
MOVES = (1.5, 2.5, 4.0)          # |% from prev close| at checkpoint
RVOLS = (1.5, 2.5)               # day-so-far volume vs 20d same-fraction avg
SQ = "15:15"


def liquid_universe(n=60):
    cache = RESULTS_DIR / "liquid_universe.json"
    if cache.exists():
        return json.loads(cache.read_text())[:n]
    turn = {}
    for f in sorted(DATA_DIR.glob("*.csv.gz")):
        sym = f.name[:-7]
        df = load_1m(sym)
        day_turn = (df["volume"] * df["close"]).groupby(
            df["datetime"].dt.date).sum()
        turn[sym] = float(day_turn.median())
    ranked = sorted(turn, key=turn.get, reverse=True)
    cache.write_text(json.dumps(ranked))
    return ranked[:n]


def day_frames(sym):
    df = resample(load_1m(sym), 15)
    df = df[df["datetime"] < IS_END].reset_index(drop=True)
    df["date"] = df["datetime"].dt.date
    df["t"] = df["datetime"].dt.strftime("%H:%M")
    return df


def main():
    syms = liquid_universe()
    print(f"universe: top {len(syms)} by turnover: {syms[:10]}...", flush=True)
    rows_t1, rows_t2 = [], []
    for k, sym in enumerate(syms, 1):
        df = day_frames(sym)
        days = list(df.groupby("date", sort=True))
        # 20d rolling avg of full-day volume for rvol baseline
        dayvol = pd.Series({d: g["volume"].sum() for d, g in days})
        avgvol = dayvol.rolling(20).mean().shift(1)
        prev_close = pd.Series({d: g["close"].iloc[-1] for d, g in days}).shift(1)
        for d, g in days:
            pc, av = prev_close.get(d), avgvol.get(d)
            if not (pc and av) or np.isnan(pc) or np.isnan(av):
                continue
            g = g.reset_index(drop=True)
            sq = g[g["t"] >= SQ]
            if sq.empty:
                continue
            sq_px = float(sq["open"].iloc[0])
            cumv = g["volume"].cumsum()
            frac = (np.arange(len(g)) + 1) / 25.0
            # T1 checkpoints
            for cp in CHECKPOINTS:
                idx = g.index[g["t"] == cp]
                if len(idx) == 0:
                    continue
                i = idx[0]
                px = float(g["close"].iloc[i])
                mv = (px - pc) / pc * 100
                rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
                cont = np.sign(mv) * (sq_px - px) / px * 1e4
                rows_t1.append((cp, abs(mv), rv, cont, d.strftime("%Y")))
            # T2 ORB: first 2 bars = opening range
            if len(g) < 12:
                continue
            orh = g["high"].iloc[:2].max()
            orl = g["low"].iloc[:2].min()
            for i in range(3, len(g)):
                if not ("10:00" <= g["t"].iloc[i] <= "12:00"):
                    continue
                rv = cumv.iloc[i] / (av * frac[i]) if av > 0 else 0
                if g["close"].iloc[i] > orh and g["close"].iloc[i - 1] <= orh:
                    px = float(g["close"].iloc[i])
                    rows_t2.append(("up", rv, (sq_px - px) / px * 1e4, d.strftime("%Y")))
                    break
                if g["close"].iloc[i] < orl and g["close"].iloc[i - 1] >= orl:
                    px = float(g["close"].iloc[i])
                    rows_t2.append(("dn", rv, -(sq_px - px) / px * 1e4, d.strftime("%Y")))
                    break
        if k % 15 == 0 or k == len(syms):
            print(f"  ({k}/{len(syms)}) {sym}", flush=True)

    t1 = pd.DataFrame(rows_t1, columns=["cp", "absmv", "rvol", "cont", "yr"])
    t2 = pd.DataFrame(rows_t2, columns=["dirn", "rvol", "cont", "yr"])

    print("\n== T1: momentum-by-time -> continuation to 15:15 (IS, bps in trigger dir) ==")
    print(f"{'checkpoint':10} {'|move|>=':>8} {'rvol>=':>7} {'n':>7} "
          f"{'mean':>8} {'median':>8} {'win%':>6}")
    for cp in CHECKPOINTS:
        for mv in MOVES:
            for rv in RVOLS:
                s = t1[(t1["cp"] == cp) & (t1["absmv"] >= mv) & (t1["rvol"] >= rv)]["cont"]
                if len(s) < 30:
                    continue
                print(f"{cp:10} {mv:>7.1f}% {rv:>7.1f} {len(s):>7,} "
                      f"{s.mean():>+8.1f} {s.median():>+8.1f} "
                      f"{100 * (s > 0).mean():>5.1f}")
    print("\n== T2: opening-range breakout (10:00-12:00) ==")
    for rv in (1.0, 1.5, 2.5):
        s = t2[t2["rvol"] >= rv]["cont"]
        if len(s) < 30:
            continue
        print(f"  rvol>={rv:3.1f}  n={len(s):6,}  mean {s.mean():+7.1f}  "
              f"median {s.median():+7.1f}  win {100 * (s > 0).mean():4.1f}%")
    t1.to_csv(RESULTS_DIR / "opt_t1_measure.csv.gz", index=False, compression="gzip")
    t2.to_csv(RESULTS_DIR / "opt_t2_measure.csv.gz", index=False, compression="gzip")


if __name__ == "__main__":
    main()
