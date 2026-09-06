#!/usr/bin/env python3
"""I20-c: dividend/buyback/bonus announcement-pop FADE (SHORT, stock futures).

Prior evidence (RESEARCH-LOG 7b): announcement pops fade - OOS liq-50 EOD
net -74.8bps/trade t -3.4 n=138 via coarse LLM classifier. This is the clean
rules-only formalization on the full announcements dump.

Event: regex match on desc+attchmntText; notice-type rows excluded unless
they also declare/recommend/approve; dedup per (symbol, ISO week).
R = first session whose open ts > an_dt. Reaction = close[R]/close[R-1]-1.
SHORT at R+1 open if reaction >= theta; exit at open of session R+1+h.
Grid theta {0, +2%, +3%} x h {1,2,4}. PIT-160, futures RT costs, 3bp slip.
IS LOCKOUT: entries >= 2025-01-01 skipped.
"""
import gzip
import json
import os
import re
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
ANN_DIR = HERE / "data" / "announcements"
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160
THETAS = [0.0, 0.02, 0.03]
HOLDS = [1, 2, 4]

RX_MATCH = re.compile(r"(dividend|buy ?back|bonus issue|deemed dividend)", re.I)
RX_NOTICE = re.compile(r"(record date|ex.?date|book closure|payment of dividend|notice)", re.I)
RX_DECLARE = re.compile(r"(declared|recommended|approved)", re.I)

_STATE = {}


def _get_state():
    if "pit" not in _STATE:
        p = pd.read_parquet(DPER_CACHE)
        med = p.groupby([p["date"].dt.year, "SYMBOL"])["TTL_TRD_QNTY"].median() \
               .reset_index()
        _STATE["pit"] = {y: set(g.nlargest(PIT_N, "TTL_TRD_QNTY")["SYMBOL"])
                         for y, g in med.groupby("date")}
    return _STATE


def build_events():
    """-> DataFrame[symbol, an_ts] of deduped declaration events."""
    rows, n_lines = [], 0
    for fp in sorted(ANN_DIR.glob("*.jsonl.gz")):
        with gzip.open(fp, "rt") as f:
            for line in f:
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                text = f"{d.get('desc','')} {d.get('attchmntText') or ''}"
                n_lines += 1
                if not RX_MATCH.search(text):
                    continue
                if RX_NOTICE.search(text) and not RX_DECLARE.search(text):
                    continue
                sym = str(d.get("symbol", "")).strip().upper()
                try:
                    ts = pd.to_datetime(d["an_dt"], format="%d-%b-%Y %H:%M:%S")
                except Exception:
                    continue
                rows.append((sym, ts, d.get("desc", "")[:80]))
    ev = pd.DataFrame(rows, columns=["symbol", "an_ts", "desc"])
    ev["wk"] = ev["an_ts"].dt.isocalendar().week.astype(int).astype(str) + \
               "_" + ev["an_ts"].dt.year.astype(str)
    ev = ev.sort_values("an_ts").drop_duplicates(["symbol", "wk"])
    return ev, n_lines


def run_symbol(sym_ev):
    sym, ev = sym_ev
    st = _get_state()
    pit = st["pit"]
    try:
        raw = load_1m(sym, ca_adjust=True, muhurat_filter=True, cache=True)
    except Exception:
        return []
    raw = raw.copy()
    raw["date"] = raw["datetime"].dt.normalize()
    g = raw.groupby("date", sort=True)
    daily = pd.DataFrame({
        "open": g["open"].first(), "close": g["close"].last(),
        "ts": g["datetime"].min(),
    }).reset_index()
    opens = daily["open"].to_numpy()
    closes = daily["close"].to_numpy()
    dates = pd.to_datetime(daily["date"])
    open_ts = pd.to_datetime(daily["ts"])
    n_days = len(daily)
    if n_days < 60:
        return []

    trades = []
    for _, row in ev.iterrows():
        r = int(np.searchsorted(open_ts.to_numpy(), np.datetime64(row["an_ts"])))
        if r < 1 or r + 1 >= n_days:
            continue
        prev_c = closes[r - 1]
        if not prev_c > 0:
            continue
        reaction = closes[r] / prev_c - 1.0
        for theta in THETAS:
            if reaction < theta:
                continue
            for h in HOLDS:
                j, x = r + 1, r + 1 + h
                if x >= n_days:
                    continue
                e_dt = dates.iloc[j]
                if e_dt >= OOS_START:
                    continue
                if sym not in pit.get(e_dt.year, set()):
                    continue
                e_px, x_px = opens[j] * (1 - SLIP), opens[x] * (1 + SLIP)
                qty = int(NOTIONAL // opens[j])
                if qty <= 0 or not (e_px > 0):
                    continue
                sv, bv = qty * e_px, qty * x_px          # sell entry, buy exit
                pnl = sv - bv - FUTURES_RT(bv, sv)       # stt charged on sell leg value arg? see note
                trades.append({
                    "arm": f"th{theta}_h{h}", "symbol": sym,
                    "entry_date": str(e_dt.date()), "year": int(e_dt.year),
                    "net_bps": 1e4 * pnl / sv,
                    "reaction": round(float(reaction), 4)})
    return trades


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
    return {"n": int(len(bps)), "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2),
            "wr": round(float((bps > 0).mean()), 3), "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top10_mean": round(float(excl.mean()), 1),
            "boot_ci": [lo, hi]}


if __name__ == "__main__":
    ev, n_lines = build_events()
    print(f"lines={n_lines} unique_events={len(ev)} "
          f"per_year={ev['an_ts'].dt.year.value_counts().sort_index().to_dict()}",
          flush=True)

    syms = universe("all210")
    ev_by_sym = [(s, g) for s, g in ev.groupby("symbol") if s in set(syms)]
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, ev_by_sym, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)

    # cost-note: FUTURES_RT(bv_arg, sv_arg) charges STT on its SECOND arg.
    # For a short the SELL leg is the ENTRY (sv above passed as second? No -
    # we called FUTURES_RT(bv, sv): bv=exit buy leg -> first arg (brokerage
    # symmetric); sv=entry sell leg -> second arg -> STT correctly on sell.

    assert tr.empty or (pd.to_datetime(tr["entry_date"]).max() < OOS_START)
    tr.to_json(RESULTS_DIR / "i20c_annfade_is_trades.json.gz",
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
    md = ("# I20-c announcement-fade IS sweep (SHORT futures, PIT-160, net)\n\n"
          "| arm | n | mean | t | WR | PF | 2022 | 2023 | 2024 | exTop10 | bootCI |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|\n" + "\n".join(rows))
    (RESULTS_DIR / "i20c_annfade_is.md").write_text(md)
    (RESULTS_DIR / "i20c_annfade_is.json").write_text(json.dumps(blocks, indent=1))
    print(md)
