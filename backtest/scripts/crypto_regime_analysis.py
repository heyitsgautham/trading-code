#!/usr/bin/env python3
"""Crypto market-regime + IS/OOS holdout comparability study.
Mirrors docs/DATA-INVENTORY.md sec 10 method (SMA(50) + 21-day slope, +/-2%
flat band) applied to BTCUSDT and to an equal-weight universe index.
Descriptive only - no signal, no backtest. See RESEARCH-LOG.md sec 20.

Run: python3 backtest/scripts/crypto_regime_analysis.py
"""
import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

BASE = Path(__file__).resolve().parents[1]
PERP_DIR = BASE / "data" / "crypto_1m"
FUND_DIR = BASE / "data" / "crypto_funding"
OUT = BASE / "results" / "crypto_regime_study.json"

IS_START, IS_END = "2022-01-01", "2024-12-31"
OOS_START, OOS_END = "2025-01-01", "2026-08-18"
FULL_END = "2026-08-18"
SLOPE_BAND = 0.02
MATIC_FUNDING_CUTOFF = pd.Timestamp("2024-09-11")


def symbols():
    p = {os.path.basename(x).replace(".csv.gz", "") for x in glob.glob(f"{PERP_DIR}/*.csv.gz")}
    f = {os.path.basename(x).replace(".csv.gz", "") for x in glob.glob(f"{FUND_DIR}/*.csv.gz")}
    return sorted(p & f)


SYMS = symbols()
print(f"universe: {len(SYMS)} symbols", flush=True)


def load_daily():
    px, qv = {}, {}
    for i, s in enumerate(SYMS):
        df = pd.read_csv(f"{PERP_DIR}/{s}.csv.gz", usecols=["datetime", "close", "volume"],
                          parse_dates=["datetime"])
        d = df.set_index("datetime")
        px[s] = d["close"].resample("1D").last()
        qv[s] = (d["close"] * d["volume"]).resample("1D").sum()
        del df, d
        if (i + 1) % 10 == 0:
            print(f"  loaded {i+1}/{len(SYMS)}", flush=True)
    return pd.DataFrame(px).sort_index(), pd.DataFrame(qv).sort_index()


px, qvol = load_daily()
px = px.loc[:FULL_END]
qvol = qvol.loc[:FULL_END]
ret = px.pct_change()
print(f"daily px shape {px.shape}, date range {px.index.min().date()} -> {px.index.max().date()}", flush=True)

# equal-weight universe index (skipna mean across whatever symbols have data that day)
ew_ret = ret.mean(axis=1, skipna=True)
ew_level = (1 + ew_ret.fillna(0)).cumprod()


def classify(close):
    sma = close.rolling(50).mean()
    slope = sma.pct_change(21)
    reg = pd.Series("FLAT", index=close.index)
    reg[(close > sma) & (slope > SLOPE_BAND)] = "BULL"
    reg[(close < sma) & (slope < -SLOPE_BAND)] = "BEAR"
    reg[sma.isna() | slope.isna()] = np.nan
    return reg.dropna()


def episodes(reg):
    grp = (reg != reg.shift()).cumsum()
    out = []
    for _, run in reg.groupby(grp):
        out.append({"regime": run.iloc[0], "start": str(run.index[0].date()),
                    "end": str(run.index[-1].date()), "days": int(len(run))})
    return out


def regime_summary(close, label):
    reg = classify(close)
    n = len(reg)
    counts = reg.value_counts()
    overall = {k: {"days": int(counts.get(k, 0)), "pct": round(100 * counts.get(k, 0) / n, 2)}
               for k in ("BULL", "BEAR", "FLAT")}
    per_year = {}
    for y, g in reg.groupby(reg.index.year):
        m = len(g)
        cy = close[close.index.year == y]
        yr_ret = 100 * (cy.iloc[-1] / cy.iloc[0] - 1) if len(cy) > 1 else float("nan")
        per_year[str(y)] = {
            "BULL_pct": round(100 * (g == "BULL").sum() / m, 1),
            "BEAR_pct": round(100 * (g == "BEAR").sum() / m, 1),
            "FLAT_pct": round(100 * (g == "FLAT").sum() / m, 1),
            "return_pct": round(yr_ret, 1),
        }
    eps = episodes(reg)
    longest = {}
    for e in eps:
        r = e["regime"]
        if r not in longest or e["days"] > longest[r]["days"]:
            longest[r] = e
    return {
        "label": label,
        "classified_range": [str(reg.index.min().date()), str(reg.index.max().date())],
        "n_days": n,
        "overall_split": overall,
        "per_year": per_year,
        "longest_episode": longest,
        "episodes": eps,
    }


btc_regime = regime_summary(px["BTCUSDT"], "BTCUSDT")
ew_regime = regime_summary(ew_level, "equal-weight universe index")
print("regime classification done", flush=True)


def split_stats(price, r, start, end):
    p = price.loc[start:end].dropna()
    rr = r.loc[start:end].dropna()
    if len(p) < 2:
        return {}
    total_ret = 100 * (p.iloc[-1] / p.iloc[0] - 1)
    ann_vol = 100 * rr.std() * np.sqrt(365)
    cum = (1 + rr).cumprod()
    dd = 100 * ((cum / cum.cummax()) - 1).min()
    return {"total_return_pct": round(float(total_ret), 2),
            "ann_vol_pct": round(float(ann_vol), 2),
            "max_dd_pct": round(float(dd), 2),
            "n_days": int(len(rr))}


def regime_share(reg, start, end):
    g = reg.loc[start:end]
    n = len(g)
    if n == 0:
        return {}
    return {k: round(100 * (g == k).sum() / n, 1) for k in ("BULL", "BEAR", "FLAT")}


def pairwise_corr(r, start, end):
    sub = r.loc[start:end]
    c = sub.corr(min_periods=60)
    vals = c.values[np.triu_indices_from(c.values, k=1)]
    vals = vals[~np.isnan(vals)]
    return float(np.mean(vals)) if len(vals) else float("nan")


def cross_sectional_dispersion(r, start, end):
    sub = r.loc[start:end]
    disp = sub.std(axis=1, skipna=True)
    return float(disp.mean()) * 100


btc_reg_series = classify(px["BTCUSDT"])
ew_reg_series = classify(ew_level)

core = {}
for split_name, (s, e) in {"IS_2022_2024": (IS_START, IS_END), "OOS_2025_2026": (OOS_START, OOS_END)}.items():
    core[split_name] = {
        "btc": split_stats(px["BTCUSDT"], ret["BTCUSDT"], s, e),
        "ew_index": split_stats(ew_level, ew_ret, s, e),
        "btc_regime_share_pct": regime_share(btc_reg_series, s, e),
        "ew_regime_share_pct": regime_share(ew_reg_series, s, e),
        "avg_pairwise_corr": round(pairwise_corr(ret, s, e), 4),
        "avg_cross_sectional_dispersion_pct": round(cross_sectional_dispersion(ret, s, e), 3),
    }
print("core IS/OOS comparison done", flush=True)
print(json.dumps(core, indent=2))

# ---------------- funding ----------------
fund_rows = []
for s in SYMS:
    fp = f"{FUND_DIR}/{s}.csv.gz"
    if not os.path.exists(fp):
        continue
    fdf = pd.read_csv(fp, parse_dates=["datetime"])
    fdf["symbol"] = s
    if s == "MATICUSDT":
        fdf = fdf[fdf["datetime"] <= MATIC_FUNDING_CUTOFF]
    fund_rows.append(fdf)
fund = pd.concat(fund_rows, ignore_index=True)
fund = fund[fund["datetime"] <= pd.Timestamp(FULL_END) + pd.Timedelta(1, unit="D")]
print(f"funding rows total: {len(fund)}", flush=True)


def funding_stats(sub):
    if len(sub) == 0:
        return {}
    rate = sub["rate"]
    mean_bps = float(rate.mean() * 1e4)
    median_bps = float(rate.median() * 1e4)
    pct_pos = float((rate > 0).mean() * 100)
    # per-symbol annualization using OBSERVED settlement frequency (handles
    # the 4h-cadence symbols honestly instead of assuming fixed 3/day)
    ann_list = []
    for sym, g in sub.groupby("symbol"):
        span_days = (g["datetime"].max() - g["datetime"].min()).days
        if span_days <= 0 or len(g) < 2:
            continue
        freq_per_day = len(g) / span_days
        ann_pct = float(g["rate"].mean() * freq_per_day * 365 * 100)
        ann_list.append(ann_pct)
    ann_median = float(np.median(ann_list)) if ann_list else float("nan")
    ann_mean = float(np.mean(ann_list)) if ann_list else float("nan")
    return {"n_settlements": int(len(sub)), "n_symbols": int(sub["symbol"].nunique()),
            "mean_bps_per_8h": round(mean_bps, 4), "median_bps_per_8h": round(median_bps, 4),
            "pct_positive": round(pct_pos, 2),
            "annualized_pct_median_across_syms": round(ann_median, 2),
            "annualized_pct_mean_across_syms": round(ann_mean, 2)}


funding_summary = {
    "overall": funding_stats(fund),
    "IS_2022_2024": funding_stats(fund[(fund["datetime"] >= IS_START) & (fund["datetime"] <= IS_END)]),
    "OOS_2025_2026": funding_stats(fund[(fund["datetime"] >= OOS_START) & (fund["datetime"] <= FULL_END)]),
    "per_year": {}
}
fund["year"] = fund["datetime"].dt.year
for y, g in fund.groupby("year"):
    funding_summary["per_year"][str(y)] = funding_stats(g)
print("funding stats done", flush=True)
print(json.dumps(funding_summary, indent=2))

# ---------------- vol & trend per year ----------------
vol_trend = {"per_year": {}, "IS_full": {}, "OOS_full": {}}
LAGS = [1, 5, 10, 20, 30]


def vol_trend_stats(r_sub):
    vols = []
    autocorrs = {lag: [] for lag in LAGS}
    for sym in r_sub.columns:
        s = r_sub[sym].dropna()
        if len(s) < 60:
            continue
        vols.append(100 * s.std() * np.sqrt(365))
        for lag in LAGS:
            if len(s) > lag + 20:
                ac = s.autocorr(lag)
                if pd.notna(ac):
                    autocorrs[lag].append(abs(ac))
    return {
        "median_ann_vol_pct": round(float(np.median(vols)), 2) if vols else None,
        "n_symbols": len(vols),
        "avg_abs_autocorr": {str(lag): round(float(np.mean(autocorrs[lag])), 4) if autocorrs[lag] else None
                              for lag in LAGS},
    }


for y in range(2022, 2027):
    sub = ret[ret.index.year == y]
    if len(sub) == 0:
        continue
    vol_trend["per_year"][str(y)] = vol_trend_stats(sub)

vol_trend["IS_full"] = vol_trend_stats(ret.loc[IS_START:IS_END])
vol_trend["OOS_full"] = vol_trend_stats(ret.loc[OOS_START:FULL_END])
print("vol/trend done", flush=True)
print(json.dumps(vol_trend, indent=2))

# ---------------- universe composition drift ----------------
comp = {"median_qvol_by_year": {}, "liquid30_by_year": {}, "turnover": {}}
for y in range(2022, 2027):
    sub = qvol[qvol.index.year == y]
    if len(sub) == 0:
        continue
    med = sub.median(skipna=True).dropna()
    comp["median_qvol_by_year"][str(y)] = {k: round(float(v), 2) for k, v in med.items()}
    top30 = list(med.sort_values(ascending=False).index[:30])
    comp["liquid30_by_year"][str(y)] = top30

years = sorted(int(y) for y in comp["liquid30_by_year"].keys())
for a, b in zip(years, years[1:]):
    prev = set(comp["liquid30_by_year"][str(a)])
    cur = set(comp["liquid30_by_year"][str(b)])
    entering = sorted(cur - prev)
    leaving = sorted(prev - cur)
    comp["turnover"][f"{a}->{b}"] = {
        "entering": entering, "leaving": leaving,
        "turnover_pct": round(100 * len(entering) / 30, 1),
    }
print("universe composition done", flush=True)
print(json.dumps(comp, indent=2))

result = {
    "meta": {
        "generated": "descriptive market-regime study, no signal/backtest",
        "universe_n": len(SYMS),
        "symbols": SYMS,
        "date_range": [str(px.index.min().date()), str(px.index.max().date())],
        "IS": [IS_START, IS_END], "OOS": [OOS_START, OOS_END],
        "method": "SMA(50)+21d slope, +/-2% flat band, mirrors DATA-INVENTORY sec 10",
    },
    "regime_btc": btc_regime,
    "regime_equal_weight": ew_regime,
    "core_is_oos_comparison": core,
    "funding": funding_summary,
    "vol_trend": vol_trend,
    "universe_composition": comp,
}
with open(OUT, "w") as f:
    json.dump(result, f, indent=2)
print(f"WROTE {OUT}", flush=True)
