#!/usr/bin/env python
"""Backfill NSE daily close for ALL indices (Nifty 50/100/200/500, Midcap,
Smallcap, sectoral, etc.) into backtest/data/ind_close/YYYYMMDD.csv.gz.
Resumable (skips existing files). Source: nsearchives.nseindia.com, free,
no auth. Columns: Index Name,Index Date,Open/High/Low/Closing Index Value,
Points Change,Change(%),Volume,Turnover (Rs. Cr.),P/E,P/B,Div Yield."""
import io
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "ind_close"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"}
URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_%d%m%Y.csv"

sess = requests.Session(); sess.headers.update(UA)
d, end = date(2021, 7, 8), date.today()
ok = fail = skip = 0
while d <= end:
    fn = OUT / (d.strftime("%Y%m%d") + ".csv.gz")
    if d.weekday() >= 5 or fn.exists():
        skip += 1; d += timedelta(days=1); continue
    try:
        r = sess.get(d.strftime(URL), timeout=30)
        if r.status_code == 200 and len(r.content) > 500:
            df = pd.read_csv(io.BytesIO(r.content))
            # NSE serves the prior trading day's file (mislabeled) on holidays
            # instead of 404ing -- reject if content date != requested date.
            # NSE also occasionally swaps day/month when both are <=12 -- try
            # both orders before rejecting as stale.
            raw = df["Index Date"].iloc[0].strip()
            try:
                got = pd.to_datetime(raw, format="%d-%m-%Y").date()
            except ValueError:
                got = None
            if got != d:
                try:
                    got = pd.to_datetime(raw, format="%m-%d-%Y").date()
                except ValueError:
                    got = None
            if got != d:
                fail += 1
            else:
                df.to_csv(fn, index=False, compression="gzip")
                ok += 1
        else:
            fail += 1
    except Exception as e:
        print(f"{d}: {e.__class__.__name__} {e}", flush=True)
        fail += 1
    if (ok + fail) % 50 == 0 and ok + fail:
        print(f"[{time.strftime('%H:%M:%S')}] {d}: ok={ok} fail={fail}", flush=True)
    time.sleep(0.3)
    d += timedelta(days=1)
print(f"DONE ok={ok} fail={fail} skipped={skip} -> {OUT}", flush=True)
