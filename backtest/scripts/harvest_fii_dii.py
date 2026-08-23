#!/usr/bin/env python
"""Capture today's FII/DII cash-market net-flow snapshot into
backtest/data/fii_dii/YYYYMMDD.csv. Resumable (skips if today's file
exists). Source: nseindia.com, free, no auth. LIVE-ONLY endpoint -- NSE
doesn't expose a date-range/historical version, so this only builds history
from whenever it starts being run daily; no backfill is possible.
Columns: category (DII/FII-FPI), date, buyValue, sellValue, netValue (Rs cr)."""
from datetime import date
from pathlib import Path

import pandas as pd
import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "fii_dii"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "application/json"}
URL = "https://www.nseindia.com/api/fiidiiTradeReact"

fn = OUT / (date.today().strftime("%Y%m%d") + ".csv")
if fn.exists():
    print(f"SKIP already have {fn}", flush=True)
else:
    r = requests.get(URL, headers=UA, timeout=30)
    r.raise_for_status()
    df = pd.DataFrame(r.json())
    df.to_csv(fn, index=False)
    print(f"DONE rows={len(df)} -> {fn}", flush=True)
