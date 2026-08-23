#!/usr/bin/env python
"""Backfill NSE cash-market security-wise bhavcopy (all series, all symbols,
incl. delivery qty/%) into backtest/data/sec_bhavdata/YYYYMMDD.csv.gz.
Resumable (skips existing files). Source: nsearchives.nseindia.com, free,
no auth. Columns: SYMBOL,SERIES,DATE1,PREV_CLOSE,OPEN_PRICE,HIGH_PRICE,
LOW_PRICE,LAST_PRICE,CLOSE_PRICE,AVG_PRICE,TTL_TRD_QNTY,TURNOVER_LACS,
NO_OF_TRADES,DELIV_QTY,DELIV_PER."""
import io
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "sec_bhavdata"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"}
URL = "https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_%d%m%Y.csv"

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
            df = pd.read_csv(io.BytesIO(r.content), encoding="latin1")
            df.columns = df.columns.str.strip()
            # NSE serves the prior trading day's file (mislabeled) on holidays
            # instead of 404ing -- reject if content date != requested date.
            got = pd.to_datetime(df["DATE1"].iloc[0].strip(), format="%d-%b-%Y").date()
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
