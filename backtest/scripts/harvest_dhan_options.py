#!/usr/bin/env python
"""Harvest Dhan expired-options 1m data (rolling, expiryCode=1 = current expiry).

Usage: harvest_dhan_options.py index|stocks
Output: backtest/data/dhan_options_1m/{SYM}/{FLAG}/{STRIKE}_{SIDE}.parquet
Resumable: skips series whose parquet already exists. Token re-read every call
(refresh dhan_token.txt mid-run when the 24h token expires).
"""
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
TOKEN_FILE = Path.home() / ".dhan_token.txt"   # Dhan access token, chmod 600, NEVER commit
SCRIP = DATA / "dhan_scrip_master.csv"

def _ensure_scrip():
    if not SCRIP.exists():
        import requests
        SCRIP.write_bytes(requests.get(
            "https://images.dhan.co/api-data/api-scrip-master.csv", timeout=120).content)
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

OUT = DATA / "dhan_options_1m"
DATA_1M = DATA / "1m"

FROM, TO = date(2021, 7, 8), date(2026, 7, 8)
FIELDS = ["open", "high", "low", "close", "iv", "volume", "strike", "oi", "spot"]
CHUNK = 30
SLEEP = 0.35

def log(m):
    print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

def chunks():
    d = FROM
    while d < TO:
        e = min(d + timedelta(days=CHUNK), TO)
        yield d.isoformat(), e.isoformat()
        d = e

def fetch(sid, inst, flag, strike, side, frm, to, seg="NSE_FNO", code=1):
    body = {"exchangeSegment": seg, "interval": "1", "securityId": str(sid),
            "instrument": inst, "expiryFlag": flag, "expiryCode": code, "strike": strike,
            "drvOptionType": side, "requiredData": FIELDS, "fromDate": frm, "toDate": to}
    for attempt in range(8):
        try:
            r = requests.post("https://api.dhan.co/v2/charts/rollingoption",
                              headers={"access-token": TOKEN_FILE.read_text().strip()},
                              json=body, timeout=40)
            if r.status_code == 429:
                time.sleep(10 * (attempt + 1)); continue
            d = r.json()
            if "data" in d:
                ce = d["data"].get("ce") or d["data"].get("pe")
                if not ce or not ce.get("timestamp"):
                    return pd.DataFrame()
                return pd.DataFrame({f: ce.get(f, []) for f in FIELDS} | {"ts": ce["timestamp"]})
            err = str(d)
            if "DH-905" in err and attempt < 7:      # transient server moods seen in probing
                time.sleep(2 * (attempt + 1)); continue
            if "DH-901" in err or "Invalid" in err and "token" in err.lower():
                log(f"TOKEN PROBLEM — refresh {TOKEN_FILE}"); time.sleep(60); continue
            log(f"ERR {err[:120]}"); return None
        except Exception:
            time.sleep(3 * (attempt + 1))
    return None

def harvest_series(sym, sid, inst, flag, strike, side, seg="NSE_FNO", code=1):
    dirname = flag if code == 1 else f"{flag}_NEXT"
    fn = OUT / sym / dirname / f"{strike}_{side}.parquet"
    if fn.exists():
        return "skip"
    fn.parent.mkdir(parents=True, exist_ok=True)
    parts, failed = [], 0
    for frm, to in chunks():
        df = fetch(sid, inst, flag, strike, side, frm, to, seg, code)
        if df is None:
            failed += 1
        elif len(df):
            parts.append(df)
        time.sleep(SLEEP)
    if failed:
        log(f"{sym}/{flag}/{strike}_{side}: {failed} chunks FAILED — not writing (retry next run)")
        return "fail"
    all_df = pd.concat(parts) if parts else pd.DataFrame(columns=FIELDS + ["ts"])
    all_df.to_parquet(fn, index=False)
    return f"{len(all_df)} rows"

def stock_ids():
    _ensure_scrip()
    sm = pd.read_csv(SCRIP, low_memory=False)
    eq = sm[(sm.SEM_EXM_EXCH_ID == "NSE") & (sm.SEM_SEGMENT == "E") &
            (sm.SEM_INSTRUMENT_NAME == "EQUITY")]
    id_map = dict(zip(eq.SEM_TRADING_SYMBOL, eq.SEM_SMST_SECURITY_ID))
    syms = sorted(f.name[:-7] for f in DATA_1M.glob("*.csv.gz"))
    missing = [s for s in syms if s not in id_map]
    if missing:
        log(f"no securityId for: {missing}")
    return [(s, id_map[s]) for s in syms if s in id_map]

def main():
    phase = sys.argv[1]
    if phase == "index":
        jobs = [(sym, sid, "OPTIDX", flag, f"ATM{o:+d}" if o else "ATM", side)
                for sym, sid in [("NIFTY", 13), ("BANKNIFTY", 25)]
                for flag in ("WEEK", "MONTH")
                for o in range(-10, 11)
                for side in ("CALL", "PUT")]
    elif phase == "stocks":
        jobs = [(sym, sid, "OPTSTK", "MONTH", f"ATM{o:+d}" if o else "ATM", side)
                for sym, sid in stock_ids()
                for o in range(-3, 4)
                for side in ("CALL", "PUT")]
    elif phase == "index2":
        idx = [("FINNIFTY", 27, "NSE_FNO"), ("MIDCPNIFTY", 442, "NSE_FNO"),
               ("SENSEX", 51, "BSE_FNO")]
        jobs = [(sym, sid, "OPTIDX", flag, f"ATM{o:+d}" if o else "ATM", side, seg, 1)
                for sym, sid, seg in idx
                for flag in ("WEEK", "MONTH")
                for o in range(-10, 11)
                for side in ("CALL", "PUT")]
        nxt = idx + [("NIFTY", 13, "NSE_FNO"), ("BANKNIFTY", 25, "NSE_FNO")]
        jobs += [(sym, sid, "OPTIDX", flag, f"ATM{o:+d}" if o else "ATM", side, seg, 2)
                 for sym, sid, seg in nxt
                 for flag in ("WEEK", "MONTH")
                 for o in range(-10, 11)
                 for side in ("CALL", "PUT")]
    else:
        sys.exit("usage: harvest_dhan_options.py index|stocks|index2")
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    log(f"{phase}: {len(jobs)} series x ~{sum(1 for _ in chunks())} chunks, {workers} workers")
    done = [0]

    def run(job):
        sym, sid, inst, flag, strike, side = job[:6]
        res = harvest_series(sym, sid, inst, flag, strike, side, *job[6:])
        done[0] += 1
        if res != "skip":
            log(f"[{done[0]}/{len(jobs)}] {sym} {flag} {strike} {side}: {res}")

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(run, jobs))
    log("DONE")

if __name__ == "__main__":
    main()
