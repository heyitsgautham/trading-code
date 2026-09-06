#!/usr/bin/env python3.11
"""I22 prereg deliverables: F&O expiry calendars (PREREG-I22.md §4/§4b — locked 2026-08-24).

Stock mode (default --both / --stock):
  Reads every backtest/data/bhav_full/*.csv.gz, collects distinct XpryDt for
  stock options (FinInstrmTp == STO), and takes the minimum listed expiry per
  calendar month = that month's actual expiry trading day (near-month stock
  contracts always expire inside their own month, so global min-per-month is
  the monthly cycle). Cache: backtest/results/i22_stock_expiries.csv.

Index mode (--both / --index):
  Distinct XpryDt of FinInstrmTp == IDO rows per underlying (NIFTY, BANKNIFTY)
  split into cycles by the underlying's own convention:
    MONTH = max listed IDO expiry per calendar month (the monthly contract
            always expires on the month's LAST cycle date; min would wrongly
            pick the first weekly);
    WEEK  = every other distinct date (pure non-monthly weeks; on historical
            monthly-expiry days the near weekly coincided with the monthly,
            those days belong to the MONTH leg here).
  Cache: backtest/results/i22_index_expiries.csv (sym,cycle,date).
  BANKNIFTY weeklies end ~Nov-2024 (NSE discontinued them) -> its WEEK rows
  stop there by construction.

Spot-checks: pre-2025 index weeks Thursday-ish (BANKNIFTY Wednesday-ish);
from Sep-2025 NIFTY weeks are Tuesdays.
"""
import argparse
import glob
import os
from collections import defaultdict

import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BHAV = os.path.join(HERE, "..", "data", "bhav_full")
RES = os.path.join(HERE, "..", "results")
IDX_SYMS = ["NIFTY", "BANKNIFTY"]


def _bhav_files():
    return sorted(glob.glob(os.path.join(BHAV, "*.csv.gz"))) + \
           sorted(glob.glob(os.path.join(BHAV, "*.csv")))


def build_stock(files):
    per_month = defaultdict(set)
    for i, f in enumerate(files, 1):
        df = pd.read_csv(f, usecols=["FinInstrmTp", "XpryDt"])
        sto = pd.to_datetime(df.loc[df["FinInstrmTp"] == "STO", "XpryDt"]).dt.normalize()
        for ts in sto.unique():
            per_month[pd.Timestamp(ts).to_period("M")].add(pd.Timestamp(ts))
        if i % 200 == 0:
            print(f"  stock: {i}/{len(files)} files", flush=True)

    expiries = {m: min(dts) for m, dts in per_month.items()}
    cal = pd.DataFrame({"date": sorted(expiries.values())})
    cal["date"] = cal["date"].dt.strftime("%Y-%m-%d")
    out = os.path.join(RES, "i22_stock_expiries.csv")
    os.makedirs(RES, exist_ok=True)
    cal.to_csv(out, index=False)
    print(f"{len(cal)} monthly expiries "
          f"({cal['date'].iloc[0]} .. {cal['date'].iloc[-1]}) -> {os.path.abspath(out)}")

    d = pd.to_datetime(cal["date"])
    pre, post = d[d < "2025-01-01"], d[d >= "2025-09-01"]
    print("weekday counts pre-2025:", pre.dt.day_name().value_counts().to_dict())
    print("weekday counts from Sep-2025:", post.dt.day_name().value_counts().to_dict())


def build_index(files):
    per_sym = defaultdict(set)                       # sym -> {expiry Timestamps}
    for i, f in enumerate(files, 1):
        df = pd.read_csv(f, usecols=["FinInstrmTp", "TckrSymb", "XpryDt"])
        ido = df.loc[df["FinInstrmTp"] == "IDO", ["TckrSymb", "XpryDt"]]
        ido = ido[ido["TckrSymb"].isin(IDX_SYMS)]
        for sym, ts in zip(ido["TckrSymb"],
                           pd.to_datetime(ido["XpryDt"]).dt.normalize()):
            per_sym[sym].add(pd.Timestamp(ts))
        if i % 200 == 0:
            print(f"  index: {i}/{len(files)} files", flush=True)

    rows = []
    for sym, dts in per_sym.items():
        by_month = defaultdict(list)
        for ts in dts:
            by_month[ts.to_period("M")].append(ts)
        for m, lst in sorted(by_month.items()):
            mx = max(lst)                            # monthly = last cycle date
            rows.append({"sym": sym, "cycle": "MONTH", "date": mx.strftime("%Y-%m-%d")})
            for ts in sorted(lst):
                if ts != mx:
                    rows.append({"sym": sym, "cycle": "WEEK",
                                 "date": ts.strftime("%Y-%m-%d")})
    cal = pd.DataFrame(rows).sort_values(["sym", "cycle", "date"]).reset_index(drop=True)
    out = os.path.join(RES, "i22_index_expiries.csv")
    os.makedirs(RES, exist_ok=True)
    cal.to_csv(out, index=False)
    print(f"{len(cal)} index expiries -> {os.path.abspath(out)}")

    # sanity checks -----------------------------------------------------------
    for sym in IDX_SYMS:
        s = cal[cal["sym"] == sym]
        for cyc in ("WEEK", "MONTH"):
            d = pd.to_datetime(s.loc[s["cycle"] == cyc, "date"])
            if d.empty:
                print(f"{sym} {cyc}: EMPTY"); continue
            pre, post = d[d < "2025-09-01"], d[d >= "2025-09-01"]
            print(f"{sym} {cyc}: n={len(d)} ({d.iloc[0].date()} .. {d.iloc[-1].date()}) "
                  f"pre-Sep25 wd={pre.dt.day_name().value_counts().to_dict()} "
                  f"post wd={post.dt.day_name().value_counts().to_dict()} "
                  f"samples={list(d[-5:].dt.date) if cyc == 'WEEK' else list(d[:3].dt.date)}")
    nf_week = pd.to_datetime(cal[(cal["sym"] == "NIFTY") &
                                 (cal["cycle"] == "WEEK")]["date"])
    tue_post = nf_week[(nf_week >= "2025-09-01") & (nf_week.dt.weekday == 1)]
    assert len(tue_post) > 10, "no post-Sep-2025 Tuesday NIFTY weeklies — cycle split wrong"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["stock", "index", "both"], default="both")
    a = ap.parse_args()
    files = _bhav_files()
    print(f"{len(files)} bhav_full files")
    if a.mode in ("stock", "both"):
        build_stock(files)
    if a.mode in ("index", "both"):
        build_index(files)


if __name__ == "__main__":
    main()
