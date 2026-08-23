#!/usr/bin/env python
"""Fetch forex 1m OHLCV from Dukascopy's free chart-data API (no API key),
via the `dukascopy-python` PyPI package.

Source note: the deterministic-URL bi5 tick endpoint
(datafeed.dukascopy.com/datafeed/...) that most write-ups point to is flaky
and returned 503/connection-timeout on every probe during selection (2026-08-
20). `dukascopy-python`'s `fetch()` instead hits Dukascopy's free-chart-widget
JSON API (freeserv.dukascopy.com/2.0/index.php?path=chart/json3), which serves
already-aggregated 1-minute bars directly -- no tick download + resample
needed, and it worked cleanly in every probe.

Output: backtest/data/fx_1m/{PAIR}.csv.gz -- gzip CSV, header
datetime,open,high,low,close,volume -- datetime = bar OPEN time, UTC, naive,
"YYYY-MM-DD HH:MM:SS" (same UTC-naive convention as crypto_1m/, NOT the
IST-naive NSE 1m/ convention -- forex trades 24/5 across timezones, so UTC is
used, same reasoning as crypto_1m).

Raw monthly caches under backtest/data/fx_1m/_raw/{PAIR}/{YYYY-MM}.csv.gz so
re-runs are incremental: a month already cached is never re-fetched. (gzip
CSV, not parquet -- backtest/requirements.txt has no pyarrow/fastparquet, and
a one-file-per-month cache doesn't need a binary columnar format.) The final
{PAIR}.csv.gz is always rebuilt from the cache (cheap once warm), so re-runs
are idempotent even if the cache changed underneath.

Pair -> Dukascopy instrument is just "XXXYYY" -> "XXX/YYY"; only pairs
Dukascopy actually lists are allowed (see PAIR_MAP) -- notably the four INR
crosses (USDINR/EURINR/GBPINR/JPYINR) are NOT on Dukascopy at all (checked
the full `dukascopy_python.instruments` list) and will raise rather than
silently write empty files.

Usage:
    fetch_fx_1m.py --pairs EURUSD,GBPUSD --start 2022-01-01 --end 2026-08-20
    fetch_fx_1m.py --selftest      # offline check, no network
"""
import argparse
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

DEFAULT_OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "fx_1m"

# Pairs Dukascopy actually carries (checked live against
# dukascopy_python.instruments, 2026-08-20). INR crosses are deliberately
# absent -- Dukascopy has no INR instruments at all.
PAIR_MAP = {p: p[:3] + "/" + p[3:] for p in (
    "EURUSD", "GBPUSD", "USDJPY", "USDCHF", "AUDUSD", "USDCAD", "NZDUSD",
    "EURJPY", "EURGBP", "GBPJPY",
)}


def month_range(start, end):
    sy, sm = start.year, start.month
    ey, em = end.year, end.month
    months = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        months.append((y, m))
        m += 1
        if m > 12:
            m, y = 1, y + 1
    return months


def _month_bounds(y, m):
    start = datetime(y, m, 1)
    ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
    end = datetime(ny, nm, 1)
    return start, end


def fetch_month(instrument, y, m, dest, retries=3):
    """Download one calendar month of 1m bars -> dest (gzip CSV, atomic write
    via .tmp rename). Returns 'cached' | 'ok' | 'empty' | 'failed'."""
    if dest.exists():
        return "cached"
    import dukascopy_python  # deferred: only needed on an actual fetch

    start, end = _month_bounds(y, m)
    last_err = None
    df = None
    for attempt in range(1, retries + 1):
        try:
            df = dukascopy_python.fetch(
                instrument, dukascopy_python.INTERVAL_MIN_1,
                dukascopy_python.OFFER_SIDE_BID, start, end,
            )
            break
        except Exception as e:  # noqa: BLE001 -- network/lib errors, retry generically
            last_err = e
            if attempt < retries:
                time.sleep(2 ** attempt)
    else:
        print(f"  FAILED after {retries} attempts: {instrument} {y}-{m:02d} ({last_err})",
              flush=True)
        return "failed"

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".tmp")
    if df is None or df.empty:
        out = pd.DataFrame(columns=["datetime", "open", "high", "low", "close", "volume"])
        out.to_csv(tmp, index=False, compression="gzip")
        tmp.rename(dest)
        return "empty"

    out = df.reset_index().rename(columns={"timestamp": "datetime"})
    out["datetime"] = pd.to_datetime(out["datetime"], utc=True).dt.tz_localize(None)
    out = out[["datetime", "open", "high", "low", "close", "volume"]]
    out.to_csv(tmp, index=False, compression="gzip")
    tmp.rename(dest)
    return "ok"


def assemble(pair_dir, start_date, end_date, months):
    """Concat cached monthly gz-CSVs, dedupe/sort/clip to [start_date,
    end_date] inclusive. Pure function (no network) -- covered by --selftest."""
    frames = [pd.read_csv(pair_dir / f"{y:04d}-{m:02d}.csv.gz", parse_dates=["datetime"])
              for y, m in months if (pair_dir / f"{y:04d}-{m:02d}.csv.gz").exists()]
    cols = ["datetime", "open", "high", "low", "close", "volume"]
    if not frames:
        return pd.DataFrame(columns=cols)
    df = pd.concat(frames, ignore_index=True)
    df = (df.drop_duplicates(subset="datetime", keep="first")
            .sort_values("datetime").reset_index(drop=True))
    lo = pd.Timestamp(start_date)
    hi = pd.Timestamp(end_date) + pd.Timedelta(days=1)
    df = df[(df["datetime"] >= lo) & (df["datetime"] < hi)].reset_index(drop=True)
    return df[cols]


def fetch_pair(pair, start_date, end_date, out_dir, sleep_s=0.3):
    instrument = PAIR_MAP.get(pair)
    if instrument is None:
        raise ValueError(
            f"{pair}: not on Dukascopy (no INR crosses available at all) -- "
            f"see backtest/scripts/fetch_fx_1m.py PAIR_MAP / DATA-INVENTORY blocker note")

    raw_dir = out_dir / "_raw" / pair
    months = month_range(pd.Timestamp(start_date), pd.Timestamp(end_date))
    counts = {"cached": 0, "ok": 0, "empty": 0, "failed": 0}
    for y, m in months:
        dest = raw_dir / f"{y:04d}-{m:02d}.csv.gz"
        status = fetch_month(instrument, y, m, dest)
        counts[status] += 1
        print(f"  {pair} {y}-{m:02d}: {status}", flush=True)
        if status not in ("cached",):
            time.sleep(sleep_s)  # politeness -- only after an actual network call

    df = assemble(raw_dir, start_date, end_date, months)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{pair}.csv.gz"
    df.to_csv(out_path, index=False, compression="gzip")
    return df, out_path, counts


def demo():
    """Offline assert-based self-check of assemble(): dedup, sort, clip,
    schema. No network. Run via --selftest."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        pair_dir = Path(td)
        # Month 1 (2022-01): includes one row past month-end (simulates a
        # library response spilling slightly past the requested boundary)
        # and a duplicate row that a re-run's dedupe must collapse.
        m1 = pd.DataFrame({
            "datetime": pd.to_datetime([
                "2022-01-01 00:00:00", "2022-01-01 00:00:00",  # dup
                "2022-01-31 23:59:00", "2022-02-01 00:00:00",  # spill
            ]),
            "open": [1.0, 1.0, 1.3, 1.4], "high": [1.0, 1.0, 1.3, 1.4],
            "low": [1.0, 1.0, 1.3, 1.4], "close": [1.0, 1.0, 1.3, 1.4],
            "volume": [10.0, 10.0, 30.0, 40.0],
        })
        m1.to_csv(pair_dir / "2022-01.csv.gz", index=False, compression="gzip")
        # Month 2 (2022-02): out of order on disk to check sort.
        m2 = pd.DataFrame({
            "datetime": pd.to_datetime(["2022-02-02 00:01:00", "2022-02-01 00:00:00"]),
            "open": [1.6, 1.5], "high": [1.6, 1.5], "low": [1.6, 1.5],
            "close": [1.6, 1.5], "volume": [60.0, 50.0],
        })
        m2.to_csv(pair_dir / "2022-02.csv.gz", index=False, compression="gzip")

        months = [(2022, 1), (2022, 2)]
        out = assemble(pair_dir, "2022-01-01", "2022-01-31", months)
        assert list(out.columns) == ["datetime", "open", "high", "low", "close", "volume"]
        assert len(out) == 2, f"expected dedup'd + clipped to 2 rows, got {len(out)}"
        assert list(out["datetime"]) == sorted(out["datetime"]), "not sorted"
        assert out.iloc[0]["datetime"] == pd.Timestamp("2022-01-01 00:00:00")
        assert out.iloc[-1]["datetime"] == pd.Timestamp("2022-01-31 23:59:00"), \
            "clip to end_date+1day boundary failed"

        out_full = assemble(pair_dir, "2022-01-01", "2022-02-02", months)
        assert len(out_full) == 4, f"expected 4 rows across both months, got {len(out_full)}"
        assert out_full.iloc[-1]["datetime"] == pd.Timestamp("2022-02-02 00:01:00")

    print("demo(): OK -- dedup/sort/clip/schema all correct")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pairs", default="EURUSD", help="comma-separated, e.g. EURUSD,GBPUSD")
    ap.add_argument("--start", default="2022-01-01")
    ap.add_argument("--end", default=datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    ap.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        demo()
        sys.exit(0)

    out_dir = Path(args.out_dir)
    for pair in args.pairs.split(","):
        pair = pair.strip()
        t0 = time.time()
        df, out_path, counts = fetch_pair(pair, args.start, args.end, out_dir)
        dt = time.time() - t0
        size = out_path.stat().st_size
        print(f"{pair}: {len(df)} rows, {size/1e6:.2f}MB, {dt:.1f}s, "
              f"{df['datetime'].min()} -> {df['datetime'].max()} "
              f"(months: {counts})", flush=True)
