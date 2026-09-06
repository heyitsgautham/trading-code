#!/usr/bin/env python3
"""I20-a OOS READ (single, pre-registered): docs/PREREG-I20A.md.

Identical pipeline to i20a4 (q75_h6_op base spec) but ONLY entries with
entry_date >= 2025-01-01 are scored. Reports full stats + liquid50 subset
+ 5bp slip sensitivity. NO re-tuning.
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
NOTIONAL = 100_000
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160
Q = 75
H = 6

_STATE = {}


def _get_state():
    if "pit" not in _STATE:
        p = pd.read_parquet(HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet")
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
        _STATE["pit50"] = {y: set(g.nlargest(50, "TTL_TRD_QNTY")["SYMBOL"])
                           for y, g in med.groupby("date")}
        _STATE["panel"] = p
    return _STATE


def run_symbol(args):
    sym, slip = args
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
    dp = st["panel"][st["panel"]["SYMBOL"] == sym][["date", "DELIV_PER"]]
    daily = daily.merge(dp, on="date", how="left")
    daily["ret"] = daily["close"].pct_change()
    daily["vmed"] = daily["volume"].rolling(20, min_periods=10).median()

    opens = daily["open"].to_numpy()
    dates = pd.to_datetime(daily["date"])
    n_days = len(daily)
    dper = daily["DELIV_PER"].to_numpy()
    hi = daily["DELIV_PER"].rolling(60, min_periods=30).quantile(Q / 100.0).to_numpy()
    ok = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.09)
          & daily["DELIV_PER"].notna()
          & (daily["volume"] >= daily["vmed"]) & (dper >= hi))

    trades = []
    for i in np.where(ok.to_numpy())[0]:
        j, x = i + 1, i + 1 + H
        if x >= n_days:
            continue
        e_dt = dates.iloc[j]
        if e_dt < OOS_START:
            continue                      # IS side — not our window
        if sym not in pit.get(e_dt.year, set()):
            continue
        e_px, x_px = opens[j] * (1 + slip), opens[x] * (1 - slip)
        qty = int(NOTIONAL // opens[j])
        if qty <= 0 or not (e_px > 0):
            continue
        bv, sv = qty * e_px, qty * x_px
        trades.append({
            "symbol": sym, "entry_date": str(e_dt.date()),
            "year": int(e_dt.year), "slip_bp": int(slip * 1e4),
            "liq50": sym in st["pit50"].get(e_dt.year, set()),
            "net_bps": round(float(
                1e4 * (sv - bv - FUTURES_RT(bv, sv)) / bv), 2)})
    return trades


def boot_ci(df, n=4000, seed=11):
    rng = np.random.default_rng(seed)
    day_map = df.groupby("entry_date")["net_bps"].mean().to_dict()
    days = np.array(sorted(day_map))
    vals = np.array([day_map[d] for d in days])
    w = len(days)
    starts = rng.integers(0, max(1, w - 9), size=(n, max(1, w // 9)))
    means = np.array([np.concatenate([vals[s:s + 9] for s in starts[k]]).mean()
                      for k in range(n)])
    return (round(float(np.percentile(means, 2.5)), 1),
            round(float(np.percentile(means, 97.5)), 1))


def metrics(df):
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
    losses = bps[bps <= 0].sum()
    pf = bps[bps > 0].sum() / abs(losses) if losses != 0 else float("inf")
    top10 = df.groupby("symbol")["net_bps"].sum().nlargest(10).index
    return {"n": int(len(bps)), "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2),
            "t_ovl": round(float(bps.mean() / se / np.sqrt(H + 1)), 2)
            if se and se > 0 else None,
            "wr": round(float((bps > 0).mean()), 3), "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top10": round(float(
                df[~df["symbol"].isin(top10)]["net_bps"].mean()), 1),
            "block_ci": boot_ci(df)}


if __name__ == "__main__":
    syms = universe("all210")
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol,
                                       [(s, 0.0003) for s in syms],
                                       chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    assert tr.empty or (pd.to_datetime(tr["entry_date"]).min() >= OOS_START), \
        "OOS purity violated"
    tr.to_json(RESULTS_DIR / "i20a_oos_read_trades.json.gz",
               orient="records", compression="gzip")

    out = {"full": metrics(tr)}
    out["liquid50"] = metrics(tr[tr["liq50"]])

    # 5bp/side sensitivity on the same events (recompute costs from gross)
    gross = tr["net_bps"] + 2 * 3 + 10.35      # approx add-back of slip+fut RT
    def net5(g):
        return round(float((g - 2 * 5 - 10.35).mean()), 1)
    out["slip5_mean_full"] = net5(gross)
    out["slip5_mean_liq50"] = net5(gross[tr["liq50"]])

    md = ("# I20-a OOS READ (q75_h6_op, pre-registered PREREG-I20A.md)\n\n"
          f"- FULL PIT-160: {json.dumps(out['full'])}\n"
          f"- LIQUID-50: {json.dumps(out['liquid50'])}\n"
          f"- slip5 mean full/liq50: {out['slip5_mean_full']} / "
          f"{out['slip5_mean_liq50']}\n\n"
          "## Decision rule check\n"
          f"1. mean>20bps: {out['full']['mean'] > 20}\n"
          f"2. block CI lo>0: {out['full']['block_ci'][0] > 0}\n"
          f"3. 2025&2026 positive: "
          f"{out['full']['by_year'].get(2025,-99)>0 and out['full']['by_year'].get(2026,-99)>0}\n"
          f"4. liq50 mean>0: {out['liquid50']['mean'] > 0}\n")
    (RESULTS_DIR / "i20a_oos_read.md").write_text(md)
    (RESULTS_DIR / "i20a_oos_read.json").write_text(json.dumps(out, indent=1))
    print(md)
