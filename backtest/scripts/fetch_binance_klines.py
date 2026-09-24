#!/usr/bin/env python
"""Fetch Binance USDS-M perpetual futures 1m klines from the public data dumps
(no API key). Monthly zips first; falls back to daily zips for any month whose
monthly archive 404s (this naturally covers the current, still-partial month
without any wall-clock special-casing).

Source: https://data.binance.vision/data/futures/um/{monthly,daily}/klines/...

Output: backtest/data/crypto_1m/{SYM}.csv.gz — gzip CSV, header
datetime,open,high,low,close,volume — datetime = bar OPEN time, UTC, naive,
"YYYY-MM-DD HH:MM:SS". Sorted ascending, deduplicated on datetime (keep
first), no NaNs in close. (Repo's backtest/data/1m/ is IST-naive; this is
UTC-naive because crypto trades 24/7 — intentional.)

Raw zips are cached under backtest/data/crypto_1m/_raw/{SYM}/ so re-runs are
incremental.

Usage:
    fetch_binance_klines.py [--symbols BTCUSDT,ETHUSDT,SOLUSDT,DOGEUSDT]
                             [--start 2022-01] [--end 2026-08]
                             [--out-dir backtest/data/crypto_1m] [--workers 8]
"""
import argparse
import calendar
import io
import shutil
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

BASE = "https://data.binance.vision/data/futures/um"
DEFAULT_OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "crypto_1m"
DEFAULT_SYMBOLS = "BTCUSDT,ETHUSDT,SOLUSDT,DOGEUSDT"
KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume",
              "close_time", "quote_volume", "count",
              "taker_buy_volume", "taker_buy_quote_volume", "ignore"]


def monthly_url(sym, y, m):
    return f"{BASE}/monthly/klines/{sym}/1m/{sym}-1m-{y:04d}-{m:02d}.zip"


def daily_url(sym, y, m, d):
    return f"{BASE}/daily/klines/{sym}/1m/{sym}-1m-{y:04d}-{m:02d}-{d:02d}.zip"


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
    'cached' | 'ok' | '404' | 'failed'. 404 is a normal "not published yet"
    signal, not retried; other errors are retried with backoff."""
    if dest.exists() and dest.stat().st_size > 0:
        return "cached"
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "fetch_binance_klines/1.0"})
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
    """Return a DataFrame with columns datetime(naive UTC Timestamp),
    open,high,low,close,volume(float) — or None if the archive is empty/corrupt."""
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

    df = pd.read_csv(io.BytesIO(content), header=header, names=KLINE_COLS)
    if df.empty:
        return None

    ot = df["open_time"].to_numpy(dtype="int64")
    is_us = ot > 10 ** 15  # microseconds (Binance switched some months in 2025)
    ot_ms = pd.Series(ot).where(~pd.Series(is_us), pd.Series(ot) // 1000).to_numpy()
    dt = pd.to_datetime(ot_ms, unit="ms", utc=True).tz_localize(None)

    out = pd.DataFrame({
        "datetime": dt,
        "open": df["open"].astype(float),
        "high": df["high"].astype(float),
        "low": df["low"].astype(float),
        "close": df["close"].astype(float),
        "volume": df["volume"].astype(float),
    })
    return out


def process_symbol(sym, months, raw_dir, out_path, workers):
    raw_dir.mkdir(parents=True, exist_ok=True)

    # Phase 1: try monthly zips for every month, in parallel.
    monthly_tasks = [(y, m, monthly_url(sym, y, m),
                       raw_dir / f"{sym}-1m-{y:04d}-{m:02d}.zip") for y, m in months]
    monthly_status = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_url, url, dest): (y, m, dest) for y, m, url, dest in monthly_tasks}
        for fut in as_completed(futs):
            y, m, dest = futs[fut]
            monthly_status[(y, m)] = (fut.result(), dest)

    # Phase 1b: a monthly zip can return HTTP 200 but still be truncated (e.g.
    # ICPUSDT-1m-2022-09.zip: 200 OK, only 5610 of 43200 rows) -- 404 alone
    # isn't a reliable signal that a month needs the daily-zip fallback. For
    # every fully-elapsed month whose monthly zip downloaded OK, parse it here
    # and flag it for daily backfill if its row count is materially short.
    # ponytail: "materially short" is a flat 95%-of-expected-minutes check,
    # not gap-aware -- enough to catch a truncated archive, not meant to
    # detect a handful of missing minutes.
    today = datetime.now(timezone.utc).date()
    monthly_df = {}
    need_backfill = set()
    for y, m in months:
        status, dest = monthly_status[(y, m)]
        if status not in ("ok", "cached"):
            need_backfill.add((y, m))
            continue
        last_day = calendar.monthrange(y, m)[1]
        if date(y, m, last_day) >= today:
            continue  # month still in progress; a short count is expected
        df = parse_zip(dest)
        monthly_df[(y, m)] = df
        expected = last_day * 24 * 60
        got = 0 if df is None else len(df)
        if got < 0.95 * expected:
            print(f"  {sym} {y:04d}-{m:02d}: monthly zip truncated ({got}/{expected} rows) "
                  f"-- backfilling from daily zips", flush=True)
            need_backfill.add((y, m))

    # Phase 2: for any month flagged above, fall back to daily zips (404 on
    # individual future days is normal — skip, don't crash).
    daily_tasks = []
    for y, m in need_backfill:
        last_day = calendar.monthrange(y, m)[1]
        for d in range(1, last_day + 1):
            ddest = raw_dir / f"{sym}-1m-{y:04d}-{m:02d}-{d:02d}.zip"
            daily_tasks.append((y, m, d, daily_url(sym, y, m, d), ddest))

    daily_status = {}
    if daily_tasks:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_url, url, dest): (y, m, d, dest)
                    for y, m, d, url, dest in daily_tasks}
            for fut in as_completed(futs):
                y, m, d, dest = futs[fut]
                daily_status[(y, m, d)] = (fut.result(), dest)

    # Parse everything that downloaded successfully.
    frames = []
    for y, m in months:
        status, dest = monthly_status[(y, m)]
        if (y, m) not in need_backfill and status in ("ok", "cached"):
            df = monthly_df[(y, m)] if (y, m) in monthly_df else parse_zip(dest)
            if df is not None:
                frames.append(df)
            continue
        if monthly_df.get((y, m)) is not None:
            frames.append(monthly_df[(y, m)])  # partial monthly data, topped up below
        last_day = calendar.monthrange(y, m)[1]
        for d in range(1, last_day + 1):
            st, dest = daily_status.get((y, m, d), (None, None))
            if st in ("ok", "cached"):
                df = parse_zip(dest)
                if df is not None:
                    frames.append(df)
            elif st == "failed":
                print(f"  {sym} {y:04d}-{m:02d}-{d:02d}: download failed, skipping", flush=True)
            # st == "404" (not yet published, or genuinely absent at source)
            # or None (never attempted) -> silent skip

    if not frames:
        print(f"{sym}: NO DATA", flush=True)
        return None

    full = pd.concat(frames, ignore_index=True)
    full = full.dropna(subset=["close"])
    # Merge with whatever is already on disk - a narrow --start/--end run
    # (e.g. an incremental append) must never truncate history outside the
    # requested month range. Without this, out_path.to_csv() below would
    # silently replace the full history with just the fetched months.
    if out_path.exists():
        old = pd.read_csv(out_path, parse_dates=["datetime"])
        full = pd.concat([old, full], ignore_index=True)
    full = full.sort_values("datetime").drop_duplicates(subset="datetime", keep="first")
    full = full.reset_index(drop=True)

    n = len(full)
    first, last = full["datetime"].iloc[0], full["datetime"].iloc[-1]
    full_grid = pd.date_range(first, last, freq="1min")
    missing = len(full_grid) - n

    out_path.parent.mkdir(parents=True, exist_ok=True)
    to_write = full.copy()
    to_write["datetime"] = to_write["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    to_write.to_csv(out_path, index=False, compression="gzip")

    print(f"{sym}: {n} rows | {first} -> {last} | missing_minutes={missing} -> {out_path}",
          flush=True)
    return {"symbol": sym, "rows": n, "first": first, "last": last,
            "missing": missing, "path": out_path}


def _write_kline_zip(path, timestamps_ms):
    """Test helper: write a valid Binance-style monthly/daily zip (no header
    row, epoch-ms open_time, dummy OHLCV) at path for the given timestamps."""
    lines = [f"{t},1,1,1,1,1,{t},1,1,1,1,1" for t in timestamps_ms]
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("data.csv", "\n".join(lines))


def selftest():
    """Offline check for the Phase 1b truncated-monthly-zip backfill: a fake
    monthly zip for a fully-elapsed month is pre-seeded with only 100 of the
    expected 44640 rows; daily zips for every day of that month are pre-seeded
    complete. fetch_url() treats any pre-existing dest file as 'cached', so
    this never touches the network. If the truncation check regresses (e.g.
    someone narrows it back to 404-only), the assembled month collapses back
    to ~100 rows and the assert fails."""
    print("selftest: truncated-monthly-zip backfill...")
    tmp = Path(tempfile.mkdtemp(prefix="fbk_selftest_"))
    try:
        sym, y, m = "SELFTEST", 2023, 1
        last_day = calendar.monthrange(y, m)[1]
        base_ms = int(datetime(y, m, 1, tzinfo=timezone.utc).timestamp() * 1000)
        raw_dir = tmp / "_raw" / sym

        # Truncated monthly zip: only the first 100 minutes of the month.
        _write_kline_zip(raw_dir / f"{sym}-1m-{y:04d}-{m:02d}.zip",
                          [base_ms + i * 60_000 for i in range(100)])
        # Complete daily zips: every minute of every day.
        for d in range(1, last_day + 1):
            day_ms = base_ms + (d - 1) * 86_400_000
            _write_kline_zip(raw_dir / f"{sym}-1m-{y:04d}-{m:02d}-{d:02d}.zip",
                              [day_ms + i * 60_000 for i in range(1440)])

        summary = process_symbol(sym, [(y, m)], raw_dir, tmp / f"{sym}.csv.gz", workers=4)
        expected = last_day * 24 * 60
        assert summary is not None, "process_symbol returned no data"
        assert summary["rows"] >= 0.99 * expected, (
            f"backfill did not fire: got {summary['rows']} rows, expected ~{expected} "
            f"(truncated-monthly-only would be ~100)")
        print(f"  OK: assembled {summary['rows']}/{expected} rows from daily backfill")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("ALL SELFTESTS PASSED")


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", default=DEFAULT_SYMBOLS,
                    help=f"comma-separated symbols (default: {DEFAULT_SYMBOLS})")
    p.add_argument("--start", default="2022-01", help="YYYY-MM, inclusive (default 2022-01)")
    p.add_argument("--end", default="2026-08", help="YYYY-MM, inclusive (default 2026-08)")
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR),
                    help=f"output dir (default {DEFAULT_OUT_DIR})")
    p.add_argument("--workers", type=int, default=8, help="parallel download workers (default 8)")
    p.add_argument("--selftest", action="store_true", help="run offline self-check and exit")
    return p.parse_args()


def main():
    args = parse_args()
    if args.selftest:
        selftest()
        return
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    months = month_range(args.start, args.end)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    summaries = []
    for sym in symbols:
        print(f"=== {sym} ({len(months)} months, {args.start}..{args.end}) ===", flush=True)
        raw_dir = out_dir / "_raw" / sym
        out_path = out_dir / f"{sym}.csv.gz"
        summary = process_symbol(sym, months, raw_dir, out_path, args.workers)
        if summary:
            summaries.append(summary)

    print("\n=== SUMMARY ===", flush=True)
    for s in summaries:
        print(f"{s['symbol']:10s} rows={s['rows']:>9d}  {s['first']} -> {s['last']}  "
              f"missing_minutes={s['missing']}", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    main()
