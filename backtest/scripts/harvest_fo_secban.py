#!/usr/bin/env python
"""Backfill NSE F&O security-ban-list history into
backtest/data/fo_secban/YYYYMMDD.csv (raw text, one line per symbol in ban
that trade date, or 'NIL'). Resumable (skips existing files). Source:
nsearchives.nseindia.com, free, no auth."""
import time
from datetime import date, timedelta
from pathlib import Path

import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "fo_secban"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"}
URL = "https://nsearchives.nseindia.com/archives/fo/sec_ban/fo_secban_%d%m%Y.csv"

sess = requests.Session(); sess.headers.update(UA)
d, end = date(2021, 7, 8), date.today()
ok = fail = skip = 0
while d <= end:
    fn = OUT / (d.strftime("%Y%m%d") + ".csv")
    if d.weekday() >= 5 or fn.exists():
        skip += 1; d += timedelta(days=1); continue
    try:
        r = sess.get(d.strftime(URL), timeout=30)
        if r.status_code == 200 and len(r.content) > 0:
            fn.write_bytes(r.content)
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
