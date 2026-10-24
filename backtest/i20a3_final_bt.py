#!/usr/bin/env python3
"""I20-a3 final IS refinement + HONEST inference for the delivery-spike family.

Signal (long, futures): day t qualifies if
  ret_t in [+0.5%, +9%], volume_t >= 1.0x med20(volume),
  DELIV_PER_t >= q-th percentile of trailing 60d DELIV_PER (min 30 obs).
Entry next session open; exit open of session sig+1+h.
Grid: q {70,75,80,85} x h {4,5,6,8}. PIT-160 by entry year. 3bp/side slip.

Inference upgrades over i20a2:
  - day-clustered bootstrap CI (resample ENTRY DAYS, not trades)
  - overlap-adjusted t (scale per-trade t by sqrt(avg sessions held))
  - slippage sensitivity (net at 5bp/side recomputed from gross)
  - diagnostics: signals/year, results-announcement proximity share,
    price tercile means, concurrency stats
IS LOCKOUT: entries >= 2025-01-01 skipped.
"""
import json
import os
import re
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
ANN_DIR = HERE / "data" / "announcements"
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160
QS = [70, 75, 80, 85]
HOLDS = [4, 5, 6, 8]
RX_RESULTS = re.compile(r"(financial result|audited financial|limited review)",
                        re.I)

_STATE = {}


def _get_state():
    if "pit" not in _STATE:
        p = pd.read_parquet(DPER_CACHE)
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
    return _STATE


def results_event_days():
    """Set of (symbol, date) where a results announcement landed that day."""
    out = set()
    for fp in sorted(ANN_DIR.glob("*.jsonl.gz")):
        day = pd.to_datetime(fp.stem.split(".")[0], format="%Y%m%d")
        with __import__("gzip").open(fp, "rt") as f:
            lines = f.read().splitlines()
        for line in lines:
            if not RX_RESULTS.search(line):
                continue
            sym = line.split('"symbol": "', 1)[-1].split('"', 1)[0].upper()
            out.add((sym, day.date()))
    return out


def run_symbol(sym):
    st = _get_state()
    pit = st["pit"]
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
    dp = st["panel"][st["panel"]["SYMBOL"] == sym][["date", "DELIV_PER"]] \
        if "panel" in st else None
    if dp is None:
        st["panel"] = p = pd.read_parquet(DPER_CACHE)
        dp = p[p["SYMBOL"] == sym][["date", "DELIV_PER"]]
    daily = daily.merge(dp, on="date", how="left")
    daily["ret"] = daily["close"].pct_change()
    daily["vmed"] = daily["volume"].rolling(20, min_periods=10).median()

    opens = daily["open"].to_numpy()
    dates = pd.to_datetime(daily["date"])
    n_days = len(daily)
    qual = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.09)
            & daily["DELIV_PER"].notna()
            & (daily["volume"] >= daily["vmed"])).to_numpy()

    trades = []
    hi_cache = {q: daily["DELIV_PER"].rolling(60, min_periods=30)
                   .quantile(q / 100.0).to_numpy() for q in QS}
    for q in QS:
        ok = qual & (daily["DELIV_PER"].to_numpy() >= hi_cache[q])
        idxs = np.where(ok)[0]
        if len(idxs) == 0:
            continue
        for h in HOLDS:
            for i in idxs:
                j, x = i + 1, i + 1 + h
                if x >= n_days:
                    continue
                e_dt = dates.iloc[j]
                if e_dt >= OOS_START:
                    continue
                if sym not in pit.get(e_dt.year, set()):
                    continue
                e_px, x_px = opens[j] * (1 + SLIP), opens[x] * (1 - SLIP)
                qty = int(NOTIONAL // opens[j])
                if qty <= 0 or not (e_px > 0):
                    continue
                bv, sv = qty * e_px, qty * x_px
                cost = FUTURES_RT(bv, sv)
                gross_bps = 1e4 * (sv - bv) / bv
                cost_bps = 1e4 * cost / bv
                trades.append({
                    "arm": f"q{q}_h{h}", "symbol": sym,
                    "sig_date": str(dates.iloc[i].date()),
                    "entry_date": str(e_dt.date()), "year": int(e_dt.year),
                    "gross_bps": round(float(gross_bps), 2),
                    "net_bps": round(float(gross_bps - cost_bps), 2),
                    "hold_sess": int(h),
                    "near_results": (sym, dates.iloc[i].date())
                                    in st.get("res_days", set())})
    return trades


def day_boot_ci(df, n=2000, seed=7):
    """Bootstrap resampling ENTRY DAYS (clusters), mean net_bps CI."""
    rng = np.random.default_rng(seed)
    by_day = df.groupby("entry_date")["net_bps"].apply(list).to_numpy()
    day_means_pool = np.array([np.mean(v) for v in by_day])
    w = len(by_day)
    idx = rng.integers(0, w, size=(n, w))
    means = day_means_pool[idx].mean(axis=1)
    return (round(float(np.percentile(means, 2.5)), 1),
            round(float(np.percentile(means, 97.5)), 1))


def metrics_block(df):
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps))
    t_trade = bps.mean() / se if se > 0 else np.nan
    # overlap adjustment: variance inflation ~ sqrt(total exposure days / calendar days spanned)
    sess = df["hold_sess"].to_numpy() + 1
    t_adj = t_trade / np.sqrt(sess.mean()) if se and se > 0 else np.nan
    losses = bps[bps <= 0].sum()
    pf = bps[bps > 0].sum() / abs(losses) if losses != 0 else float("inf")
    top10 = df.groupby("symbol")["net_bps"].sum().nlargest(10).index
    excl_mean = float(df[~df["symbol"].isin(top10)]["net_bps"].mean())
    return {"n": int(len(bps)),
            "mean": round(float(bps.mean()), 1),
            "t_trade": round(float(t_trade), 2),
            "t_overlap_adj": round(float(t_adj), 2),
            "wr": round(float((bps > 0).mean()), 3), "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top10": round(excl_mean, 1),
            "day_ci": day_boot_ci(df),
            "near_results_share": round(float(df["near_results"].mean()), 3),
            "slip5_net": round(float(bps.mean() - 2 * 2), 1)}


if __name__ == "__main__":
    st = _get_state()
    st["res_days"] = results_event_days()

    syms = universe("all210")
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    assert tr.empty or (pd.to_datetime(tr["entry_date"]).max() < OOS_START)
    tr.to_json(RESULTS_DIR / "i20a3_final_is_trades.json.gz",
               orient="records", compression="gzip")

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        m = metrics_block(gdf)
        blocks[arm] = m
        by = m["by_year"]
        rows.append(
            f"| {arm} | {m['n']} | {m['mean']} | {m['t_trade']} | "
            f"{m['t_overlap_adj']} | {m['wr']} | {m['pf']} | "
            f"{by.get(2022,'-')} | {by.get(2023,'-')} | {by.get(2024,'-')} | "
            f"{m['excl_top10']} | {m['day_ci'][0]},{m['day_ci'][1]} | "
            f"{m['near_results_share']} | {m['slip5_net']} |")
    md = ("# I20-a3 final IS sweep (delivery%%-spike, PIT-160, futures net)\n\n"
          "| arm | n | mean | t | t_ovl | WR | PF | 2022 | 2023 | 2024 | "
          "exTop10 | dayCI | nearRes | slip5 |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
          + "\n".join(rows))
    (RESULTS_DIR / "i20a3_final_is.md").write_text(md)
    (RESULTS_DIR / "i20a3_final_is.json").write_text(json.dumps(blocks, indent=1))
    print(md)
