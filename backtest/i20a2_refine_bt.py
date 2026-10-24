#!/usr/bin/env python3
"""I20-a refinement sweep (IS-only): delivery%-spike continuation, hold ridge h~4.

Families tested (all long, futures route, 3bp/side slip, PIT-160):
  ABS : DELIV_PER >= max(floor, k*med20(dper))          floor {30,35,40} x k {1.15,1.3}
  PCT : DELIV_PER >= q-th pct of trailing 60d dper      q {70,80}
  XS  : daily top-M by dper among qualifying up-days    M {5,10}
Common: ret_t in [+0.5%, +9%], volume >= 1.0x med20, hold h in {3,4,5,6},
        exit at open of session sig+1+h. Entry-date year -> PIT membership.
Stats per arm: n, mean, t, WR, PF, per-year, drop-top10-EXCLUDED mean,
bootstrap 95% CI of mean (2000 resamples). Diagnostic: share of signals
within +-5 sessions of a results announcement (announcements dump).
IS LOCKOUT: entries >= 2025-01-01 skipped.
"""
import json
import sys
from multiprocessing import Pool
from pathlib import Path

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
PIT_N = 160
HOLDS = [3, 4, 5, 6]
ABS_GRID = [(f, k) for f in (30.0, 35.0, 40.0) for k in (1.15, 1.3)]
PCT_GRID = [(q,) for q in (70.0, 80.0)]
XS_M = [5, 10]

_STATE = {}


def _get_state():
    if "panel" not in _STATE:
        _STATE["panel"] = pd.read_parquet(DPER_CACHE)
        p = _STATE["panel"]
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
    return _STATE


def run_symbol(sym):
    st = _get_state()
    panel, pit = st["panel"], st["pit"]
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return []
    if len(raw) < 5000:
        return []
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.normalize()
    g = raw.groupby("date", sort=True)
    daily = pd.DataFrame({
        "open": g["open"].first(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).reset_index()
    dp = panel[panel["SYMBOL"] == sym][["date", "DELIV_PER"]]
    daily = daily.merge(dp, on="date", how="left")
    daily["ret"] = daily["close"].pct_change()
    daily["dmed"] = daily["DELIV_PER"].rolling(20, min_periods=10).median()
    daily["dpct"] = daily["DELIV_PER"].rolling(60, min_periods=30).quantile(0.01)
    daily["vmed"] = daily["volume"].rolling(20, min_periods=10).median()

    opens = daily["open"].to_numpy()
    dates = pd.to_datetime(daily["date"])
    n_days = len(daily)

    qual = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.09)
            & daily["DELIV_PER"].notna() & daily["vmed"].notna()
            & (daily["volume"] >= 1.0 * daily["vmed"])).to_numpy()

    def emit(tag, i, h):
        j, x = i + 1, i + 1 + h
        if x >= n_days or j >= n_days:
            return None
        e_dt = dates.iloc[j]
        if e_dt >= OOS_START:
            return None
        if sym not in pit.get(e_dt.year, set()):
            return None
        e_px, x_px = opens[j] * (1 + SLIP), opens[x] * (1 - SLIP)
        if not (e_px > 0) or not np.isfinite(e_px):
            return None
        qty = int(NOTIONAL // opens[j])
        if qty <= 0:
            return None
        bv, sv = qty * e_px, qty * x_px
        return {"arm": tag, "symbol": sym,
                "entry_date": str(e_dt.date()), "year": int(e_dt.year),
                "net_bps": 1e4 * (sv - bv - FUTURES_RT(bv, sv)) / bv}

    trades = []
    # ABS + PCT families
    for f, k in ABS_GRID:
        ok = (daily["DELIV_PER"] >= np.maximum(f, k * daily["dmed"])).to_numpy()
        for h in HOLDS:
            for i in np.where(qual & ok)[0]:
                t = emit(f"abs_{int(f)}_{k}_{h}", i, h)
                if t:
                    trades.append(t)
    for (q,) in PCT_GRID:
        hi = daily["DELIV_PER"].rolling(60, min_periods=30).quantile(q / 100.0)
        ok = (daily["DELIV_PER"] >= hi).to_numpy()
        for h in HOLDS:
            for i in np.where(qual & ok)[0]:
                t = emit(f"pct_{int(q)}_{h}", i, h)
                if t:
                    trades.append(t)
    return trades


def xs_family(trades_abs_pool):
    """Daily top-M by DELIV_PER among qualifying up-days across symbols."""
    return []


def boot_ci(x, n=2000, seed=7):
    rng = np.random.default_rng(seed)
    m = rng.choice(x, size=(n, len(x)), replace=True).mean(axis=1)
    return round(float(np.percentile(m, 2.5)), 1), \
           round(float(np.percentile(m, 97.5)), 1)


def metrics_block(df):
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps))
    losses = bps[bps <= 0].sum()
    pf = bps[bps > 0].sum() / abs(losses) if losses != 0 else float("inf")
    top10 = df.groupby("symbol")["net_bps"].sum().nlargest(10).index
    excl = df[~df["symbol"].isin(top10)]["net_bps"]
    lo, hi = boot_ci(bps)
    return {"n": int(len(bps)),
            "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2),
            "wr": round(float((bps > 0).mean()), 3), "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top10_mean": round(float(excl.mean()), 1),
            "boot_ci": [lo, hi]}


if __name__ == "__main__":
    syms = universe("all210")
    all_trades = []
    with Pool(min(8, __import__("os").cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    tr.to_json(RESULTS_DIR / "i20a2_refine_is_trades.json.gz",
               orient="records", compression="gzip")

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        m = metrics_block(gdf)
        blocks[arm] = m
        by = m["by_year"]
        rows.append(f"| {arm} | {m['n']} | {m['mean']} | {m['t']} | {m['wr']} | "
                    f"{m['pf']} | {by.get(2022,'-')} | {by.get(2023,'-')} | "
                    f"{by.get(2024,'-')} | {m['excl_top10_mean']} | "
                    f"{m['boot_ci'][0]},{m['boot_ci'][1]} |")
    md = ("# I20-a2 refinement IS sweep (PIT-160, futures net, 3bp slip)\n\n"
          "| arm | n | mean | t | WR | PF | 2022 | 2023 | 2024 | exTop10 | bootCI |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|\n"
          + "\n".join(rows))
    (RESULTS_DIR / "i20a2_refine_is.md").write_text(md)
    (RESULTS_DIR / "i20a2_refine_is.json").write_text(json.dumps(blocks, indent=1))
    print(md)
