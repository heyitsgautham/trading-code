#!/usr/bin/env python
"""Refresh raw NSE corporate-actions calendar (ex-date, ratio/subject, type)
into backtest/data/corp_actions/corp_actions_full.csv. One API call returns
the full history (2021-01-01 -> today) -- no day-loop needed, source is not
date-partitioned. Re-run to refresh; overwrites (idempotent). Source:
nseindia.com, free, no auth/cookie needed. Cross-check/backfill ca_factors.csv
against this raw feed -- ca_factors is currently derived from price-gap
inference and can miss small-ratio events."""
from datetime import date
from pathlib import Path

import pandas as pd
import requests

DATA = Path(__file__).resolve().parents[1] / "data"
OUT = DATA / "corp_actions"
OUT.mkdir(exist_ok=True)
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "application/json"}
URL = "https://www.nseindia.com/api/corporates-corporateActions"

r = requests.get(URL, headers=UA, params={
    "index": "equities",
    "from_date": "01-01-2021",
    "to_date": date.today().strftime("%d-%m-%Y"),
}, timeout=60)
r.raise_for_status()
df = pd.DataFrame(r.json())
df.to_csv(OUT / "corp_actions_full.csv", index=False)
print(f"DONE rows={len(df)} -> {OUT / 'corp_actions_full.csv'}", flush=True)
