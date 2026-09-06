#!/usr/bin/env python3
"""I20-a: Delivery%-spike overnight/multi-day continuation (LONG, stock futures).

Hypothesis: a high-delivery up-day on an NSE F&O name marks institutional
position-building that continues over following sessions. Long next open,
hold h sessions, exit at open. Time exits only (house winners' profile).

IS-ONLY SWEEP (2022-01-01 .. 2025-01-01). OOS untouched — hard lockout below.
Grid (pre-declared):
  dper_floor in {35, 45}          : DELIV_PER >= floor (%)
  ratio_k     in {1.3, 1.6}       : DELIV_PER >= k * median(DELIV_PER, 20d)
  ret band                        : +0.5% <= ret_t <= +9%  (up-day, not limit)
  vmin        in {1.0, 1.5}       : volume_t >= vmin * median(volume, 20d)
  hold h      in {1, 2, 4}        : exit at open of session t+1+h
Universe: PIT-160 (prior-calendar-year median daily turnover from sec_bhavdata).
Costs: futures_rt (post-STT-hike) + 3bp/side slippage. Notional Rs 1L.
"""
import gzip
import json
import os
import sys
from pathlib import Path
from multiprocessing import Pool

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.costs import ROUTES
from engine.data import RESULTS_DIR, load_1m, universe

FUTURES_RT = ROUTES["futures"]["fn"]
NOTIONAL = 100_000
SLIP = 0.0003                      # 3bp/side, adverse both legs
SEC_DIR = HERE / "data" / "sec_bhavdata"
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160

FLOORS = [35.0, 45.0]
KS = [1.3, 1.6]
VMINS = [1.0, 1.5]
HOLDS = [1, 2, 4]

ARMS = [(f, k, v, h) for f in FLOORS for k in KS for v in VMINS for h in HOLDS]


def build_dper_panel():
    if DPER_CACHE.exists():
        return pd.read_parquet(DPER_CACHE)
    rows = []
    files = sorted(SEC_DIR.glob("*.csv.gz"))
    for fp in files:
        try:
            df = pd.read_csv(fp, usecols=["SYMBOL", "DATE1", "TTL_TRD_QNTY",
                                          "DELIV_QTY", "DELIV_PER", "CLOSE_PRICE"],
                             dtype={"SYMBOL": str})
        except Exception:
            continue
        df["date"] = pd.to_datetime(df["DATE1"].str.strip(), format="%d-%b-%Y")
        df["SYMBOL"] = df["SYMBOL"].str.strip()
        df["DELIV_PER"] = pd.to_numeric(df["DELIV_PER"], errors="coerce")
        df["TTL_TRD_QNTY"] = pd.to_numeric(df["TTL_TRD_QNTY"], errors="coerce")
        rows.append(df[["SYMBOL", "date", "TTL_TRD_QNTY", "DELIV_PER"]])
    panel = pd.concat(rows, ignore_index=True)
    panel.to_parquet(DPER_CACHE)
    return panel


def pit_universe(panel):
    """year -> top-N symbols by PRIOR calendar year median daily traded qty."""
    panel["year"] = panel["date"].dt.year
    med = (panel.groupby(["year", "SYMBOL"])["TTL_TRD_QNTY"].median()
                .reset_index())
    out = {}
    for y in range(2022, 2027):
        prev = med[med["year"] == y - 1]
        if prev.empty:
            continue
        out[y] = set(prev.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
    return out


_STATE = {}


def _get_state():
    """Lazily load shared state inside each (spawned) worker process."""
    if "panel" not in _STATE:
        _STATE["panel"] = pd.read_parquet(DPER_CACHE)
        _STATE["pit"] = pit_universe(_STATE["panel"])
    return _STATE


def run_symbol(sym):
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return []
    if len(raw) < 5000:
        return []
    st = _get_state()
    DPER_PANEL, PIT_UNIVERSE = st["panel"], st["pit"]
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.normalize()
    g = raw.groupby("date", sort=True)
    daily = pd.DataFrame({
        "open": g["open"].first(), "high": g["high"].max(),
        "low": g["low"].min(), "close": g["close"].last(),
        "volume": g["volume"].sum(),
    }).reset_index()

    dp = DPER_PANEL[DPER_PANEL["SYMBOL"] == sym][["date", "DELIV_PER"]]
    daily = daily.merge(dp, on="date", how="left")
    daily["ret"] = daily["close"].pct_change()
    daily["dmed"] = daily["DELIV_PER"].rolling(20, min_periods=10).median()
    daily["vmed"] = daily["volume"].rolling(20, min_periods=10).median()

    opens = daily["open"].to_numpy()
    dates = daily["date"].to_numpy()
    n_days = len(daily)

    # signal mask columns per arm-condition piece
    cond_base = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.09)
                 & daily["DELIV_PER"].notna() & daily["dmed"].notna()
                 & daily["vmed"].notna()).to_numpy()

    trades = []
    sig_idx_all = np.where(cond_base)[0]
    if len(sig_idx_all) == 0:
        return []

    for f, k, v, h in ARMS:
        ok = (daily["DELIV_PER"].to_numpy() >= np.maximum(
                  f, k * daily["dmed"].to_numpy())) & \
             (daily["volume"].to_numpy() >= v * daily["vmed"].to_numpy())
        mask = cond_base & ok
        idxs = np.where(mask)[0]
        for i in idxs:
            j, x = i + 1, i + 1 + h          # entry next session, exit h later
            if x >= n_days:
                continue
            e_dt, x_dt = dates[j], dates[x]
            if pd.Timestamp(e_dt) >= OOS_START:
                continue
            yr = pd.Timestamp(e_dt).year
            if sym not in PIT_UNIVERSE.get(yr, set()):
                continue
            e_px = opens[j] * (1 + SLIP)
            x_px = opens[x] * (1 - SLIP)
            if not (e_px > 0) or not np.isfinite(e_px):
                continue
            qty = int(NOTIONAL // opens[j])
            if qty <= 0:
                continue
            bv, sv = qty * e_px, qty * x_px
            pnl = sv - bv - FUTURES_RT(bv, sv)
            trades.append({
                "arm": f"{f}_{k}_{v}_{h}", "symbol": sym,
                "sig_date": str(pd.Timestamp(dates[i]).date()),
                "entry_date": str(pd.Timestamp(e_dt).date()),
                "exit_date": str(pd.Timestamp(x_dt).date()),
                "year": yr, "net_bps": 1e4 * pnl / bv,
            })
    return trades


def metrics_block(df, label):
    if df.empty:
        return {"label": label, "n": 0}
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps)) if len(bps) > 1 else np.nan
    gross = bps + 21.0  # rough gross view (RT costs+slip ~21bp @Rs1L) for PF calc
    wins = bps[bps > 0]
    losses = bps[bps <= 0]
    pf = wins.sum() / abs(losses.sum()) if losses.sum() != 0 else float("inf")
    return {
        "label": label, "n": int(len(bps)),
        "mean_bps": round(float(bps.mean()), 2),
        "t": round(float(bps.mean() / se), 2) if se and se > 0 else None,
        "wr": round(float((bps > 0).mean()), 3),
        "pf": round(float(pf), 2),
        "by_year": {int(y): round(float(v["net_bps"].mean()), 2)
                    for y, v in df.groupby("year")},
        "drop_top10_bps": round(float(
            df[df["symbol"].isin(
                df.groupby("symbol")["net_bps"].sum().nlargest(10).index)]
            ["net_bps"].mean()), 2),
    }


if __name__ == "__main__":
    DPER_PANEL = build_dper_panel()
    PIT_UNIVERSE = pit_universe(DPER_PANEL)
    print(f"dper panel rows={len(DPER_PANEL)} "
          f"symbols={DPER_PANEL['SYMBOL'].nunique()} pit_years={sorted(PIT_UNIVERSE)}",
          flush=True)

    syms = universe("all210")
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    tr.to_json(RESULTS_DIR / "i20a_delivery_is_trades.json.gz",
               orient="records", compression="gzip")

    lines = ["# I20-a delivery%-spike IS sweep (2022-24, PIT-160, futures net)",
             "", "| arm | n | mean_bps | t | WR | PF | 2022 | 2023 | 2024 | drop_top10 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    blocks = {}
    for arm, gdf in tr.groupby("arm"):
        m = metrics_block(gdf, arm)
        blocks[arm] = m
        by = m.get("by_year", {})
        lines.append(
            f"| {arm} | {m['n']} | {m['mean_bps']} | {m['t']} | {m['wr']} | "
            f"{m['pf']} | {by.get(2022, '-')} | {by.get(2023, '-')} | "
            f"{by.get(2024, '-')} | {m['drop_top10_bps']} |")
    out_md = "\n".join(lines)
    (RESULTS_DIR / "i20a_delivery_is.md").write_text(out_md)
    with open(RESULTS_DIR / "i20a_delivery_is.json", "w") as fh:
        json.dump(blocks, fh, indent=1)
    print(out_md)
