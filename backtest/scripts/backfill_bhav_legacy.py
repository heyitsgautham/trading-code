#!/usr/bin/env python
"""Backfill NSE F&O bhavcopy 2022-2023 via legacy foDDMMMYYYYbhav.csv.zip into
backtest/data/bhav_full/YYYYMMDD.csv.gz, same schema as UDiFF backfill."""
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
URL = "https://nsearchives.nseindia.com/content/historical/DERIVATIVES/%Y/%b/fo%d%b%Ybhav.csv.zip"
IDX_KEEP = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"}
IMAP = {"FUTIDX": "IDF", "FUTSTK": "STF", "OPTIDX": "IDO", "OPTSTK": "STO"}

sess = requests.Session()
sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
d, end = date(2022, 1, 1), date(2023, 12, 31)
ok = fail = 0
while d <= end:
    fn = OUT / (d.strftime("%Y%m%d") + ".csv.gz")
    if d.weekday() >= 5 or fn.exists():
        d += timedelta(days=1); continue
    try:
        r = sess.get(d.strftime(URL).replace(d.strftime("%b"), d.strftime("%b").upper()), timeout=30)
        if r.status_code == 200 and len(r.content) > 500:
            z = zipfile.ZipFile(io.BytesIO(r.content))
            df = pd.read_csv(z.open(z.namelist()[0]))
            df.columns = [c.strip() for c in df.columns]
            df["FinInstrmTp"] = df["INSTRUMENT"].map(IMAP)
            m = df.FinInstrmTp.isin(["STF", "STO"]) | (
                df.FinInstrmTp.isin(["IDF", "IDO"]) & df.SYMBOL.isin(IDX_KEEP))
            f = df[m].copy()
            out = pd.DataFrame({
                "FinInstrmTp": f.FinInstrmTp,
                "TckrSymb": f.SYMBOL,
                "XpryDt": pd.to_datetime(f.EXPIRY_DT, format="%d-%b-%Y").dt.strftime("%Y-%m-%d"),
                "StrkPric": f.STRIKE_PR,
                "OptnTp": f.OPTION_TYP.where(f.FinInstrmTp.isin(["STO", "IDO"]), ""),
                "ClsPric": f.CLOSE,
                "SttlmPric": f.SETTLE_PR,
                "TtlTradgVol": f.CONTRACTS,
                "OpnIntrst": f.OPEN_INT,
                "ChngInOpnIntrst": f.CHG_IN_OI,
            })
            out.to_csv(fn, index=False, compression="gzip")
            ok += 1
        else:
            fail += 1
    except Exception as e:
        print(f"{d}: {e.__class__.__name__} {e}", flush=True)
        fail += 1
    if (ok + fail) % 50 == 0 and ok + fail:
        print(f"[{time.strftime('%H:%M:%S')}] {d}: ok={ok} fail={fail}", flush=True)
    time.sleep(0.35)
    d += timedelta(days=1)
print(f"DONE ok={ok} fail={fail}", flush=True)
