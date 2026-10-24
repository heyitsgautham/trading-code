#!/usr/bin/env python
"""Validate dhan_options_1m index harvest against official NSE bhav_full.
Same method as HF validation: per sampled day, last-1m close vs ClsPric,
last-1m OI vs OpnIntrst, per (inferred expiry, strike, side)."""
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import glob
import os
import random

import pandas as pd

HARV = str(DATA / "dhan_options_1m")
BHAV = str(DATA / "bhav_full")
random.seed(11)

bhav_days = sorted(os.path.basename(f)[:8] for f in glob.glob(BHAV + "/*.csv.gz"))
sample = sorted(random.sample(bhav_days, 12))
iso_days = [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in sample]
print("days:", iso_days)

bhav_map = {}   # (iso, und) -> dict
for day, iso in zip(sample, iso_days):
    b = pd.read_csv(f"{BHAV}/{day}.csv.gz")
    for und in ("NIFTY", "BANKNIFTY"):
        ido = b[(b.FinInstrmTp == "IDO") & (b.TckrSymb == und)].copy()
        if ido.empty:
            continue
        ido["XpryDt"] = pd.to_datetime(ido.XpryDt)
        expiries = sorted(ido.XpryDt.unique())
        monthly = {}
        for e in expiries:
            monthly[pd.Timestamp(e).to_period("M")] = e
        ts = pd.Timestamp(iso)
        bhav_map[(iso, und)] = dict(
            frame=ido.set_index(["XpryDt", "StrkPric", "OptnTp"]),
            WEEK=min((e for e in expiries if e >= ts), default=None),
            MONTH=min((e for e in sorted(monthly.values()) if e >= ts), default=None))

rows = []
for pq in sorted(glob.glob(f"{HARV}/NIFTY/*/*.parquet") + glob.glob(f"{HARV}/BANKNIFTY/*/*.parquet")):
    und = pq.split("/")[-3]
    flag = pq.split("/")[-2]
    side = "CE" if pq.endswith("_CALL.parquet") else "PE"
    h = pd.read_parquet(pq, columns=["ts", "close", "oi", "strike", "spot"])
    h["date"] = pd.to_datetime(h.ts + 19800, unit="s").dt.strftime("%Y-%m-%d")  # IST date
    for iso in iso_days:
        bm = bhav_map.get((iso, und))
        if bm is None or bm[flag] is None:
            continue
        hd = h[h.date == iso]
        if hd.empty:
            continue
        last = hd.sort_values("ts").iloc[-1]
        try:
            o = bm["frame"].loc[(bm[flag], float(last.strike), side)]
        except KeyError:
            rows.append(dict(day=iso, und=und, flag=flag, side=side,
                             strike=float(last.strike), matched=False))
            continue
        if isinstance(o, pd.DataFrame):
            o = o.iloc[0]
        rows.append(dict(
            day=iso, und=und, flag=flag, side=side, strike=float(last.strike), matched=True,
            close_h=float(last.close), close_n=float(o.ClsPric),
            close_diff_pct=abs(last.close - o.ClsPric) / max(o.ClsPric, 0.05) * 100,
            oi_ratio=(last.oi / o.OpnIntrst) if o.OpnIntrst else None))

r = pd.DataFrame(rows)
r.to_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dhan_validation.csv"), index=False)
m = r[r.matched]
print(f"\ncontract-days: {len(r)}, matched: {len(m)} ({len(m)/len(r)*100:.0f}%)")
big = m[m.close_n > 20]   # skip micro-premium % noise
print(f"close diff % (premium>20): median {big.close_diff_pct.median():.2f}  "
      f"p90 {big.close_diff_pct.quantile(.9):.2f}  max {big.close_diff_pct.max():.2f}")
oi = m.dropna(subset=["oi_ratio"])
print(f"OI ratio: median {oi.oi_ratio.median():.4f}  p10 {oi.oi_ratio.quantile(.1):.4f}  "
      f"p90 {oi.oi_ratio.quantile(.9):.4f}")
print("\nby underlying:")
print(m.groupby("und").close_diff_pct.median().round(2).to_string())
print("\nunmatched sample:")
print(r[~r.matched].head(8).to_string(index=False))
