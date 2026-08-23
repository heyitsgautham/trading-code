#!/usr/bin/env python
"""Validate the crypto_perp_1h + crypto_funding_wide archives (see
docs/DATA-INVENTORY.md #20/#20b) and build the point-in-time liquidity
ranking used to construct a per-year universe.

Checks per symbol (crypto_perp_1h/{SYM}.csv.gz):
  - row count, first/last datetime
  - gaps > 6 hours in the hourly grid
  - flags symbols with suspiciously few rows (< 500, i.e. under ~3 weeks)
  - zero NaN closes, strictly increasing timestamps (dedup already done by
    the fetcher, this just confirms it)

Also computes, per symbol, the median DAILY quote volume (sum of hourly
quote_volume grouped by UTC calendar day, then median across days) both over
the whole fetched period and per calendar year, and writes the ranked-by-year
table to results/crypto_liquidity_by_year.json.

Usage: validate_crypto_perp_1h.py [--data-dir backtest/data/crypto_perp_1h]
                                   [--out backtest/results/crypto_liquidity_by_year.json]
"""
import argparse
import json
import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "data" / "crypto_perp_1h"
DEFAULT_FUNDING_DIR = ROOT / "data" / "crypto_funding_wide"
DEFAULT_OUT = ROOT / "results" / "crypto_liquidity_by_year.json"
MIN_ROWS = 500  # ~3 weeks of hourly bars; below this, flag as suspiciously thin


def load_symbol(path):
    df = pd.read_csv(path, parse_dates=["datetime"])
    return df


def validate_one(sym, df):
    issues = []
    n = len(df)
    if n < MIN_ROWS:
        issues.append(f"suspiciously few rows ({n} < {MIN_ROWS})")
    if df["close"].isna().any():
        issues.append(f"{df['close'].isna().sum()} NaN closes")
    if not df["datetime"].is_monotonic_increasing:
        issues.append("timestamps not strictly increasing")
    if df["datetime"].duplicated().any():
        issues.append(f"{df['datetime'].duplicated().sum()} duplicate timestamps")

    gaps = []
    if n > 1:
        deltas = df["datetime"].diff().dropna()
        big = deltas[deltas > pd.Timedelta(hours=6)]
        for idx, gap in big.items():
            pos = df.index.get_loc(idx)
            gaps.append({
                "from": df["datetime"].iloc[pos - 1].strftime("%Y-%m-%d %H:%M:%S"),
                "to": df["datetime"].iloc[pos].strftime("%Y-%m-%d %H:%M:%S"),
                "hours": gap.total_seconds() / 3600,
            })

    first = df["datetime"].iloc[0].strftime("%Y-%m-%d %H:%M:%S") if n else None
    last = df["datetime"].iloc[-1].strftime("%Y-%m-%d %H:%M:%S") if n else None
    return {"symbol": sym, "rows": n, "first": first, "last": last,
            "issues": issues, "gaps_gt_6h": gaps}


def median_daily_quote_volume(df, year=None):
    d = df
    if year is not None:
        d = d[d["datetime"].dt.year == year]
    if d.empty:
        return None, 0
    daily = d.groupby(d["datetime"].dt.date)["quote_volume"].sum()
    return float(daily.median()), len(daily)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    files = sorted(p for p in data_dir.glob("*.csv.gz"))
    print(f"found {len(files)} symbol files in {data_dir}")

    validations = []
    per_symbol_full = {}
    per_symbol_year = {}
    years = set()
    total_bytes = 0

    for f in files:
        sym = f.name[:-len(".csv.gz")]
        total_bytes += f.stat().st_size
        df = load_symbol(f)
        v = validate_one(sym, df)
        validations.append(v)

        med_full, ndays_full = median_daily_quote_volume(df)
        per_symbol_full[sym] = {"median_daily_quote_volume": med_full, "ndays": ndays_full,
                                 "first": v["first"], "last": v["last"], "rows": v["rows"]}

        yrs = sorted(df["datetime"].dt.year.unique().tolist())
        per_symbol_year[sym] = {}
        for y in yrs:
            years.add(y)
            med, nd = median_daily_quote_volume(df, year=y)
            if med is not None:
                per_symbol_year[sym][str(y)] = {"median_daily_quote_volume": med, "ndays": nd}

    # raw-cache size (not counted in the archive's own on-disk footprint report
    # separately, but included in the total so du-style figures agree)
    raw_dir = data_dir / "_raw"
    raw_bytes = sum(p.stat().st_size for p in raw_dir.rglob("*") if p.is_file()) if raw_dir.exists() else 0

    print(f"\ntotal archive size (csv.gz only): {total_bytes/1e6:.1f} MB")
    print(f"raw zip cache size: {raw_bytes/1e6:.1f} MB")
    print(f"combined: {(total_bytes+raw_bytes)/1e6:.1f} MB")

    flagged = [v for v in validations if v["issues"]]
    print(f"\n{len(flagged)}/{len(validations)} symbols flagged with issues:")
    for v in flagged:
        print(f"  {v['symbol']}: {v['issues']}")

    gappy = [v for v in validations if v["gaps_gt_6h"]]
    print(f"\n{len(gappy)}/{len(validations)} symbols have >=1 gap > 6h:")
    for v in gappy:
        for g in v["gaps_gt_6h"]:
            print(f"  {v['symbol']}: {g['from']} -> {g['to']} ({g['hours']:.1f}h)")

    row_counts = sorted(((v["rows"], v["symbol"]) for v in validations))
    print(f"\nrow count range: min {row_counts[0]}  max {row_counts[-1]}")

    # ---- liquidity ranking JSON ----
    out = {
        "generated_from": "backtest/data/crypto_perp_1h",
        "note": "median_daily_quote_volume is USDT notional (sum of hourly "
                "quote_volume grouped by UTC calendar day, then median across "
                "days in the period). ndays = number of UTC calendar days "
                "with >=1 hourly bar in that period -- NOT the full calendar "
                "length, so a symbol onboarded mid-year has a smaller ndays "
                "and its median is only over the days it actually traded.",
        "full_period": sorted(
            ({"symbol": s, **v} for s, v in per_symbol_full.items()),
            key=lambda r: -(r["median_daily_quote_volume"] or 0)),
        "years": {},
    }
    for y in sorted(years):
        ys = str(y)
        rows = []
        for sym, yd in per_symbol_year.items():
            if ys in yd:
                rows.append({"symbol": sym, **yd[ys]})
        rows.sort(key=lambda r: -r["median_daily_quote_volume"])
        out["years"][ys] = rows

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out, indent=2))
    print(f"\nwrote liquidity ranking -> {out_path}")

    print("\ntop 10 by full-period median daily quote volume:")
    for r in out["full_period"][:10]:
        print(f"  {r['symbol']:14s} {r['median_daily_quote_volume']:>18,.0f} USDT/day  "
              f"ndays={r['ndays']}")


if __name__ == "__main__":
    main()
