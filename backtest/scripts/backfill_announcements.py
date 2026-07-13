#!/usr/bin/env python3
"""Backfill NSE corporate-announcements archive, one jsonl.gz per calendar day.

Source: https://www.nseindia.com/api/corporate-announcements (needs curl_cffi
Chrome TLS impersonation + warmed session cookies, same as buildup-scanner).
Resumable: existing day files are skipped. ~0.5s throttle.

Usage: python3.11 scripts/backfill_announcements.py [START YYYY-MM-DD] [END YYYY-MM-DD]
Default range: 2022-01-01 .. today. Output: backtest/data/announcements/{YYYYMMDD}.jsonl.gz
"""

import gzip
import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path

from curl_cffi import requests as cr

OUT = Path(__file__).resolve().parents[1] / "data" / "announcements"
API = "https://www.nseindia.com/api/corporate-announcements?index=equities&from_date={d}&to_date={d}"
REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
KEEP = ["an_dt", "sort_date", "symbol", "desc", "attchmntText", "sm_name", "smIndustry", "seq_id"]
THROTTLE = 0.5


def new_session():
    s = cr.Session(impersonate="chrome")
    s.get("https://www.nseindia.com", timeout=25)
    return s


def fetch_day(s, d):
    url = API.format(d=d.strftime("%d-%m-%Y"))
    r = s.get(url, headers={"Referer": REFERER}, timeout=30)
    r.raise_for_status()
    rows = r.json()
    if not isinstance(rows, list):
        raise ValueError(f"unexpected payload type {type(rows)}")
    return [{k: x.get(k) for k in KEEP} for x in rows]


def main():
    start = date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date(2022, 1, 1)
    end = date.fromisoformat(sys.argv[2]) if len(sys.argv) > 2 else date.today()
    OUT.mkdir(parents=True, exist_ok=True)
    s = new_session()
    d, done, total_rows = start, 0, 0
    while d <= end:
        path = OUT / f"{d:%Y%m%d}.jsonl.gz"
        if path.exists():
            d += timedelta(days=1)
            continue
        for attempt in range(3):
            try:
                rows = fetch_day(s, d)
                break
            except Exception as exc:
                print(f"{d} attempt {attempt + 1} failed: {exc}", flush=True)
                time.sleep(3 * (attempt + 1))
                s = new_session()
        else:
            print(f"{d}: GIVING UP after 3 attempts — rerun to resume", flush=True)
            sys.exit(1)
        tmp = path.with_suffix(".tmp")
        with gzip.open(tmp, "wt") as f:
            for row in rows:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
        tmp.rename(path)
        done += 1
        total_rows += len(rows)
        if done % 50 == 0:
            print(f"{d}: {done} days fetched, {total_rows} rows so far", flush=True)
        time.sleep(THROTTLE)
        d += timedelta(days=1)
    print(f"DONE: {done} new days, {total_rows} rows", flush=True)


if __name__ == "__main__":
    main()
