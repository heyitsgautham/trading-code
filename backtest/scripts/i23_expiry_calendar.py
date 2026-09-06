#!/usr/bin/env python3.11
"""I23-a prereg deliverable: stock-option MONTHLY expiry calendar.

Reads every backtest/data/bhav_full/*.csv.gz, collects distinct XpryDt for
stock options (FinInstrmTp == STO), and takes the minimum listed expiry per
calendar month = that month's actual expiry trading day (near-month contracts
always expire inside their own month, so global min-per-month is the monthly
cycle). Cache: backtest/results/i23_stock_expiries.csv (column: date).

Spot-check: pre-2025 months should be last-Thursday-ish; from Sep-2025 the
NSE switch makes them Tuesdays.
"""
import glob
import os
from collections import defaultdict

import pandas as pd

BHAV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "bhav_full")
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "results",
                   "i23_stock_expiries.csv")

per_month = defaultdict(set)
files = sorted(glob.glob(os.path.join(BHAV, "*.csv.gz"))) + \
        sorted(glob.glob(os.path.join(BHAV, "*.csv")))
for i, f in enumerate(files, 1):
    df = pd.read_csv(f, usecols=["FinInstrmTp", "XpryDt"])
    sto = pd.to_datetime(df.loc[df["FinInstrmTp"] == "STO", "XpryDt"]).dt.normalize()
    for ts in sto.unique():
        ts = pd.Timestamp(ts)
        per_month[ts.to_period("M")].add(ts)
    if i % 200 == 0:
        print(f"  {i}/{len(files)} files", flush=True)

expiries = {m: min(dts) for m, dts in per_month.items()}
cal = pd.DataFrame({"date": sorted(expiries.values())})
cal["date"] = cal["date"].dt.strftime("%Y-%m-%d")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
cal.to_csv(OUT, index=False)
print(f"{len(cal)} monthly expiries "
      f"({cal['date'].iloc[0]} .. {cal['date'].iloc[-1]}) -> {os.path.abspath(OUT)}")

# ---- spot checks -----------------------------------------------------------
d = pd.to_datetime(cal["date"])
pre = d[d < "2025-01-01"]
post = d[d >= "2025-09-01"]
print("\nweekday counts pre-2025:", pre.dt.day_name().value_counts().to_dict())
print("weekday counts from Sep-2025:", post.dt.day_name().value_counts().to_dict())
print("\nsix-month spot check:")
pick = ["2023-03", "2023-06", "2024-03", "2024-07", "2025-08", "2025-10"]
for m in pick:
    sel = cal[cal["date"].str.startswith(m)]
    if len(sel):
        ts = pd.Timestamp(sel["date"].iloc[0])
        print(f"  {m}: {ts.date()} ({ts.day_name()}), day-of-month {ts.day}")
last_thu_gap = [(pd.Timestamp(x).day,) for x in pre.dt.strftime("%Y-%m-%d")]
dom = pd.Series([pd.Timestamp(x).day for x in d.dt.strftime("%Y-%m-%d")])
print(f"\nday-of-month: min {dom.min()} p05 {dom.quantile(.05):.0f} "
      f"median {dom.median():.0f} max {dom.max()}")
