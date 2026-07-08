"""Bulk-download historical 1-minute OHLCV for every F&O cash equity.

Fetches from Alice Blue a3 chart/history (read-only; no order endpoints touched)
in 180-day chunks per stock, walking back until the API runs out of data
(~2-3 years on NSE cash). One csv.gz per symbol lands in backtest/data/1m/.

Standalone on purpose: reuses alert-system's session.json + contract-master
CSVs but imports nothing from server.py, so the live scanner is untouched.
Re-running skips symbols whose file already exists (crash-resume).

Docs note: NSE history is served 5:30 PM-8 AM on weekdays and all
weekend/holiday hours; empirically it also works right after market close.
If the first (sanity) stock returns nothing, we abort with that hint.
"""
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

HERE = Path(__file__).resolve().parent                 # trading/backtest
ALERT_DIR = HERE.parent / "alert-system"
OUT_DIR = HERE / "data" / "1m"

BASE = "https://a3.aliceblueonline.com/"
HISTORY_EP = BASE + "open-api/od/ChartAPIService/api/chart/history"
IST = "Asia/Kolkata"

CHUNK_DAYS = 180            # ~124 trading days x 375 candles = ~46k, well under the ~92k/request cap
MAX_LOOKBACK_DAYS = 4 * 365 # probe further than the documented 2y; stop early on empties
EMPTY_CHUNKS_TO_STOP = 2    # consecutive empty chunks = start of this stock's data reached
MIN_INTERVAL = 0.55         # same 2 req/s budget the scanner uses


def log(msg):
    print(f"[{datetime.now():%H:%M:%S}] {msg}", flush=True)


def load_session():
    d = json.loads((ALERT_DIR / "session.json").read_text())
    if d.get("day") != datetime.now().strftime("%Y-%m-%d"):
        log("WARNING: session.json is not from today; a 401 will abort the run")
    return d["token"]


def build_universe():
    """[(symbol, nse_cash_token)] — same rule as alert-system/server.py."""
    nfo = pd.read_csv(ALERT_DIR / "NFO.csv")
    fno_syms = sorted(
        s for s in nfo[nfo["Instrument Type"] == "FUTSTK"]["Symbol"].unique()
        if isinstance(s, str) and "NSETEST" not in s
    )
    nse = pd.read_csv(ALERT_DIR / "NSE.csv")
    eq = nse[nse["Group Name"] == "EQ"] if "Group Name" in nse else nse
    tok_by_sym = {}
    for _, row in eq.iterrows():
        tok_by_sym.setdefault(str(row["Symbol"]).upper(), int(row["Token"]))
    return [(s, tok_by_sym[s.upper()]) for s in fno_syms if s.upper() in tok_by_sym]


_last_hit = 0.0


def _throttle():
    global _last_hit
    gap = MIN_INTERVAL - (time.time() - _last_hit)
    if gap > 0:
        time.sleep(gap)
    _last_hit = time.time()


def fetch_chunk(token_hdr, inst_token, from_dt, to_dt):
    """One chart/history call -> list of candle dicts. Retries transient errors."""
    payload = {"token": str(inst_token), "exchange": "NSE", "resolution": "1",
               "from": f"{int(from_dt.timestamp())}000",
               "to": f"{int(to_dt.timestamp())}000"}
    for attempt in range(3):
        _throttle()
        try:
            r = requests.post(HISTORY_EP, json=payload,
                              headers={"Authorization": f"Bearer {token_hdr}"}, timeout=25)
        except requests.RequestException as e:
            log(f"    network error ({e.__class__.__name__}), retry {attempt + 1}/3")
            time.sleep(2 + 3 * attempt)
            continue
        if r.status_code == 401:
            sys.exit("FATAL: 401 from chart API — session expired; log in via the "
                     "alert-system dashboard (localhost:9000) and rerun.")
        if r.status_code >= 500:
            log(f"    HTTP {r.status_code}, retry {attempt + 1}/3")
            time.sleep(2 + 3 * attempt)
            continue
        j = r.json()
        return j.get("result") or []
    return []


def to_frame(rows):
    df = pd.DataFrame(rows)
    df.columns = [c.lower() for c in df.columns]
    dt = pd.to_datetime(df["time"], errors="coerce")       # naive IST string form
    df["datetime"] = dt.dt.floor("min")                    # API stamps odd seconds (09:15:59)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["datetime", "close"])[
        ["datetime", "open", "high", "low", "close", "volume"]]


def download_symbol(token_hdr, sym, inst_token):
    frames, empty_streak, requests_made = [], 0, 0
    to_dt = datetime.now()
    floor_dt = to_dt - timedelta(days=MAX_LOOKBACK_DAYS)
    while to_dt > floor_dt and empty_streak < EMPTY_CHUNKS_TO_STOP:
        from_dt = to_dt - timedelta(days=CHUNK_DAYS)
        rows = fetch_chunk(token_hdr, inst_token, from_dt, to_dt)
        requests_made += 1
        if rows:
            frames.append(to_frame(rows))
            empty_streak = 0
        else:
            empty_streak += 1
        to_dt = from_dt
    if not frames:
        return None, requests_made
    df = (pd.concat(frames)
            .drop_duplicates(subset="datetime")
            .sort_values("datetime")
            .reset_index(drop=True))
    return df, requests_made


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    token_hdr = load_session()
    universe = build_universe()
    log(f"universe: {len(universe)} F&O cash equities -> {OUT_DIR}")

    manifest, total_rows, total_reqs, t0 = {}, 0, 0, time.time()
    for i, (sym, inst_token) in enumerate(universe, 1):
        out = OUT_DIR / f"{sym}.csv.gz"
        if out.exists():
            log(f"({i}/{len(universe)}) {sym}: exists, skipped")
            continue
        df, reqs = download_symbol(token_hdr, sym, inst_token)
        total_reqs += reqs
        if df is None or df.empty:
            log(f"({i}/{len(universe)}) {sym}: NO DATA")
            if i == 1:
                sys.exit("FATAL: first stock returned nothing — history API may be "
                         "in its market-hours blackout (docs: 5:30 PM-8 AM). "
                         "Rerun after 5:30 PM IST.")
            manifest[sym] = {"rows": 0}
            continue
        df.to_csv(out, index=False, compression="gzip")
        total_rows += len(df)
        manifest[sym] = {"rows": len(df),
                         "first": str(df["datetime"].iloc[0]),
                         "last": str(df["datetime"].iloc[-1])}
        log(f"({i}/{len(universe)}) {sym}: {len(df):,} candles  "
            f"{df['datetime'].iloc[0]:%Y-%m-%d} -> {df['datetime'].iloc[-1]:%Y-%m-%d}  "
            f"({reqs} req)")

    (OUT_DIR / "manifest.json").write_text(json.dumps(manifest, indent=1))
    mins = (time.time() - t0) / 60
    log(f"DONE: {total_rows:,} candles across {len(manifest)} symbols, "
        f"{total_reqs} requests, {mins:.1f} min")


if __name__ == "__main__":
    main()
