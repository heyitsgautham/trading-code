#!/usr/bin/env python
"""Backfill full NSE F&O bhavcopy (UDiFF, 2024-01-01 onward) into
backtest/data/bhav_full/YYYYMMDD.csv.gz — futures + stock options + major index
options, with OI columns. Resumable (skips existing files)."""
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import io
import time
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

OUT = DATA / "bhav_full"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*"}
URL = "https://nsearchives.nseindia.com/content/fo/BhavCopy_NSE_FO_0_0_0_%Y%m%d_F_0000.csv.zip"
IDX_KEEP = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"}
COLS = ["FinInstrmTp", "TckrSymb", "XpryDt", "StrkPric", "OptnTp",
        "ClsPric", "SttlmPric", "TtlTradgVol", "OpnIntrst", "ChngInOpnIntrst"]

sess = requests.Session(); sess.headers.update(UA)
d, end = date(2024, 1, 1), date(2026, 7, 7)
ok = fail = skip = 0
while d <= end:
    fn = OUT / (d.strftime("%Y%m%d") + ".csv.gz")
    if d.weekday() >= 5 or fn.exists():
        skip += 1; d += timedelta(days=1); continue
    try:
        r = sess.get(d.strftime(URL), timeout=30)
        if r.status_code == 200 and len(r.content) > 500:
            z = zipfile.ZipFile(io.BytesIO(r.content))
            df = pd.read_csv(z.open(z.namelist()[0]), low_memory=False)
            m = df["FinInstrmTp"].isin(["STF", "STO"]) | (
                df["FinInstrmTp"].isin(["IDF", "IDO"]) & df["TckrSymb"].isin(IDX_KEEP))
            df.loc[m, COLS].to_csv(fn, index=False, compression="gzip")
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
