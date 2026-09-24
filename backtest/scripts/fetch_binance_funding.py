#!/usr/bin/env python
"""Fetch Binance USDS-M perpetual futures funding rate history from the
public data dumps (no API key).

Source: https://data.binance.vision/data/futures/um/monthly/fundingRate/...

Output: backtest/data/crypto_funding/{SYM}.csv.gz - gzip CSV, header
datetime,rate - datetime = funding settlement time, UTC naive,
"YYYY-MM-DD HH:MM:SS" (calc_time floored to the second - observed jitter
between calc_time and the settlement grid is under 30ms, so flooring always
lands exactly on the grid). Sorted ascending, deduplicated on datetime
(keep first). rate is a decimal (0.0001 = 1bp per interval).

Raw zips are cached under backtest/data/crypto_funding/_raw/{SYM}/ so
re-runs are incremental.

Symbols default to every {SYM}.csv.gz present in backtest/data/crypto_1m/
at run time, re-globbed again at the end of the run to pick up any symbol a
concurrent kline-fetch job added while this script was running.

Usage:
    fetch_binance_funding.py [--symbols BTCUSDT,ETHUSDT] [--start 2022-01]
                              [--end 2026-08]
                              [--out-dir backtest/data/crypto_funding]
                              [--workers 12]
"""
import argparse
import io
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import pandas as pd

BASE = "https://data.binance.vision/data/futures/um/monthly/fundingRate"
BACKTEST_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OUT_DIR = BACKTEST_DIR / "data" / "crypto_funding"
KLINES_DIR = BACKTEST_DIR / "data" / "crypto_1m"
FUNDING_COLS = ["calc_time", "funding_interval_hours", "last_funding_rate"]


def monthly_url(sym, y, m):
    return f"{BASE}/{sym}/{sym}-fundingRate-{y:04d}-{m:02d}.zip"


def month_range(start, end):
    sy, sm = (int(x) for x in start.split("-"))
    ey, em = (int(x) for x in end.split("-"))
    months = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append((y, m))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


def fetch_url(url, dest, retries=3):
    """Download url -> dest (atomic write via .tmp rename). Returns
    'cached' | 'ok' | '404' | 'failed'. 404 is a normal "not listed that
    month" signal, not retried; other errors are retried with backoff."""
    if dest.exists() and dest.stat().st_size > 0:
        return "cached"
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "fetch_binance_funding/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(data)
            tmp.rename(dest)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return "404"
            last_err = e
        except Exception as e:
            last_err = e
        if attempt < retries:
            time.sleep(2 ** attempt)
    print(f"  FAILED after {retries} attempts: {url} ({last_err})", flush=True)
    return "failed"


def parse_zip(path):
    """Return a DataFrame with columns datetime (naive UTC Timestamp),
    rate (float) - or None if the archive is empty/corrupt."""
    try:
        with zipfile.ZipFile(path) as zf:
            name = zf.namelist()[0]
            content = zf.read(name)
    except zipfile.BadZipFile:
        print(f"  BAD ZIP (will retry on next run): {path}", flush=True)
        path.unlink(missing_ok=True)
        return None
    if not content.strip():
        return None
    first_line = content.split(b"\n", 1)[0].decode()
    first_field = first_line.split(",")[0].strip()
    try:
        int(first_field)
        header = None  # no header row, first line is data
    except ValueError:
        header = 0  # header row present, skip it

    df = pd.read_csv(io.BytesIO(content), header=header, names=FUNDING_COLS)
    if df.empty:
        return None

    ct = df["calc_time"].to_numpy(dtype="int64")
    dt = pd.to_datetime(ct, unit="ms", utc=True).tz_localize(None)
    out = pd.DataFrame({"datetime": dt, "rate": df["last_funding_rate"].astype(float)})
    return out


def process_symbol(sym, months, raw_dir, out_path, workers):
    raw_dir.mkdir(parents=True, exist_ok=True)

    tasks = [(y, m, monthly_url(sym, y, m),
               raw_dir / f"{sym}-fundingRate-{y:04d}-{m:02d}.zip") for y, m in months]
    status = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_url, url, dest): (y, m, dest) for y, m, url, dest in tasks}
        for fut in as_completed(futs):
            y, m, dest = futs[fut]
            status[(y, m)] = (fut.result(), dest)

    frames = []
    for y, m in months:
        st, dest = status[(y, m)]
        if st in ("ok", "cached"):
            df = parse_zip(dest)
            if df is not None:
                frames.append(df)
        elif st == "failed":
            print(f"  {sym} {y:04d}-{m:02d}: download failed, skipping", flush=True)
        # st == "404" (not listed yet that month) or unattempted -> silent skip

    if not frames:
        print(f"{sym}: NO DATA", flush=True)
        return None

    full = pd.concat(frames, ignore_index=True)
    # Merge with whatever is already on disk - a narrow --start/--end run
    # (e.g. an incremental append) must never truncate history outside the
    # requested month range. Without this, out_path.to_csv() below would
    # silently replace the full history with just the fetched months.
    if out_path.exists():
        old = pd.read_csv(out_path, parse_dates=["datetime"])
        full = pd.concat([old, full], ignore_index=True)
    full = full.sort_values("datetime").drop_duplicates(subset="datetime", keep="first")
    full = full.reset_index(drop=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    to_write = full.copy()
    to_write["datetime"] = to_write["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    to_write.to_csv(out_path, index=False, compression="gzip")

    n = len(full)
    first, last = full["datetime"].iloc[0], full["datetime"].iloc[-1]
    print(f"{sym}: {n} rows | {first} -> {last} -> {out_path}", flush=True)
    return {"symbol": sym, "rows": n, "first": first, "last": last, "path": out_path}


def discover_symbols():
    return sorted(p.name[:-len(".csv.gz")] for p in KLINES_DIR.glob("*.csv.gz"))


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", default=None,
                    help="comma-separated symbols (default: every {SYM}.csv.gz in crypto_1m/)")
    p.add_argument("--start", default="2022-01", help="YYYY-MM, inclusive (default 2022-01)")
    p.add_argument("--end", default="2026-08", help="YYYY-MM, inclusive (default 2026-08)")
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR),
                    help=f"output dir (default {DEFAULT_OUT_DIR})")
    p.add_argument("--workers", type=int, default=12, help="parallel download workers (default 12)")
    return p.parse_args()


def main():
    args = parse_args()
    months = month_range(args.start, args.end)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    explicit_symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None

    symbols_start = explicit_symbols or discover_symbols()
    print(f"=== symbols at start ({len(symbols_start)}): {symbols_start} ===", flush=True)

    done = set()
    summaries = []

    def run(symbols):
        for sym in symbols:
            if sym in done:
                continue
            print(f"=== {sym} ({len(months)} months, {args.start}..{args.end}) ===", flush=True)
            raw_dir = out_dir / "_raw" / sym
            out_path = out_dir / f"{sym}.csv.gz"
            summary = process_symbol(sym, months, raw_dir, out_path, args.workers)
            done.add(sym)
            if summary:
                summaries.append(summary)

    run(symbols_start)

    if explicit_symbols is None:
        symbols_end = discover_symbols()
        new_syms = [s for s in symbols_end if s not in done]
        if new_syms:
            print(f"=== new symbols appeared during run, fetching too: {new_syms} ===", flush=True)
            run(new_syms)

    print("\n=== SUMMARY ===", flush=True)
    for s in summaries:
        print(f"{s['symbol']:10s} rows={s['rows']:>6d}  {s['first']} -> {s['last']}", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
