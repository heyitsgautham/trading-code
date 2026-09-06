#!/usr/bin/env python3
"""I20-a4: last IS-only refinement for the delivery%-spike family.

Base: qual day t (ret in [+0.5%,+9%], vol>=med20, DELIV_PER >= q-pct of
trailing 60d), long next open, futures route, 3bp/side slip, PIT-160.

Variants:
  exit_open : exit open of session sig+1+h          (convention)
  exit_close: exit close of session sig+h           (one less overnight)
Additive filters on top of base:
  p30    : entry open price >= 30
  r7     : ret_t <= +7% (tighter cap)
  f30    : DELIV_PER >= 30 absolute floor too
Grid: q {75,80} x h {5,6,8}. Reports both exits; filters as separate arms.
Also: monthly means for best arm (2024 autopsy), fixed near-results diag,
day-block bootstrap CI (9-day blocks) beside day-clustered CI.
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
DPER_CACHE = HERE / "data" / "cache_1m" / "i20a_dper_panel.parquet"
ANN_DIR = HERE / "data" / "announcements"
OOS_START = pd.Timestamp("2025-01-01")
PIT_N = 160
QS = [75, 80]
HOLDS = [5, 6, 8]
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
        _STATE["panel"] = p
        rd = HERE / "data" / "cache_1m" / "i20a_res_days.csv"
        _STATE["res_days"] = set(map(tuple, pd.read_csv(rd).to_numpy())) \
            if rd.exists() else set()
    return _STATE


def build_res_days():
    out = []
    for fp in sorted(ANN_DIR.glob("*.jsonl.gz")):
        day = fp.stem.split(".")[0]
        day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        with gzip.open(fp, "rt") as f:
            for line in f:
                if RX_RESULTS.search(line):
                    sym = line.split('"symbol": "', 1)[-1].split('"', 1)[0]
                    out.append((sym.upper(), day))
    df = pd.DataFrame(out, columns=["symbol", "date"])
    df.to_csv(HERE / "data" / "cache_1m" / "i20a_res_days.csv", index=False)
    return set(map(tuple, out))


def run_symbol(sym):
    st = _get_state()
    pit, res_days = st["pit"], st["res_days"]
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
    closes = daily["close"].to_numpy()
    dates = pd.to_datetime(daily["date"])
    n_days = len(daily)
    dper = daily["DELIV_PER"].to_numpy()

    qual_base = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.09)
                 & daily["DELIV_PER"].notna()
                 & (daily["volume"] >= daily["vmed"])).to_numpy()
    qual_r7 = ((daily["ret"] >= 0.005) & (daily["ret"] <= 0.07)
               & daily["DELIV_PER"].notna()
               & (daily["volume"] >= daily["vmed"])).to_numpy()

    hi = {q: daily["DELIV_PER"].rolling(60, min_periods=30)
             .quantile(q / 100.0).to_numpy() for q in QS}

    def emit(tag, i, j, x, x_is_close):
        e_dt = dates.iloc[j]
        if e_dt >= OOS_START or sym not in pit.get(e_dt.year, set()):
            return None
        e_px = opens[j] * (1 + SLIP)
        x_px = (closes[x] if x_is_close else opens[x]) * (1 - SLIP)
        qty = int(NOTIONAL // opens[j])
        if qty <= 0 or not (e_px > 0) or not np.isfinite(x_px):
            return None
        bv, sv = qty * e_px, qty * x_px
        return {"arm": tag, "symbol": sym,
                "sig_date": str(dates.iloc[i].date()),
                "entry_date": str(e_dt.date()), "year": int(e_dt.year),
                "net_bps": round(float(1e4 * (sv - bv - FUTURES_RT(bv, sv)) / bv), 2),
                "near_results": (sym, dates.iloc[i].strftime("%Y-%m-%d"))
                                in res_days}

    trades = []
    for q in QS:
        for h in HOLDS:
            ok = qual_base & (dper >= hi[q])
            for i in np.where(ok)[0]:
                # exit_open: enter i+1, exit open of i+1+h
                if i + 1 + h < n_days:
                    t = emit(f"q{q}_h{h}_op", i, i + 1, i + 1 + h, False)
                    if t:
                        trades.append(t)
                # exit_close: enter i+1, exit close of i+1+(h-1) = same horizon
                if i + h < n_days:
                    t = emit(f"q{q}_h{h}_cl", i, i + 1, i + h, True)
                    if t:
                        trades.append(t)
        # filtered variants at h=6, exit_open
        for fname, extra in (("p30", opens[np.arange(n_days)] >= 30),
                             ("f30", dper >= 30)):
            okf = qual_base & (dper >= hi[q]) & extra
            for i in np.where(okf)[0]:
                if i + 7 < n_days:
                    t = emit(f"{fname}_q{q}_h6_op", i, i + 1, i + 7, False)
                    if t:
                        trades.append(t)
        okr = qual_r7 & (dper >= hi[q])
        for i in np.where(okr)[0]:
            if i + 7 < n_days:
                t = emit(f"r7_q{q}_h6_op", i, i + 1, i + 7, False)
                if t:
                    trades.append(t)
    return trades


def boot_ci(df, n=2000, seed=7):
    rng = np.random.default_rng(seed)
    by_day = df.groupby("entry_date")["net_bps"].apply(list).to_numpy()
    pool_m = np.array([np.mean(v) for v in by_day])
    w = len(by_day)
    idx = rng.integers(0, w, size=(n, w))
    ci_cluster = (round(float(np.percentile(pool_m[idx].mean(axis=1), 2.5)), 1),
                  round(float(np.percentile(pool_m[idx].mean(axis=1), 97.5)), 1))
    # moving-block bootstrap, 9-day blocks over distinct calendar days present
    days = np.array(sorted(df["entry_date"].unique()))
    nb = max(1, w // 9)
    starts = rng.integers(0, max(1, w - 9), size=(n, nb))
    means = np.empty(n)
    day_map = df.groupby("entry_date")["net_bps"].mean().to_dict()
    vals = np.array([day_map[d] for d in days])
    for k in range(n):
        sel = np.concatenate([vals[s:s + 9] for s in starts[k]])
        means[k] = sel.mean()
    ci_block = (round(float(np.percentile(means, 2.5)), 1),
                round(float(np.percentile(means, 97.5)), 1))
    return ci_cluster, ci_block


def metrics_block(df):
    bps = df["net_bps"].to_numpy()
    se = bps.std(ddof=1) / np.sqrt(len(bps))
    sess = 7.0
    losses = bps[bps <= 0].sum()
    pf = bps[bps > 0].sum() / abs(losses) if losses != 0 else float("inf")
    top10 = df.groupby("symbol")["net_bps"].sum().nlargest(10).index
    ci_c, ci_b = boot_ci(df)
    return {"n": int(len(bps)), "mean": round(float(bps.mean()), 1),
            "t": round(float(bps.mean() / se), 2),
            "t_ovl": round(float(bps.mean() / se / np.sqrt(sess)), 2),
            "wr": round(float((bps > 0).mean()), 3), "pf": round(float(pf), 2),
            "by_year": {int(y): round(float(v["net_bps"].mean()), 1)
                        for y, v in df.groupby("year")},
            "excl_top10": round(float(
                df[~df["symbol"].isin(top10)]["net_bps"].mean()), 1),
            "ci_cluster": ci_c, "ci_block": ci_b,
            "near_res": round(float(df["near_results"].mean()), 3)}


if __name__ == "__main__":
    rd_file = HERE / "data" / "cache_1m" / "i20a_res_days.csv"
    if not rd_file.exists():
        build_res_days()

    syms = universe("all210")
    all_trades = []
    with Pool(min(8, os.cpu_count())) as pool:
        for res in pool.imap_unordered(run_symbol, syms, chunksize=1):
            all_trades.extend(res)
    tr = pd.DataFrame(all_trades)
    assert tr.empty or (pd.to_datetime(tr["entry_date"]).max() < OOS_START)
    tr.to_json(RESULTS_DIR / "i20a4_refine_is_trades.json.gz",
               orient="records", compression="gzip")

    rows, blocks = [], {}
    for arm, gdf in tr.groupby("arm"):
        m = metrics_block(gdf)
        blocks[arm] = m
        by = m["by_year"]
        rows.append(
            f"| {arm} | {m['n']} | {m['mean']} | {m['t']} | {m['t_ovl']} | "
            f"{m['wr']} | {m['pf']} | {by.get(2022,'-')} | {by.get(2023,'-')} | "
            f"{by.get(2024,'-')} | {m['excl_top10']} | "
            f"{m['ci_block'][0]},{m['ci_block'][1]} | {m['near_res']} |")
    md = ("# I20-a4 IS refinement (exit styles + filters)\n\n"
          "| arm | n | mean | t | t_ovl | WR | PF | 2022 | 2023 | 2024 | "
          "exTop10 | blkCI | nearRes |\n"
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
          + "\n".join(rows))

    best = tr[(tr["arm"] == "q80_h6_op")]
    mm = best.groupby(best["entry_date"].str[:7])["net_bps"].agg(["count", "mean"])
    md += "\n\n## q80_h6_op monthly (2024 autopsy + full)\n\n" + \
          mm.round(1).to_markdown()
    (RESULTS_DIR / "i20a4_refine_is.md").write_text(md)
    print(md[-3500:])
