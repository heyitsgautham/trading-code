#!/usr/bin/env python
"""Fetch Binance SPOT 1h klines for the WIDE universe (no API key).

Widens `crypto_spot_1h/` (49 symbols, see fetch_binance_spot.py) to match
`crypto_perp_1h/` (the wide perp archive, fetch_binance_perp_1h.py) so the
cash-and-carry basis trade (I9, DEAD for capital at 49 symbols - RESEARCH-LOG
§18) can be re-tested on a much larger universe before that verdict is
extended to it.

Universe resolution (default, no --symbols/--symbols-file given): every
symbol file present in `crypto_perp_1h/` that also has a Binance SPOT listing
in USDT (queried live from the exchangeInfo endpoint, status TRADING). Some
perp symbols carry a numeric multiplier prefix (1000PEPEUSDT, 1000SHIBUSDT,
...) representing a scaled contract; Binance's spot board sometimes lists the
SAME scaled ticker (multiplier 1 between the two files - e.g. 1000SHIBUSDT
exists on spot too) and sometimes lists only the unscaled base asset
(multiplier != 1 - e.g. perp 1000PEPEUSDT <-> spot PEPEUSDT, spot close *
1000 to compare against the perp's quoting convention). Both cases are
resolved automatically; see resolve_universe(). Perp symbols with no spot
counterpart under either rule are reported and skipped - they are simply
ineligible for a carry trade.

Output: backtest/data/crypto_spot_1h_wide/{SPOT_SYM}.csv.gz - gzip CSV,
header datetime,close,quote_volume - datetime = bar OPEN time, UTC naive,
"YYYY-MM-DD HH:MM:SS". Sorted ascending, deduplicated on datetime (keep
first), no NaNs in close. Same close-price convention as the curated
crypto_spot_1h/ (close only, no OHLC - the carry trade only needs a price to
value the spot leg) plus quote_volume, which crypto_spot_1h/ lacks - added
here because a 200+ symbol universe needs a liquidity signal on the SPOT side
too (the perp archive's quote_volume alone doesn't tell you the spot book is
tradeable).

Source: https://data.binance.vision/data/spot/{monthly,daily}/klines/... -
monthly zips with daily-zip fallback for the current/elapsing month (which
has no monthly zip yet) and any month whose monthly zip 404s or undershoots
its expected row count, exactly the strategy fetch_binance_perp_1h.py uses
for the perp side. Raw zips cache under crypto_spot_1h_wide/_raw/{SYM}/ so
re-runs are incremental/resumable.

Also writes crypto_spot_1h_wide/_symbol_map.json - the resolved
{perp_symbol: {spot_symbol, multiplier}} map plus the ineligible-perp list -
whenever the universe is auto-resolved (i.e. --symbols/--symbols-file was
NOT given). Downstream code (or --symbols-file re-runs) should read this
file rather than re-deriving the mapping.

Usage:
    fetch_binance_spot_wide.py [--symbols BTCUSDT,ETHUSDT] [--symbols-file f.txt]
                                [--perp-dir backtest/data/crypto_perp_1h]
                                [--start 2022-01] [--end 2026-08]
                                [--out-dir backtest/data/crypto_spot_1h_wide]
                                [--workers 8] [--limit 120]
"""
import argparse
import calendar
import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

BASE = "https://data.binance.vision/data/spot"
SPOT_EXCHANGEINFO_URL = "https://api.binance.com/api/v3/exchangeInfo"
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PERP_DIR = ROOT / "data" / "crypto_perp_1h"
DEFAULT_OUT_DIR = ROOT / "data" / "crypto_spot_1h_wide"
KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume",
              "close_time", "quote_volume", "count",
              "taker_buy_volume", "taker_buy_quote_volume", "ignore"]
BARS_PER_DAY = 24  # 1h bars

# Binance's scaled-contract prefixes, longest first so "1000000" is tried
# before "1000" (a naive shortest-first match would wrongly strip "1000" off
# "1000000MOGUSDT" and leave a bogus "000MOGUSDT" candidate).
MULTIPLIER_PREFIXES = [
    ("1000000", 1000000),
    ("100000", 100000),
    ("10000", 10000),
    ("1000", 1000),
    ("1M", 1000000),
]


def fetch_spot_usdt_trading_symbols():
    """Live query of Binance SPOT exchangeInfo -> set of symbols with
    quoteAsset USDT and status TRADING."""
    req = urllib.request.Request(SPOT_EXCHANGEINFO_URL,
                                  headers={"User-Agent": "fetch_binance_spot_wide/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read())
    return {s["symbol"] for s in data["symbols"]
            if s["quoteAsset"] == "USDT" and s["status"] == "TRADING"}


def load_perp_symbols(perp_dir):
    """Symbol list from the (possibly still-being-written) wide perp
    archive, read defensively: skip zero-byte or unreadable files rather
    than erroring, since a background fetcher may be mid-write."""
    out = []
    for f in sorted(Path(perp_dir).glob("*.csv.gz")):
        try:
            if f.stat().st_size == 0:
                continue
        except OSError:
            continue
        out.append(f.name[:-len(".csv.gz")])
    return out


def resolve_universe(perp_dir, spot_usdt=None):
    """Map every perp symbol to a spot USDT symbol + price multiplier.

    Returns (eligible, ineligible) where eligible is
    {perp_symbol: {"spot_symbol": str, "multiplier": int}} and ineligible is
    a sorted list of perp symbols with no spot counterpart under either the
    direct-match or prefix-stripped rule.
    """
    if spot_usdt is None:
        spot_usdt = fetch_spot_usdt_trading_symbols()
    perp_symbols = load_perp_symbols(perp_dir)

    eligible = {}
    ineligible = []
    for p in perp_symbols:
        if p in spot_usdt:
            # Direct match: spot lists the same (possibly already-scaled)
            # ticker, e.g. 1000SHIBUSDT or 1MBABYDOGEUSDT both exist on spot
            # at the same scale as the perp -> no price adjustment needed.
            eligible[p] = {"spot_symbol": p, "multiplier": 1}
            continue
        matched = False
        if p[:1].isdigit():
            for prefix, mult in MULTIPLIER_PREFIXES:
                if p.startswith(prefix):
                    candidate = p[len(prefix):]
                    if candidate in spot_usdt:
                        eligible[p] = {"spot_symbol": candidate, "multiplier": mult}
                        matched = True
                        break
        if not matched:
            ineligible.append(p)
    return eligible, sorted(ineligible)


def perp_median_quote_volume(perp_dir, perp_symbols):
    """Median hourly quote_volume per perp symbol, over its full fetched
    history - used only to priority-order the wide fetch (most liquid
    first) when the full universe won't fit the time budget."""
    med = {}
    for sym in perp_symbols:
        path = Path(perp_dir) / f"{sym}.csv.gz"
        try:
            df = pd.read_csv(path, usecols=["quote_volume"])
            med[sym] = float(df["quote_volume"].median()) if len(df) else 0.0
        except Exception:
            med[sym] = 0.0
    return med


def monthly_url(sym, y, m):
    return f"{BASE}/monthly/klines/{sym}/1h/{sym}-1h-{y:04d}-{m:02d}.zip"


def daily_url(sym, y, m, d):
    return f"{BASE}/daily/klines/{sym}/1h/{sym}-1h-{y:04d}-{m:02d}-{d:02d}.zip"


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
    'cached' | 'ok' | '404' | 'failed'."""
    if dest.exists() and dest.stat().st_size > 0:
        return "cached"
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "fetch_binance_spot_wide/1.0"})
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
    """Return a DataFrame with columns datetime,close,quote_volume - or None
    if the archive is empty/corrupt."""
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
        header = None
    except ValueError:
        header = 0

    df = pd.read_csv(io.BytesIO(content), header=header, names=KLINE_COLS)
    if df.empty:
        return None

    ot = df["open_time"].to_numpy(dtype="int64")
    is_us = ot > 10 ** 15  # microseconds (Binance switched some months in 2025)
    ot_ms = pd.Series(ot).where(~pd.Series(is_us), pd.Series(ot) // 1000).to_numpy()
    dt = pd.to_datetime(ot_ms, unit="ms", utc=True).tz_localize(None)

    out = pd.DataFrame({
        "datetime": dt,
        "close": df["close"].astype(float),
        "quote_volume": df["quote_volume"].astype(float),
    })
    return out


def process_symbol(sym, months, raw_dir, out_path, workers):
    raw_dir.mkdir(parents=True, exist_ok=True)

    monthly_tasks = [(y, m, monthly_url(sym, y, m),
                       raw_dir / f"{sym}-1h-{y:04d}-{m:02d}.zip") for y, m in months]
    monthly_status = {}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(fetch_url, url, dest): (y, m, dest) for y, m, url, dest in monthly_tasks}
        for fut in as_completed(futs):
            y, m, dest = futs[fut]
            monthly_status[(y, m)] = (fut.result(), dest)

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
        expected = last_day * BARS_PER_DAY
        got = 0 if df is None else len(df)
        if got < 0.95 * expected:
            print(f"  {sym} {y:04d}-{m:02d}: monthly zip truncated ({got}/{expected} rows) "
                  f"-- backfilling from daily zips", flush=True)
            need_backfill.add((y, m))

    daily_tasks = []
    for y, m in need_backfill:
        last_day = calendar.monthrange(y, m)[1]
        for d in range(1, last_day + 1):
            ddest = raw_dir / f"{sym}-1h-{y:04d}-{m:02d}-{d:02d}.zip"
            daily_tasks.append((y, m, d, daily_url(sym, y, m, d), ddest))

    daily_status = {}
    if daily_tasks:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(fetch_url, url, dest): (y, m, d, dest)
                    for y, m, d, url, dest in daily_tasks}
            for fut in as_completed(futs):
                y, m, d, dest = futs[fut]
                daily_status[(y, m, d)] = (fut.result(), dest)

    frames = []
    for y, m in months:
        status, dest = monthly_status[(y, m)]
        if (y, m) not in need_backfill and status in ("ok", "cached"):
            df = monthly_df[(y, m)] if (y, m) in monthly_df else parse_zip(dest)
            if df is not None:
                frames.append(df)
            continue
        if monthly_df.get((y, m)) is not None:
            frames.append(monthly_df[(y, m)])
        last_day = calendar.monthrange(y, m)[1]
        for d in range(1, last_day + 1):
            st, dest = daily_status.get((y, m, d), (None, None))
            if st in ("ok", "cached"):
                df = parse_zip(dest)
                if df is not None:
                    frames.append(df)
            elif st == "failed":
                print(f"  {sym} {y:04d}-{m:02d}-{d:02d}: download failed, skipping", flush=True)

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

    out_path.parent.mkdir(parents=True, exist_ok=True)
    to_write = full.copy()
    to_write["datetime"] = to_write["datetime"].dt.strftime("%Y-%m-%d %H:%M:%S")
    to_write.to_csv(out_path, index=False, compression="gzip")

    print(f"{sym}: {n} rows | {first} -> {last} -> {out_path}", flush=True)
    return {"symbol": sym, "rows": n, "first": first, "last": last, "path": out_path}


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", default=None,
                    help="comma-separated SPOT symbols - bypasses auto-resolution")
    p.add_argument("--symbols-file", default=None,
                    help="path to a file with one SPOT symbol per line (or comma-separated) - "
                         "bypasses auto-resolution")
    p.add_argument("--perp-dir", default=str(DEFAULT_PERP_DIR),
                    help=f"wide perp archive to resolve the universe against "
                         f"(default {DEFAULT_PERP_DIR}); ignored if --symbols/--symbols-file given")
    p.add_argument("--start", default="2022-01", help="YYYY-MM, inclusive (default 2022-01)")
    p.add_argument("--end", default="2026-08", help="YYYY-MM, inclusive (default 2026-08)")
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR),
                    help=f"output dir (default {DEFAULT_OUT_DIR})")
    p.add_argument("--workers", type=int, default=8, help="parallel download workers (default 8)")
    p.add_argument("--limit", type=int, default=None,
                    help="fetch only the N most liquid symbols (by perp median quote_volume), "
                         "for staging a large universe within a time budget; only meaningful "
                         "with auto-resolution")
    p.add_argument("--list-only", action="store_true",
                    help="resolve the universe, print/report it, write _symbol_map.json, and exit "
                         "without fetching any klines")
    return p.parse_args()


def main():
    args = parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    symbol_map = None
    if args.symbols or args.symbols_file:
        symbols = []
        if args.symbols:
            symbols += [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        if args.symbols_file:
            text = Path(args.symbols_file).read_text()
            symbols += [s.strip().upper() for s in text.replace(",", "\n").splitlines() if s.strip()]
        seen = set()
        ordered = []
        for s in symbols:
            if s not in seen:
                seen.add(s)
                ordered.append(s)
        symbols = ordered
    else:
        print("Resolving universe from perp archive + live spot exchangeInfo...", flush=True)
        spot_usdt = fetch_spot_usdt_trading_symbols()
        eligible, ineligible = resolve_universe(args.perp_dir, spot_usdt)
        print(f"perp symbols considered: {len(eligible) + len(ineligible)} | "
              f"eligible (has spot USDT): {len(eligible)} | "
              f"ineligible (no spot equivalent): {len(ineligible)}", flush=True)
        if ineligible:
            print(f"ineligible: {','.join(ineligible)}", flush=True)
        med = perp_median_quote_volume(args.perp_dir, list(eligible.keys()))
        order = sorted(eligible.keys(), key=lambda p: med.get(p, 0.0), reverse=True)
        symbol_map = {p: eligible[p] for p in order}
        map_path = out_dir / "_symbol_map.json"
        map_path.write_text(json.dumps({
            "generated": datetime.now(timezone.utc).isoformat(),
            "eligible": symbol_map,
            "ineligible": ineligible,
        }, indent=2))
        print(f"wrote {map_path}", flush=True)
        if args.limit:
            order = order[:args.limit]
            print(f"--limit {args.limit}: fetching the {len(order)} most liquid symbols first",
                  flush=True)
        symbols = [eligible[p]["spot_symbol"] for p in order]
        # de-dup spot symbols (two perp symbols could in principle map to the
        # same spot ticker; none do today, but don't double-fetch if so).
        seen = set()
        symbols = [s for s in symbols if not (s in seen or seen.add(s))]

    if args.list_only:
        print(f"list-only: {len(symbols)} spot symbols resolved, no klines fetched", flush=True)
        return

    months = month_range(args.start, args.end)
    print(f"{len(symbols)} symbols x {len(months)} months ({args.start}..{args.end}, 1h)", flush=True)

    summaries = []
    for sym in symbols:
        print(f"=== {sym} ===", flush=True)
        raw_dir = out_dir / "_raw" / sym
        out_path = out_dir / f"{sym}.csv.gz"
        summary = process_symbol(sym, months, raw_dir, out_path, args.workers)
        if summary:
            summaries.append(summary)

    print("\n=== SUMMARY ===", flush=True)
    for s in summaries:
        print(f"{s['symbol']:16s} rows={s['rows']:>7d}  {s['first']} -> {s['last']}", flush=True)
    print(f"DONE ({len(summaries)}/{len(symbols)} symbols got data)", flush=True)


if __name__ == "__main__":
    main()
