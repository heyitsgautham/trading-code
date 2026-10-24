#!/usr/bin/env python
"""Validate dhan_options_1m STOCKS vs bhav_full (STO rows). Sample syms x days,
last-1m close vs ClsPric, OI vs OpnIntrst, expiry = nearest monthly >= date."""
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
random.seed(7)

syms = sorted(d for d in os.listdir(HARV) if d not in ("NIFTY", "BANKNIFTY"))
sample_syms = random.sample(syms, 25)
bhav_days = sorted(os.path.basename(f)[:8] for f in glob.glob(BHAV + "/*.csv.gz"))
sample_days = sorted(random.sample(bhav_days, 10))
iso_days = [f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in sample_days]
print("syms:", sample_syms)
print("days:", iso_days)

bhav_map = {}
for day, iso in zip(sample_days, iso_days):
    b = pd.read_csv(f"{BHAV}/{day}.csv.gz")
    sto = b[(b.FinInstrmTp == "STO") & (b.TckrSymb.isin(sample_syms))].copy()
    sto["XpryDt"] = pd.to_datetime(sto.XpryDt)
    ts = pd.Timestamp(iso)
    for sym, g in sto.groupby("TckrSymb"):
        exp = min((e for e in g.XpryDt.unique() if e >= ts), default=None)
        if exp is not None:
            bhav_map[(iso, sym)] = dict(
                frame=g.set_index(["XpryDt", "StrkPric", "OptnTp"]), exp=exp)

rows = []
for sym in sample_syms:
    for pq in sorted(glob.glob(f"{HARV}/{sym}/MONTH/*.parquet")):
        side = "CE" if pq.endswith("_CALL.parquet") else "PE"
        h = pd.read_parquet(pq, columns=["ts", "close", "oi", "strike"])
        if h.empty:
            continue
        h["date"] = pd.to_datetime(h.ts + 19800, unit="s").dt.strftime("%Y-%m-%d")
        for iso in iso_days:
            bm = bhav_map.get((iso, sym))
            if bm is None:
                continue
            hd = h[h.date == iso]
            if hd.empty:
                continue
            last = hd.sort_values("ts").iloc[-1]
            try:
                o = bm["frame"].loc[(bm["exp"], float(last.strike), side)]
            except KeyError:
                rows.append(dict(day=iso, sym=sym, side=side,
                                 strike=float(last.strike), matched=False))
                continue
            if isinstance(o, pd.DataFrame):
                o = o.iloc[0]
            rows.append(dict(
                day=iso, sym=sym, side=side, strike=float(last.strike), matched=True,
                close_h=float(last.close), close_n=float(o.ClsPric),
                close_diff_pct=abs(last.close - o.ClsPric) / max(o.ClsPric, 0.05) * 100,
                oi_ratio=(last.oi / o.OpnIntrst) if o.OpnIntrst else None))

r = pd.DataFrame(rows)
r.to_csv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "stocks_validation.csv"), index=False)
m = r[r.matched]
print(f"\ncontract-days: {len(r)}, matched: {len(m)} ({len(m)/len(r)*100:.1f}%)")
big = m[m.close_n > 20]
print(f"close diff % (premium>20): median {big.close_diff_pct.median():.2f}  "
      f"p90 {big.close_diff_pct.quantile(.9):.2f}  max {big.close_diff_pct.max():.2f}")
oi = m.dropna(subset=["oi_ratio"])
print(f"OI ratio: median {oi.oi_ratio.median():.4f}  p10 {oi.oi_ratio.quantile(.1):.4f}  "
      f"p90 {oi.oi_ratio.quantile(.9):.4f}")
print("\nunmatched by sym:")
print(r[~r.matched].groupby("sym").size().sort_values(ascending=False).head(10).to_string())
