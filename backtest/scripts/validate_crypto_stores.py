#!/usr/bin/env python
"""Quick post-fetch validation for the crypto delta-neutral carry stores.

Checks, per file, in every store passed: loads cleanly, datetime is strictly
increasing (monotonic, no duplicates), no NaN in the close/rate column, and
values are in a plausible range (price > 0 for kline stores, |rate| < 5% for
funding). Prints one PASS/FAIL line per store plus a summary; exits nonzero
if anything failed.

Usage:
    validate_crypto_stores.py [--data-dir backtest/data]
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = ROOT / "data"

STORES = {
    "crypto_funding_wide": {"value_col": "rate", "kind": "funding"},
    "crypto_perp_1h": {"value_col": "close", "kind": "kline"},
    "crypto_spot_1h_wide": {"value_col": "close", "kind": "kline"},
    "crypto_quarterly_1h": {"value_col": "close", "kind": "kline"},
}


def validate_file(path, value_col, kind):
    issues = []
    try:
        df = pd.read_csv(path, parse_dates=["datetime"])
    except Exception as e:
        return [f"read error: {e}"], None
    if df.empty:
        issues.append("empty file")
        return issues, df
    if not df["datetime"].is_monotonic_increasing:
        issues.append("datetime not monotonic increasing")
    if df["datetime"].duplicated().any():
        issues.append(f"{df['datetime'].duplicated().sum()} duplicate datetimes")
    if df[value_col].isna().any():
        issues.append(f"{df[value_col].isna().sum()} NaN in {value_col}")
    if kind == "kline":
        if (df[value_col] <= 0).any():
            issues.append(f"{(df[value_col] <= 0).sum()} non-positive {value_col}")
    elif kind == "funding":
        if (df[value_col].abs() > 0.05).any():
            issues.append(f"{(df[value_col].abs() > 0.05).sum()} |rate| > 5% (implausible)")
    return issues, df


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    p.add_argument("--stores", default=None, help="comma-separated subset of store names")
    args = p.parse_args()
    data_dir = Path(args.data_dir)

    store_names = [s.strip() for s in args.stores.split(",")] if args.stores else list(STORES)

    any_fail = False
    for store in store_names:
        cfg = STORES[store]
        d = data_dir / store
        files = sorted(d.glob("*.csv.gz"))
        n_fail = 0
        n_rows = 0
        min_dt, max_dt = None, None
        for f in files:
            issues, df = validate_file(f, cfg["value_col"], cfg["kind"])
            if issues:
                n_fail += 1
                any_fail = True
                print(f"  FAIL {store}/{f.name}: {'; '.join(issues)}")
            if df is not None and not df.empty:
                n_rows += len(df)
                dmin, dmax = df["datetime"].min(), df["datetime"].max()
                min_dt = dmin if min_dt is None else min(min_dt, dmin)
                max_dt = dmax if max_dt is None else max(max_dt, dmax)
        status = "PASS" if n_fail == 0 else "FAIL"
        print(f"{status} {store}: {len(files)} files, {n_fail} with issues, "
              f"{n_rows} total rows, range {min_dt} -> {max_dt}")

    sys.exit(1 if any_fail else 0)


if __name__ == "__main__":
    main()
