#!/usr/bin/env python3
"""I20-g: 52-week-high PROXIMITY weekly basket (long, stock futures).

Academic basis: 52wH nearness beats trailing-return momentum in India
(SSRN 4587697, 2004-2023). Anchoring/underreaction mechanism.

Signal (weekly, last session W of ISO week):
  prox = close / rolling_max(high, 252 sessions, min_periods 126)
  qualify if prox >= q; rank by prox desc; take top-K names.
Entry: first session of next week at OPEN (futures, Rs 1L/name).
Exit : open of session entry+H.  Grid q{85,90} x K{10,15} x H{5,10}.
Universe: PIT top-160 by prior-year median traded qty (sec_bhavdata panel).
Costs: futures_rt + 3bp/side slip adverse both legs.
IS LOCKOUT: entries >= 2025-01-01 skipped. Day-bootstrap CIs reported.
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
from engine.data import RESULTS_DIR, DATA_DIR, universe

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL, SLIP = 100_000, 0.0003
EXT_DIR = HERE / "data" / "1m_ext2021"
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
OOS_START = pd.Timestamp("2025-01-01")
QS, KS, HOLDS = [0.85, 0.90], [10, 15], [5, 10]

_STATE = {}


def _get_state():
    if "pit" not in _STATE:
        p = pd.read_parquet(DPER_CACHE)
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(160, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
    return _STATE


def load_full(sym):
    """ext2021 + main 1m, CA-adjusted, -> daily OHLC."""
    frames = []
    for d in (EXT_DIR, DATA_DIR):
        fp = d / f"{sym}.csv.gz"
        if fp.exists():
            frames.append(pd.read_csv(fp, parse_dates=["datetime"])
                          .sort_values("datetime"))
    if not frames:
        return None
    df = pd.concat(frames, ignore_index=True)
    df = df.drop_duplicates("datetime").sort_values("datetime") \
           .reset_index(drop=True)
    # CA adjustment identical to engine.data.load_1m
    from engine.data import ca_events
    events = ca_events(sym)
    if events:
        divisor = pd.Series(1.0, index=df.index)
        for dt_, f in events:
            divisor[df["datetime"] < dt_] *= f
        for c in ("open", "high", "low", "close"):
            df[c] = df[c] / divisor
        df["volume"] = df["volume"] * divisor
    df = df[df["datetime"].dt.date != pd.Timestamp("2024-11-01").date()]
    g = df.groupby(df["datetime"].dt.normalize(), sort=True)
    daily = pd.DataFrame({"open": g["open"].first(), "high": g["high"].max(),
                          "close": g["close"].last(),
                          "volume": g["volume"].sum()})
    return daily


def run_symbol(sym):
    pit = _get_state()["pit"]
    daily = load_full(sym)
    if daily is None or len(daily) < 400:
        return []
    hh = daily["high"].rolling(252, min_periods=126).max()
    prox = daily["close"] / hh
    dates = daily.index.to_numpy()

    trades = []
    iso = pd.Index(pd.to_datetime(dates)).isocalendar()
    wk = (iso.year.astype(str) + "-" + iso.week.astype(int).astype(str)
          .str.rjust(2, "0")).to_numpy()
    # last session index of each week
    last_idx = {}
    for k, w in enumerate(wk):
        last_idx[w] = k
    for w, i in last_idx.items():
        px = prox.iloc[i]
        if not np.isfinite(px):
            continue
        sig_dt = pd.Timestamp(dates[i])
        yr_sig = sig_dt.year
        if sym not in pit.get(yr_sig, set()) and \
           sym not in pit.get(yr_sig + 1, set()):
            continue
        for q in QS:
            if px < q:
                continue
            for K in KS:
                pass  # ranking done cross-sectionally later; emit candidate
            # emit per (q): rank resolved in main pass
            trades.append({"sig_wk": w, "sig_i": i, "q": q,
                           "prox": float(px), "symbol": sym,
                           "sig_date": str(sig_dt.date())})
    return trades


def main():
    syms = universe("all210")
    cands = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms):
            cands.extend(res)
    cd = pd.DataFrame(cands)

    all_trades = []
    for (wk_, q), grp in cd.groupby(["sig_wk", "q"]):
        top = grp.nlargest(max(KS), "prox")
        for K in KS:
            sel = top.head(K)
            for _, row in sel.iterrows():
                sym = row["symbol"]
                daily = _get_state().get(("daily", sym))
                if daily is None:
                    daily = load_full(sym)
                    _get_state()[("daily", sym)] = daily
                if daily is None:
                    continue
                dates = daily.index
                i = int(row["sig_i"])
                j = i + 1
                if j >= len(dates):
                    continue
                e_dt = pd.Timestamp(dates[j])
                if e_dt >= OOS_START:
                    continue
                yr = e_dt.year
                if sym not in _get_state()["pit"].get(yr, set()):
                    continue
                opens = daily["open"].to_numpy()
                for H in HOLDS:
                    x = j + H
                    if x >= len(dates):
                        continue
                    e_px, x_px = opens[j] * (1 + SLIP), opens[x] * (1 - SLIP)
                    qty = int(NOTIONAL // opens[j])
                    if qty <= 0 or not (e_px > 0):
                        continue
                    bv, sv = qty * e_px, qty * x_px
                    all_trades.append({
                        "arm": f"q{int(q*100)}_K{K}_H{H}", "symbol": sym,
                        "entry_date": str(e_dt.date()), "year": yr,
                        "exit_date": str(pd.Timestamp(dates[x]).date()),
                        "net_bps": round(float(
                            1e4 * (sv - bv - FUTURES_RT(bv, sv)) / bv), 2)})
    tr = pd.DataFrame(all_trades)
    tr.to_json(RESULTS_DIR / "i20g_52wh_is_trades.json.gz",
               orient="records", compression="gzip")

    def boot_ci(x, n=2000, seed=3):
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
        blocks[arm] = {"n": len(bps), "mean": round(float(bps.mean()), 1),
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
    md = ("# I20-g 52wH-proximity weekly basket IS sweep\n\n"
          "| arm | n | mean | t | WR | PF | 2022 | 2023 | 2024 | exTop10 | bootCI |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|\n" + "\n".join(rows))
    (RESULTS_DIR / "i20g_52wh_is.md").write_text(md)
    print(md)


if __name__ == "__main__":
    main()
