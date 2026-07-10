#!/usr/bin/env python
"""Extend spot 1m archive back to 2021-07-08 via Dhan equity intraday.
Output: backtest/data/1m_ext2021/{SYM}.csv.gz (same schema as 1m/), kept
separate from the canonical Alice Blue archive; merge at loader level."""
from pathlib import Path
DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import time
from datetime import date, timedelta
from pathlib import Path
import pandas as pd
import requests

OUT = DATA / "1m_ext2021"
OUT.mkdir(exist_ok=True)

_ensure_scrip()
sm = pd.read_csv(SCRIP, low_memory=False)
eq = sm[(sm.SEM_EXM_EXCH_ID == "NSE") & (sm.SEM_SEGMENT == "E") &
        (sm.SEM_INSTRUMENT_NAME == "EQUITY")]
id_map = dict(zip(eq.SEM_TRADING_SYMBOL, eq.SEM_SMST_SECURITY_ID))
syms = sorted(f.name[:-7] for f in (DATA / "1m").glob("*.csv.gz"))

def call(sid, frm, to):
    for a in range(8):
        try:
            r = requests.post("https://api.dhan.co/v2/charts/intraday",
                headers={"access-token": TOKEN_FILE.read_text().strip()},
                json={"securityId": str(sid), "exchangeSegment": "NSE_EQ",
                      "instrument": "EQUITY", "interval": "1",
                      "fromDate": frm, "toDate": to}, timeout=40)
            if r.status_code == 429:
                time.sleep(10 * (a + 1)); continue
            d = r.json()
            if "open" in d:
                return d
            if "DH-905" in str(d):
                time.sleep(2 * (a + 1)); continue
            print("ERR", str(d)[:100], flush=True); return None
        except Exception:
            time.sleep(3 * (a + 1))
    return None

for i, sym in enumerate(syms):
    fn = OUT / f"{sym}.csv.gz"
    if fn.exists() or sym not in id_map:
        continue
    parts = []
    for frm, to in [("2021-07-08", "2021-10-01"), ("2021-10-01", "2022-01-01")]:
        got = call(id_map[sym], frm, to)
        if got and got.get("timestamp"):
            parts.append(pd.DataFrame({k: got[k] for k in
                ("open", "high", "low", "close", "volume", "timestamp")}))
        time.sleep(1.2)
    if not parts:
        print(f"[{i+1}/{len(syms)}] {sym}: NO DATA", flush=True)
        continue
    df = pd.concat(parts).drop_duplicates("timestamp").sort_values("timestamp")
    df["datetime"] = pd.to_datetime(df.timestamp + 19800, unit="s").dt.strftime("%Y-%m-%d %H:%M:%S")
    df[["datetime", "open", "high", "low", "close", "volume"]].to_csv(
        fn, index=False, compression="gzip")
    print(f"[{i+1}/{len(syms)}] {sym}: {len(df)} rows", flush=True)
print("DONE", flush=True)
