#!/usr/bin/env python
"""Fetch Binance USDS-M quarterly DELIVERY futures 1h klines (no API key).

Quarterly contracts settle on the last Friday of Mar/Jun/Sep/Dec and are
named {SYMBOL}_{YYMMDD} (YYMMDD = settlement date) - distinct from the
perpetuals fetch_binance_perp_1h.py fetches, which never settle. Same
source family and monthly-zip-with-daily-fallback strategy; the actual
download/parse/backfill work is process_symbol() imported unmodified from
fetch_binance_perp_1h.py, since the URL shape is identical once you pass
the contract name ("BTCUSDT_240329") where that script expects a symbol.

Source: https://data.binance.vision/data/futures/um/{monthly,daily}/klines/{CONTRACT}/1h/...

Discovery: rather than blindly probing every plausible YYMMDD x month
(slow, mostly 404s), this queries the public anonymous S3-style bucket
listing data.binance.vision serves (no auth, no boto3 - stdlib
xml.etree.ElementTree parses it):
  - one request lists every symbol directory under monthly/klines/, which
    includes quarterly contract dirs alongside perpetual ones
    (discover_all_contracts());
  - one request per matched contract lists exactly which months it has a
    published monthly zip for (contract_months()) - so the fetch loop only
    ever requests months known to exist, instead of a blind 2022-2026
    range per contract.
Only 3 base symbols carry quarterly dirs in the archive as of 2026-08:
BTCUSDT, ETHUSDT, and legacy BTCBUSD (2 contracts, Jan 2021 only, outside
any sane --start). If the listing endpoint is ever unreachable,
probe_contracts_fallback() below falls back to HEAD-probing the
last-Friday-of-quarter-month formula for a given symbol list - slower and
can't discover symbols/contracts you didn't already name, so it's a
fallback, not the primary path.

Output: backtest/data/crypto_quarterly_1h/{CONTRACT}.csv.gz - gzip CSV,
header datetime,open,high,low,close,volume,quote_volume - identical format
to crypto_perp_1h/, one file per contract. Raw zips cache under
crypto_quarterly_1h/_raw/{CONTRACT}/ (process_symbol's resume cache).
Also writes crypto_quarterly_1h/_inventory.json: discovered contract
universe (all symbols) plus, after a real (non---dry-run) fetch, per-file
row count/first/last/gaps>6h.

Usage:
    fetch_binance_quarterly.py [--symbols BTCUSDT,ETHUSDT] [--start 2022-01] [--end 2026-12]
                                [--out-dir backtest/data/crypto_quarterly_1h]
                                [--interval 1h] [--workers 8] [--dry-run]
"""
import argparse
import calendar
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from fetch_binance_perp_1h import INTERVAL_MINUTES, monthly_url, process_symbol

LISTING_BASE = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
KLINES_PREFIX = "data/futures/um/monthly/klines/"
DEFAULT_OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "crypto_quarterly_1h"
DEFAULT_SYMBOLS = "BTCUSDT,ETHUSDT"
CONTRACT_RE = re.compile(r"^([A-Z0-9]+)_(\d{6})$")
S3_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}


# ---- settlement-date math (self-test + probe fallback only; NOT used by
# ---- the primary listing-based discovery path) --------------------------

def last_friday(y, m):
    """Last Friday of calendar month (y, m) - Binance quarterly delivery
    contracts always settle on this date."""
    last_day = calendar.monthrange(y, m)[1]
    d = date(y, m, last_day)
    while d.weekday() != 4:  # Monday=0 ... Friday=4
        d -= timedelta(days=1)
    return d


def quarterly_settlement_dates(start_year, end_year):
    """Every plausible settlement date (last Friday of Mar/Jun/Sep/Dec)
    from start_year through end_year inclusive."""
    return [last_friday(y, m) for y in range(start_year, end_year + 1) for m in (3, 6, 9, 12)]


def parse_contract(contract):
    """'{SYMBOL}_{YYMMDD}' -> (symbol, settle_date). Raises ValueError if
    it isn't a well-formed quarterly contract name."""
    m = CONTRACT_RE.match(contract)
    if not m:
        raise ValueError(f"not a quarterly contract name: {contract!r}")
    symbol, yymmdd = m.groups()
    yy, mm, dd = int(yymmdd[:2]), int(yymmdd[2:4]), int(yymmdd[4:6])
    return symbol, date(2000 + yy, mm, dd)


# ---- primary discovery: anonymous S3-style bucket listing ---------------

def list_bucket(prefix, delimiter=None):
    """One (paginated) bucket listing under `prefix`. Returns
    (common_prefixes, keys) as lists of full path strings. delimiter="/"
    groups results one level deep (dir listing); no delimiter walks every
    key under the prefix (file listing)."""
    common_prefixes, keys, marker = [], [], ""
    while True:
        params = {"prefix": prefix}
        if delimiter:
            params["delimiter"] = delimiter
        if marker:
            params["marker"] = marker
        url = f"{LISTING_BASE}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, headers={"User-Agent": "fetch_binance_quarterly/1.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            root = ET.fromstring(resp.read())
        common_prefixes += [e.text for e in root.findall("s3:CommonPrefixes/s3:Prefix", S3_NS)]
        keys += [e.text for e in root.findall("s3:Contents/s3:Key", S3_NS)]
        if root.findtext("s3:IsTruncated", default="false", namespaces=S3_NS) != "true":
            return common_prefixes, keys
        marker = common_prefixes[-1] if common_prefixes else keys[-1]


def discover_all_contracts():
    """Every quarterly-delivery contract directory under monthly/klines/,
    across ALL symbols, via one bucket listing call. Returns sorted
    (base_symbol, contract_name, settle_date) tuples."""
    common_prefixes, _ = list_bucket(KLINES_PREFIX, delimiter="/")
    out = []
    for p in common_prefixes:
        name = p[len(KLINES_PREFIX):].rstrip("/")
        try:
            symbol, settle = parse_contract(name)
        except ValueError:
            continue  # perpetual symbol dir (no _YYMMDD suffix) or stray match
        out.append((symbol, name, settle))
    return sorted(out, key=lambda t: (t[0], t[2]))


def contract_months(contract, interval):
    """Months with a published monthly zip for `contract`, via one bucket
    listing call (file listing, no delimiter)."""
    _, keys = list_bucket(f"{KLINES_PREFIX}{contract}/{interval}/")
    months = set()
    for k in keys:
        fn = k.rsplit("/", 1)[-1]
        if not fn.endswith(".zip"):
            continue  # skips the .zip.CHECKSUM sidecars too
        y, m = fn[:-4].rsplit("-", 2)[-2:]
        months.add((int(y), int(m)))
    return sorted(months)


def discover_contracts(symbols=None, interval="1h", start=None, end=None, workers=8):
    """Full discovered inventory: list of dicts {symbol, contract, settle
    (ISO str), months: [(y,m),...] clipped to [start,end]}. symbols=None
    discovers every base symbol found (currently BTCUSDT/ETHUSDT/BTCBUSD);
    pass a list to restrict which contracts get their months looked up."""
    all_c = discover_all_contracts()
    if symbols:
        wanted = {s.upper() for s in symbols}
        all_c = [t for t in all_c if t[0] in wanted]
    start_ym = tuple(int(x) for x in start.split("-")) if start else None
    end_ym = tuple(int(x) for x in end.split("-")) if end else None

    def _load(t):
        symbol, contract, settle = t
        months = contract_months(contract, interval)
        if start_ym:
            months = [ym for ym in months if ym >= start_ym]
        if end_ym:
            months = [ym for ym in months if ym <= end_ym]
        return {"symbol": symbol, "contract": contract, "settle": settle.isoformat(), "months": months}

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(_load, all_c))


# ---- fallback discovery: HEAD-probe the settlement-date formula ---------

def probe_contracts_fallback(symbols, start_year, end_year, interval="1h", workers=4):
    """Only used if list_bucket() can't reach the archive. HEAD-probes each
    symbol's plausible quarterly contracts (last-Friday-of-quarter formula)
    across the 9 months up to and including settlement - polite, small
    concurrency, since unlike the listing this is O(symbols x quarters x 9)
    requests instead of O(1). Can't discover contracts/symbols not passed
    in. Returns the same shape as discover_contracts()."""
    # ponytail: fixed 9-month lookback window rather than an open-ended
    # search - matches every contract lifespan observed in this archive
    # (4-7 months); good enough for a rarely-exercised fallback.
    def _head_ok(url):
        req = urllib.request.Request(url, method="HEAD",
                                      headers={"User-Agent": "fetch_binance_quarterly/1.0"})
        try:
            urllib.request.urlopen(req, timeout=20)
            return True
        except Exception:
            return False

    results = []
    for sym in symbols:
        for settle in quarterly_settlement_dates(start_year, end_year):
            contract = f"{sym}_{settle.strftime('%y%m%d')}"
            candidates = []
            y, m = settle.year, settle.month
            for i in range(8, -1, -1):
                yy, mm = y, m - i
                while mm <= 0:
                    mm += 12
                    yy -= 1
                candidates.append((yy, mm))
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futs = {ex.submit(_head_ok, monthly_url(contract, interval, yy, mm)): (yy, mm)
                        for yy, mm in candidates}
                found = sorted(futs[f] for f in as_completed(futs) if f.result())
            if found:
                results.append({"symbol": sym, "contract": contract, "settle": settle.isoformat(),
                                 "months": found})
    return results


# ---- size estimate (dry-run) ---------------------------------------------

def estimate_size(inventory, interval, workers=8):
    tasks = [(c["contract"], y, m) for c in inventory for y, m in c["months"]]

    def _head_len(t):
        contract, y, m = t
        req = urllib.request.Request(monthly_url(contract, interval, y, m), method="HEAD",
                                      headers={"User-Agent": "fetch_binance_quarterly/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return int(resp.headers.get("Content-Length", 0))
        except Exception:
            return 0

    with ThreadPoolExecutor(max_workers=workers) as ex:
        return sum(ex.map(_head_len, tasks))


# ---- post-fetch validation -------------------------------------------------

def validate_contract_file(path, interval):
    """Same checks as validate_crypto_perp_1h.py's validate_one, ported
    here so this script can self-report without a second script (task asks
    for one new file)."""
    df = pd.read_csv(path, parse_dates=["datetime"])
    n = len(df)
    bar_minutes = INTERVAL_MINUTES[interval]
    gaps = []
    if n > 1:
        deltas = df["datetime"].diff().dropna()
        big = deltas[deltas > pd.Timedelta(hours=6)]
        for idx, gap in big.items():
            pos = df.index.get_loc(idx)
            gaps.append({"from": df["datetime"].iloc[pos - 1].strftime("%Y-%m-%d %H:%M:%S"),
                         "to": df["datetime"].iloc[pos].strftime("%Y-%m-%d %H:%M:%S"),
                         "hours": gap.total_seconds() / 3600})
    return {
        "rows": n,
        "first": df["datetime"].iloc[0].strftime("%Y-%m-%d %H:%M:%S") if n else None,
        "last": df["datetime"].iloc[-1].strftime("%Y-%m-%d %H:%M:%S") if n else None,
        "nan_closes": int(df["close"].isna().sum()) if n else 0,
        "gaps_gt_6h": gaps,
    }


# ---- CLI -------------------------------------------------------------------

def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--symbols", default=None,
                    help=f"comma-separated base symbols to FETCH (default {DEFAULT_SYMBOLS}); "
                         "the dry-run inventory always shows every symbol discovered")
    p.add_argument("--start", default="2022-01", help="YYYY-MM, inclusive (default 2022-01)")
    p.add_argument("--end", default="2026-12", help="YYYY-MM, inclusive (default 2026-12)")
    p.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR), help=f"output dir (default {DEFAULT_OUT_DIR})")
    p.add_argument("--interval", default="1h", choices=sorted(INTERVAL_MINUTES), help="kline interval (default 1h)")
    p.add_argument("--workers", type=int, default=8, help="parallel workers (default 8)")
    p.add_argument("--dry-run", action="store_true", help="print discovered inventory + size estimate, fetch nothing")
    p.add_argument("--selftest", action="store_true", help="run offline self-check and exit")
    return p.parse_args()


def selftest():
    """Offline check for contract-name parsing and the settlement-date
    formula - no network. Fails loudly if either breaks."""
    print("selftest: quarterly contract-name / settlement-date parsing...")
    assert parse_contract("BTCUSDT_240329") == ("BTCUSDT", date(2024, 3, 29))
    assert parse_contract("ETHUSDT_260925") == ("ETHUSDT", date(2026, 9, 25))
    try:
        parse_contract("BTCUSDT")  # no _YYMMDD suffix -> not a quarterly contract
        raise AssertionError("parse_contract accepted a non-quarterly name")
    except ValueError:
        pass
    # last_friday() must reproduce every settlement date actually observed
    # in the archive (verified live against the bucket listing while
    # building this script).
    known = {
        (2022, 3): date(2022, 3, 25), (2022, 6): date(2022, 6, 24),
        (2023, 12): date(2023, 12, 29), (2024, 3): date(2024, 3, 29),
        (2025, 9): date(2025, 9, 26), (2026, 12): date(2026, 12, 25),
    }
    for (y, m), expected in known.items():
        got = last_friday(y, m)
        assert got == expected, f"last_friday({y},{m}) = {got}, expected {expected}"
        assert got.weekday() == 4, f"last_friday({y},{m}) = {got} is not a Friday"
    dates = quarterly_settlement_dates(2022, 2026)
    assert len(dates) == 5 * 4
    assert dates == sorted(dates)
    print(f"  OK: {len(known)} known settlement dates matched, "
          f"{len(dates)} candidate dates generated 2022-2026")
    print("ALL SELFTESTS PASSED")


def main():
    args = parse_args()
    if args.selftest:
        selftest()
        return

    symbols = [s.strip().upper() for s in args.symbols.split(",")] if args.symbols else None

    print("Discovering quarterly contract universe via bucket listing "
          f"({LISTING_BASE})...", flush=True)
    try:
        inventory = discover_contracts(symbols=None, interval=args.interval,
                                        start=args.start, end=args.end, workers=args.workers)
    except Exception as e:
        print(f"  bucket listing failed ({e}); falling back to HEAD-probing "
              f"{symbols or DEFAULT_SYMBOLS.split(',')}", flush=True)
        probe_symbols = symbols or DEFAULT_SYMBOLS.split(",")
        sy, sm = (int(x) for x in args.start.split("-"))
        ey, em = (int(x) for x in args.end.split("-"))
        inventory = probe_contracts_fallback(probe_symbols, sy, ey, args.interval, args.workers)

    fetch_symbols = symbols or DEFAULT_SYMBOLS.split(",")
    selected = [c for c in inventory if c["symbol"] in fetch_symbols]

    print(f"\n=== DISCOVERED CONTRACT UNIVERSE ({len(inventory)} contracts) ===")
    by_symbol = {}
    for c in inventory:
        by_symbol.setdefault(c["symbol"], []).append(c)
    for sym in sorted(by_symbol):
        print(f"-- {sym} ({len(by_symbol[sym])} contracts) --")
        for c in by_symbol[sym]:
            months = c["months"]
            span = f"{months[0][0]}-{months[0][1]:02d} .. {months[-1][0]}-{months[-1][1]:02d}" if months else "no months in range"
            mark = "*" if c in selected else " "
            print(f" {mark} {c['contract']:20s} settle={c['settle']}  n_months={len(months):>2d}  {span}")
    print("(* = selected for fetch)")

    if args.dry_run:
        print("\nEstimating download size via HEAD requests (Content-Length)...", flush=True)
        total_bytes = estimate_size(inventory, args.interval, args.workers)
        sel_bytes = estimate_size(selected, args.interval, args.workers)
        print(f"Total discovered universe: {total_bytes / 1e6:.1f} MB across {len(inventory)} contracts")
        print(f"Selected ({','.join(fetch_symbols)}): {sel_bytes / 1e6:.1f} MB across {len(selected)} contracts")
        return

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summaries = []
    for c in selected:
        if not c["months"]:
            print(f"{c['contract']}: NO DATA in {args.start}..{args.end}, skipping", flush=True)
            continue
        print(f"=== {c['contract']} ({len(c['months'])} months) ===", flush=True)
        raw_dir = out_dir / "_raw" / c["contract"]
        out_path = out_dir / f"{c['contract']}.csv.gz"
        summary = process_symbol(c["contract"], c["months"], args.interval, raw_dir, out_path, args.workers)
        if summary:
            summaries.append(summary)

    print("\n=== SUMMARY ===", flush=True)
    for s in summaries:
        print(f"{s['symbol']:20s} rows={s['rows']:>6d}  {s['first']} -> {s['last']}  missing_bars={s['missing']}",
              flush=True)

    print("\nValidating fetched files...", flush=True)
    validations = {}
    for s in summaries:
        v = validate_contract_file(s["path"], args.interval)
        validations[s["symbol"]] = v
        gap_note = f", {len(v['gaps_gt_6h'])} gap(s)>6h" if v["gaps_gt_6h"] else ""
        print(f"  {s['symbol']}: {v['rows']} rows, {v['first']} -> {v['last']}{gap_note}", flush=True)

    inv_path = out_dir / "_inventory.json"
    inv_path.write_text(json.dumps({
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "start": args.start, "end": args.end, "interval": args.interval,
        "fetch_symbols": fetch_symbols,
        "discovery": inventory,
        "fetched": validations,
    }, indent=2, default=str))
    print(f"\nWrote {inv_path}", flush=True)
    print(f"DONE ({len(summaries)}/{len(selected)} selected contracts got data)", flush=True)


if __name__ == "__main__":
    main()
