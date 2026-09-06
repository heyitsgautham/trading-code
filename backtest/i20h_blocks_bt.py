#!/usr/bin/env python3
"""I20-h: block/bulk-deal print detection from 1m data -> overnight/multi-day
continuation (LONG futures).

Microstructure basis (Agarwalla & Pandey, IIMA): NSE block purchases show
temporary impact > permanent impact - price over-moves on the print and keeps
drifting as the temporary component decays.

Detection (per symbol-day, closed data):
  a minute bar where traded value = volume*close >= MIN_VALUE rupees
  AND bar volume >= SHARE of that day's total volume
  AND minute close > minute open (buy-side print)
Trade: long next session open; exit open of session entry+h.
Grid: SHARE {0.03,0.05} x MIN_VALUE {2e7,5e7} x H {1,3}.
PIT-160 by entry year; futures_rt + 3bp/side slip; Rs 1L notional.
IS LOCKOUT: entries >= 2025-01-01 skipped.
"""
import json
import os
import sys
from pathlib import Path
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, universe

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL, SLIP = 100_000, 0.0003
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
OOS_START = pd.Timestamp("2025-01-01")
SHARES = [0.03, 0.05]
MINVALS = [2e7, 5e7]
HOLDS = [1, 3]

_STATE = {}


def _get_state():
    if "pit" not in _STATE:
        p = pd.read_parquet(DPER_CACHE)
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(160, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
    return _STATE


def run_symbol(sym):
    pit = _get_state()["pit"]
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return []
    if len(raw) < 20000:
        return []
    df = raw.copy()
    df["date"] = df["datetime"].dt.normalize()
    df["value"] = df["volume"] * df["close"]
    day_vol = df.groupby("date")["volume"].transform("sum")
    df["volshare"] = df["volume"] / day_vol

    opens_by_day = df.groupby("date")["open"].first()
    dates_idx = opens_by_day.index.to_numpy()
    opens_arr = opens_by_day.to_numpy()
    pos_of_day = {ts: k for k, ts in enumerate(opens_by_day.index)}

    # candidate print minutes (buy side only)
    cand = df[(df["value"] >= MINVALS[0]) & (df["volshare"] >= SHARES[0])
              & (df["close"] > df["open"])]
    trades = []
    for d, grp in cand.groupby("date"):
        k = pos_of_day.get(d)
        if k is None or k + 1 >= len(dates_idx):
            continue
        e_dt = pd.Timestamp(dates_idx[k + 1])
        if e_dt >= OOS_START:
            continue
        yr = e_dt.year
        if sym not in pit.get(yr, set()):
            continue
        maxshare = float(grp["volshare"].max())
        maxval = float(grp["value"].max())
        for SHARE in SHARES:
            if maxshare < SHARE:
                continue
            for MV in MINVALS:
                if maxval < MV:
                    continue
                j = k + 1
                for H in HOLDS:
                    x = j + H
                    if x >= len(dates_idx):
                        continue
                    e_px = opens_arr[j] * (1 + SLIP)
                    x_px = opens_arr[x] * (1 - SLIP)
                    qty = int(NOTIONAL // opens_arr[j])
                    if qty <= 0 or not (e_px > 0):
                        continue
                    bv, sv = qty * e_px, qty * x_px
                    trades.append({
                        "arm": f"s{SHARE}_v{int(MV/1e6)}cr_h{H}",
                        "symbol": sym,
                        "sig_date": str(pd.Timestamp(d).date()),
                        "entry_date": str(e_dt.date()), "year": yr,
                        "exit_date": str(pd.Timestamp(dates_idx[x]).date()),
                        "net_bps": round(float(
                            1e4 * (sv - bv - FUTURES_RT(bv, sv)) / bv), 2)})
    return trades


def main():
    syms = universe("all210")
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    assert tr.empty or (pd.to_datetime(tr["entry_date"]).max() < OOS_START)
    tr.to_json(RESULTS_DIR / "i20h_blocks_is_trades.json.gz",
               orient="records", compression="gzip")

    def boot_ci(x, n=2000, seed=9):
        rng = np.random.default_rng(seed)
        m = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
        return (round(float(np.percentile(m, 2.5)), 1),
                round(float(np.percentile(m, 97.5)), 1))

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        bps = gdf["net_bps"].to_numpy()
        se = bps.std(ddof=1) / np.sqrt(len(bps))
        losses = bps[bps <= 0].sum()
        pf = bps[bps > 0].sum() / abs(losses) if losses else float("inf")
        top10 = gdf.groupby("symbol")["net_bps"].sum().nlargest(10).index
        by = {int(y): round(float(v["net_bps"].mean()), 1)
              for y, v in gdf.groupby("year")}
        blocks[arm] = {"n": int(len(bps)),
                       "mean": round(float(bps.mean()), 1),
                       "t": round(float(bps.mean() / se), 2),
                       "wr": round(float((bps > 0).mean()), 3),
                       "pf": round(float(pf), 2), "by_year": by,
                       "excl_top10": round(float(
                           gdf[~gdf["symbol"].isin(top10)]["net_bps"]
                           .mean()), 1),
                       "boot_ci": list(boot_ci(bps))}
        m = blocks[arm]
        rows.append(f"| {arm} | {m['n']} | {m['mean']} | {m['t']} | "
                    f"{m['wr']} | {m['pf']} | {by.get(2022,'-')} | "
                    f"{by.get(2023,'-')} | {by.get(2024,'-')} | "
                    f"{m['excl_top10']} | {m['boot_ci'][0]},{m['boot_ci'][1]} |")
    md = ("# I20-h block-print continuation IS sweep\n\n"
          "| arm | n | mean | t | WR | PF | 2022 | 2023 | 2024 | exTop10 | bootCI |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|\n" + "\n".join(rows))
    (RESULTS_DIR / "i20h_blocks_is.md").write_text(md)
    (RESULTS_DIR / "i20h_blocks_is.json").write_text(json.dumps(blocks,
                                                                indent=1))
    print(md)


if __name__ == "__main__":
    main()
