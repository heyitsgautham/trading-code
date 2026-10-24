#!/usr/bin/env python
"""Fetch via Dhan intraday/daily charts API: NIFTY + BANKNIFTY 1m spot (5yr)
and INDIA VIX daily. Output: backtest/data/idx_1m/{SYM}.parquet, idx/VIX_daily.csv.gz"""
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

OUT_1M = DATA / "idx_1m"
OUT_IDX = DATA / "idx"
OUT_1M.mkdir(exist_ok=True)

def call(endpoint, body):
    for a in range(4):
        try:
            r = requests.post(f"https://api.dhan.co/v2/charts/{endpoint}",
                              headers={"access-token": TOKEN_FILE.read_text().strip()},
                              json=body, timeout=40)
            if r.status_code == 429:
                time.sleep(5 * (a + 1)); continue
            d = r.json()
            if "open" in d:
                return d
            if "DH-905" in str(d) and a < 3:
                time.sleep(2 * (a + 1)); continue
            print("ERR", str(d)[:120], flush=True)
            return None
        except Exception:
            time.sleep(3 * (a + 1))
    return None

def fetch_1m(sym, sid):
    fn = OUT_1M / f"{sym}.parquet"
    if fn.exists():
        print(f"{sym} 1m: exists, skip"); return
    parts = []
    d, end = date(2021, 7, 8), date(2026, 7, 8)
    while d < end:
        e = min(d + timedelta(days=85), end)
        got = call("intraday", {"securityId": str(sid), "exchangeSegment": "IDX_I",
                                "instrument": "INDEX", "interval": "1",
                                "fromDate": d.isoformat(), "toDate": e.isoformat()})
        if got and got.get("timestamp"):
            parts.append(pd.DataFrame({k: got[k] for k in
                                       ("open", "high", "low", "close", "volume", "timestamp")}))
        time.sleep(0.4)
        d = e
    df = pd.concat(parts).drop_duplicates("timestamp").sort_values("timestamp")
    df.to_parquet(fn, index=False)
    print(f"{sym} 1m: {len(df)} rows -> {fn}", flush=True)

def fetch_vix_daily():
    got = call("historical", {"securityId": "21", "exchangeSegment": "IDX_I",
                              "instrument": "INDEX", "expiryCode": 0,
                              "fromDate": "2021-07-08", "toDate": "2026-07-08"})
    if not got:
        print("VIX daily failed"); return
    df = pd.DataFrame({k: got[k] for k in ("open", "high", "low", "close", "timestamp")})
    df["date"] = pd.to_datetime(df.timestamp, unit="s").dt.date
    df[["date", "open", "high", "low", "close"]].to_csv(
        OUT_IDX / "INDIAVIX_daily.csv.gz", index=False, compression="gzip")
    print(f"VIX daily: {len(df)} rows", flush=True)

fetch_vix_daily()
for sym, sid in [("NIFTY", 13), ("BANKNIFTY", 25), ("FINNIFTY", 27), ("INDIAVIX", 21)]:
    fetch_1m(sym, sid)
print("DONE", flush=True)
