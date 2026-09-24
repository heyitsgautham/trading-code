#!/usr/bin/env python
"""Fetch Binance SPOT 1h klines from the public data dumps (no API key).

Spot leg for the cash-and-carry basis trade: long spot / short perp collects
funding with the directional exposure netted out. 1h is plenty - funding
settles every 8h, so 1m detail buys nothing here and costs 60x the bytes.

Source: https://data.binance.vision/data/spot/monthly/klines/{SYM}/1h/...
Output: backtest/data/crypto_spot_1h/{SYM}.csv.gz  (datetime,close - UTC naive)

Usage: fetch_binance_spot.py [--symbols A,B] [--start 2022-01] [--end 2026-08]
"""
import argparse
import io
import os
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd

BASE = "https://data.binance.vision/data/spot/monthly/klines"
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "data", "crypto_spot_1h")
RAW_DIR = os.path.join(OUT_DIR, "_raw")
COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
        "quote_volume", "count", "taker_buy_volume", "taker_buy_quote", "ignore"]


def months(start, end):
    a = pd.Timestamp(start + "-01")
    b = pd.Timestamp(end + "-01")
    out = []
    while a <= b:
        out.append((a.year, a.month))
        a += pd.offsets.MonthBegin(1)
    return out


def fetch(sym, y, m):
    name = f"{sym}-1h-{y:04d}-{m:02d}.zip"
    dest = os.path.join(RAW_DIR, sym, name)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return dest
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    url = f"{BASE}/{sym}/1h/{name}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "fetch_spot/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read()
    except urllib.error.HTTPError:
        return None  # not published for this symbol/month
    except Exception:
        return None
    tmp = dest + ".tmp"
    with open(tmp, "wb") as f:
        f.write(body)
    os.replace(tmp, dest)
    return dest


def parse(path):
    try:
        with zipfile.ZipFile(path) as z:
            raw = z.read(z.namelist()[0])
    except Exception:
        return None
    head = raw[:64].decode("utf-8", "ignore")
    skip = 0 if head.split(",")[0].strip().isdigit() else 1
    df = pd.read_csv(io.BytesIO(raw), header=None, names=COLS, skiprows=skip)
    ts = pd.to_numeric(df["open_time"], errors="coerce")
    unit = "us" if ts.max() > 1e15 else "ms"
    out = pd.DataFrame({
        "datetime": pd.to_datetime(ts, unit=unit),
        "close": pd.to_numeric(df["close"], errors="coerce"),
    })
    return out.dropna()


def one(sym, ms):
    paths = [p for p in (fetch(sym, y, m) for y, m in ms) if p]
    frames = [d for d in (parse(p) for p in paths) if d is not None]
    if not frames:
        print(f"{sym}: NO DATA", flush=True)
        return
    out_path = os.path.join(OUT_DIR, f"{sym}.csv.gz")
    # Merge with whatever is already on disk - a narrow --start/--end run
    # (e.g. an incremental append) must never truncate history outside the
    # requested month range. Without this, the write below would silently
    # replace the full history with just the fetched months.
    if os.path.exists(out_path):
        old = pd.read_csv(out_path, parse_dates=["datetime"])
        frames = [old] + frames
    full = (pd.concat(frames, ignore_index=True)
            .sort_values("datetime")
            .drop_duplicates("datetime", keep="first"))
    os.makedirs(OUT_DIR, exist_ok=True)
    w = full.copy()
    w["datetime"] = w["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    w.to_csv(out_path, index=False, compression="gzip")
    print(f"{sym}: {len(full)} rows | {full['datetime'].iloc[0]} -> "
          f"{full['datetime'].iloc[-1]}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="")
    ap.add_argument("--start", default="2022-01")
    ap.add_argument("--end", default="2026-08")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    if a.symbols:
        syms = a.symbols.split(",")
    else:
        pdir = os.path.join(HERE, "..", "data", "crypto_1m")
        syms = sorted(f.replace(".csv.gz", "") for f in os.listdir(pdir)
                      if f.endswith(".csv.gz"))
    ms = months(a.start, a.end)
    print(f"{len(syms)} symbols x {len(ms)} months")
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(one, s, ms) for s in syms]
        for f in as_completed(futs):
            f.result()


if __name__ == "__main__":
    main()
